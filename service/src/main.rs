//! Background service of BadsApp.
//!
//! The WhatsApp connection itself lives in the backend (`wa-backend`, one
//! process per account), which also posts the notifications. While the
//! application is open it starts those backends itself and they end with
//! it. This service takes over when it is closed: for every account that
//! wants notifications it makes sure a backend is running, starts one in
//! the sandbox of the application when none answers, and starts it again
//! when it dies.
//!
//! What it reads, all in `~/.local/share/harbour/harbour-badsapp`:
//!   * `accounts.json`: the accounts ("slot" numbers) set up in the
//!     application; the first account is slot 0 and always exists;
//!   * `notifications-on` in the directory of an account: written by its
//!     backend when notifications are enabled, removed when they are not.
//!
//! An account answers on a port of its own range (8185 + 10 * slot, five
//! ports), which is how a running backend is recognised, whoever started it.

use std::collections::HashMap;
use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

const BASE_PORT: u16 = 8185;
const PORTS_PER_SLOT: u16 = 5;
const MAX_SLOT: u16 = 8;
const CHECK_EVERY: Duration = Duration::from_secs(15);
/// Checks in a row without an answer before a backend is started: leaves
/// the application the time to start its own when it has just been opened.
const MISSES_BEFORE_START: u32 = 2;
/// A backend that keeps dying is not restarted faster than this.
const MIN_RESTART_GAP: Duration = Duration::from_secs(60);
const DAEMON: &str = "/usr/bin/harbour-badsapp-daemon";
const SAILJAIL: &str = "/usr/bin/sailjail";
const DAEMON_DESKTOP: &str = "harbour-badsapp-daemon.desktop";

fn data_dir() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| "/home/defaultuser".into());
    Path::new(&home).join(".local/share/harbour/harbour-badsapp")
}

fn slot_dir(slot: u16) -> PathBuf {
    if slot == 0 {
        data_dir()
    } else {
        data_dir().join("accounts").join(slot.to_string())
    }
}

/// Slot numbers found in accounts.json. The file is written by the
/// application as plain JSON; only the `"slot": N` members matter here, so
/// they are picked out directly rather than through a JSON library.
fn registered_slots() -> Vec<u16> {
    let mut slots = vec![0];
    let text = fs::read_to_string(data_dir().join("accounts.json")).unwrap_or_default();
    let mut rest = text.as_str();
    while let Some(pos) = rest.find("\"slot\"") {
        rest = &rest[pos + 6..];
        let digits: String = rest
            .trim_start_matches(|c: char| c == ':' || c.is_whitespace())
            .chars()
            .take_while(|c| c.is_ascii_digit())
            .collect();
        if let Ok(n) = digits.parse::<u16>() {
            if n <= MAX_SLOT && !slots.contains(&n) {
                slots.push(n);
            }
        }
    }
    slots
}

fn wants_notifications(slot: u16) -> bool {
    slot_dir(slot).join("notifications-on").exists()
}

/// True when a backend answers /status on one of the ports of the slot.
fn backend_alive(slot: u16) -> bool {
    let first = BASE_PORT + 10 * slot;
    (first..first + PORTS_PER_SLOT).any(answers_status)
}

fn answers_status(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(800)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(4)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(2)));
    if stream
        .write_all(b"GET /status HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
        .is_err()
    {
        return false;
    }
    let mut head = [0u8; 16];
    match stream.read(&mut head) {
        // "HTTP/1.x 200" - a backend still loading answers 503 and counts too:
        // it is there, which is all that matters
        Ok(n) if n >= 12 => head.starts_with(b"HTTP/1."),
        _ => false,
    }
}

fn log(msg: &str) {
    // Goes to the journal of the user session
    println!("{msg}");
}

fn start_backend(slot: u16) -> Option<Child> {
    let dir = slot_dir(slot);
    let _ = fs::create_dir_all(&dir);
    let out = OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join("backend.log"));
    let (stdout, stderr) = match out {
        Ok(f) => match f.try_clone() {
            Ok(g) => (Stdio::from(f), Stdio::from(g)),
            Err(_) => (Stdio::from(f), Stdio::null()),
        },
        Err(_) => (Stdio::null(), Stdio::null()),
    };
    // Started in the sandbox of the application, like the application does:
    // same permissions, same access to the encryption key.
    let mut cmd = if let Ok(test) = std::env::var("BADSAPP_TEST_DAEMON") {
        // Tests only: a stand-in for the backend, outside any sandbox
        Command::new(test)
    } else if Path::new(SAILJAIL).exists() {
        let mut c = Command::new(SAILJAIL);
        c.args(["-p", DAEMON_DESKTOP, "--", DAEMON]);
        c
    } else {
        Command::new(DAEMON)
    };
    cmd.current_dir(&dir)
        .env("WA_DAEMON", "1")
        .env("WA_SLOT", slot.to_string())
        .env("WA_DATA_DIR", &dir)
        .stdin(Stdio::null())
        .stdout(stdout)
        .stderr(stderr);
    match cmd.spawn() {
        Ok(child) => {
            log(&format!("account {slot}: backend started (pid {})", child.id()));
            Some(child)
        }
        Err(e) => {
            log(&format!("account {slot}: cannot start the backend: {e}"));
            None
        }
    }
}

fn main() {
    log("BadsApp background service started");
    let mut children: HashMap<u16, Child> = HashMap::new();
    let mut misses: HashMap<u16, u32> = HashMap::new();
    let mut last_start: HashMap<u16, Instant> = HashMap::new();
    let mut first_round = true;

    loop {
        // Collect the backends of ours that ended, so they do not linger
        children.retain(|slot, child| match child.try_wait() {
            Ok(Some(status)) => {
                log(&format!("account {slot}: backend ended ({status})"));
                false
            }
            Ok(None) => true,
            Err(_) => false,
        });

        for slot in registered_slots() {
            if !wants_notifications(slot) || backend_alive(slot) {
                misses.remove(&slot);
                continue;
            }
            // One of ours is still starting up (or being sandboxed): wait
            if children.contains_key(&slot) {
                continue;
            }
            let count = misses.entry(slot).or_insert(0);
            *count += 1;
            // Right after login nothing else can be starting a backend
            if *count < MISSES_BEFORE_START && !first_round {
                continue;
            }
            if let Some(when) = last_start.get(&slot) {
                if when.elapsed() < MIN_RESTART_GAP {
                    continue;
                }
            }
            last_start.insert(slot, Instant::now());
            misses.remove(&slot);
            if let Some(child) = start_backend(slot) {
                children.insert(slot, child);
            }
        }
        first_round = false;
        sleep(CHECK_EVERY);
    }
}
