import subprocess
import signal
import os
import time
import json
import urllib.request
import pyotherside

backend_process = None

def _pdeathsig():
    """Kind stirbt mit dem Elternprozess - auch bei Crash/OOM-Kill der App.
    Ohne das lief das Backend nach einem harten App-Tod als Waise weiter,
    bis der naechste App-Start aufraeumte."""
    try:
        import ctypes, signal
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        PR_SET_PDEATHSIG = 1
        libc.prctl(PR_SET_PDEATHSIG, signal.SIGTERM)
    except Exception:
        pass  # besser ohne Absicherung starten als gar nicht

DAEMON_UNIT = "harbour-badsapp-service.service"

voice_process = None
voice_path = None

def debug_log(msg):
    """UI-Diagnose in Datei (Journal ist auf dem Geraet unzugaenglich)."""
    try:
        p = os.path.expanduser("~/.local/share/harbour/harbour-badsapp/ui-debug.log")
        with open(p, "a") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass
    return True

def _pactl():
    p = "/usr/share/harbour-badsapp/pactl"
    return p if os.path.exists(p) else "pactl"

def sink_volume_get():
    """Aktuelle Lautstaerke des Standard-Sinks, z.B. '45%' ('' bei Fehler)."""
    try:
        out = subprocess.check_output([_pactl(), "get-sink-volume", "@DEFAULT_SINK@"],
                                      stderr=subprocess.DEVNULL, timeout=3).decode()
        for tok in out.replace("/", " ").split():
            if tok.endswith("%"):
                return tok
    except Exception:
        pass
    return ""

def sink_volume_set(vol):
    """Lautstaerke des Standard-Sinks setzen, vol z.B. '60%'."""
    try:
        subprocess.call([_pactl(), "set-sink-volume", "@DEFAULT_SINK@", vol],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        return True
    except Exception:
        return False

NOMEDIA_DIRS = {
    "images":    "Pictures/WhatsApp",
    "videos":    "Videos/WhatsApp",
    "audio":     "Music/WhatsApp",
    "documents": "Documents/WhatsApp",
    "avatars":   "Pictures/WhatsApp/avatars",
}

def installed_version():
    """Version des installierten Pakets (fuer Update-Lag-Erkennung:
    laufender Daemon vs. frisch installierte App)."""
    try:
        with open("/usr/share/harbour-badsapp/VERSION") as f:
            return f.read().strip()
    except Exception:
        return ""

def nomedia_get():
    """Welche Medienordner tragen ein .nomedia (Galerie blendet sie aus)?"""
    out = {}
    for key, rel in NOMEDIA_DIRS.items():
        out[key] = os.path.exists(os.path.expanduser("~/" + rel + "/.nomedia"))
    return out

def nomedia_set(key, enable):
    """.nomedia im jeweiligen Medienordner anlegen/entfernen."""
    rel = NOMEDIA_DIRS.get(key)
    if not rel:
        return nomedia_get()
    d = os.path.expanduser("~/" + rel)
    try:
        os.makedirs(d, exist_ok=True)
        marker = os.path.join(d, ".nomedia")
        if enable:
            open(marker, "w").close()
        elif os.path.exists(marker):
            os.remove(marker)
    except Exception:
        pass
    return nomedia_get()

def voice_start():
    """Sprachaufnahme starten: PulseAudio -> Opus/OGG (16 kHz mono, wie
    WhatsApp-Voice-Notes). SIGINT + -e finalisiert die Datei sauber."""
    global voice_process, voice_path
    voice_cancel()  # evtl. Reste
    data_dir = os.path.expanduser("~/.local/share/harbour/harbour-badsapp")
    media = os.path.join(data_dir, "media", "Voice")
    os.makedirs(media, exist_ok=True)
    voice_path = os.path.join(media, "voice_%d.ogg" % int(time.time() * 1000))
    # /usr/bin kann im Jail auf eine Positivliste reduziert sein (EACCES) -
    # /usr/share/harbour-badsapp ist nachweislich ausfuehrbar (wa-backend
    # startet von dort); der Hardlink wird bei der Installation angelegt
    gst = "/usr/share/harbour-badsapp/gst-launch-1.0"
    if not os.path.exists(gst):
        # Buendel-Kopie fehlt (z.B. gstreamer1.0-tools war bei der
        # Installation nicht vorhanden) - Fallback-Kette versuchen und
        # den Befund im Fehlerfall WOERTLICH melden
        if os.path.exists("/usr/bin/gst-launch-1.0"):
            gst = "/usr/bin/gst-launch-1.0"
        else:
            return ("recorder missing: neither the bundled copy "
                    "(/usr/share/harbour-badsapp/gst-launch-1.0) nor "
                    "/usr/bin/gst-launch-1.0 exists. Install it with: "
                    "devel-su pkcon install gstreamer1.0-tools - then "
                    "REINSTALL this app (the installer bundles the recorder)")
    errlog = os.path.join(media, "recorder.err")
    try:
        errf = open(errlog, "w")
        voice_process = subprocess.Popen(
            [gst, "-e", "-q", "pulsesrc", "!", "audioconvert",
             "!", "audioresample", "!", "audio/x-raw,rate=16000,channels=1",
             "!", "opusenc", "bitrate=24000", "!", "oggmux",
             "!", "filesink", "location=" + voice_path],
            stdout=subprocess.DEVNULL, stderr=errf,
            preexec_fn=_pdeathsig)  # Mikrofon darf die App NIE ueberleben
        errf.close()
        # Sofortiger Tod (z.B. Berechtigung fehlt) sofort und WOERTLICH melden
        time.sleep(0.4)
        if voice_process.poll() is not None:
            rc = voice_process.returncode
            voice_process = None
            tail = ""
            try:
                with open(errlog) as f:
                    tail = " ".join(f.read().strip().splitlines()[-2:])[:200]
            except Exception:
                pass
            return "recorder exited (code %s): %s" % (rc, tail or "no error output")
        return True
    except Exception as e:
        voice_process = None
        return str(e)

def voice_stop():
    """Aufnahme beenden; liefert den Dateipfad (oder Fehlertext)."""
    global voice_process
    if not voice_process:
        return ""
    try:
        voice_process.send_signal(signal.SIGINT)
        voice_process.wait(timeout=5)
    except Exception:
        voice_process.kill()
    voice_process = None
    if voice_path and os.path.exists(voice_path) and os.path.getsize(voice_path) > 0:
        return voice_path
    return ""

def voice_cancel():
    """Aufnahme verwerfen und Datei loeschen."""
    global voice_process, voice_path
    if voice_process:
        try:
            voice_process.kill()
        except Exception:
            pass
        voice_process = None
    if voice_path and os.path.exists(voice_path):
        try:
            os.remove(voice_path)
        except Exception:
            pass
    voice_path = None
    return True

def daemon_enabled():
    try:
        r = subprocess.run(["systemctl", "--user", "is-enabled", DAEMON_UNIT],
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() == "enabled"
    except Exception:
        return False

def stop_daemon_via_quit():
    """Sandbox-tauglicher Daemon-Stopp: /quit statt systemctl (das die
    Sandbox verbietet). Sauberer Exit -> Restart=on-failure zieht nicht
    neu hoch. Danach Kind-Backend nachstarten, damit die offene App
    nicht ohne Backend dasteht. Der Autostart-Symlink bleibt bestehen -
    beim naechsten Login beendet der Watchdog den Daemon selbst wieder,
    solange Benachrichtigungen aus sind."""
    port = find_backend_port()
    if port:
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/quit" % port, timeout=2)
        except Exception:
            pass
        for _ in range(30):
            if not find_backend_port():
                break
            time.sleep(0.2)
    start()
    return True

def daemon_set(enable):
    """Daemon ein-/ausschalten MIT sauberer Uebergabe. Liefert (ok, meldung).

    Einschalten: erst das eigene Kind-Backend beenden (sonst laufen zwei
    Backends mit denselben Credentials - WhatsApp kickt eine Verbindung),
    dann den Daemon starten und warten, bis er den Port haelt; die GUI
    laeuft am selben Port nahtlos weiter.
    Ausschalten: Daemon stoppen, dann sofort ein Kind-Backend nachstarten,
    damit die offene App nicht ohne Backend dasteht.
    Innerhalb der Sailjail-Sandbox kann systemctl blockiert sein - dann
    bekommt der Nutzer die Terminal-Kommandos gezeigt (Fallback in der UI)."""
    try:
        subprocess.run(["systemctl", "--user", "daemon-reload"],
                       capture_output=True, timeout=5)
        if enable:
            stop()  # Kind-Backend raeumen, Port freigeben
            r = subprocess.run(["systemctl", "--user", "enable", "--now", DAEMON_UNIT],
                               capture_output=True, text=True, timeout=10)
            if r.returncode == 0:
                for _ in range(40):  # bis 8s auf den Daemon warten
                    if find_backend_port():
                        return True, "ok"
                    time.sleep(0.2)
                return False, "daemon enabled but backend did not come up - check journalctl --user -u " + DAEMON_UNIT
        else:
            r = subprocess.run(["systemctl", "--user", "disable", "--now", DAEMON_UNIT],
                               capture_output=True, text=True, timeout=10)
            if r.returncode == 0:
                start()  # Kind-Backend fuer die laufende Sitzung nachstarten
                return True, "ok"
        return False, (r.stderr or r.stdout or "systemctl failed").strip()
    except Exception as e:
        return False, str(e)

def installed_version():
    try:
        with open("/usr/share/harbour-badsapp/VERSION") as f:
            return f.read().strip()
    except Exception:
        return None

def backend_version(port):
    """Version des laufenden Backends - None heisst NICHT 'veraltet',
    sondern 'gerade keine Antwort' (z.B. waehrend eines Uploads ist das
    Geraet beschaeftigt). Der Aufrufer darf daraus keinen Versionskonflikt
    machen, sonst killt er ein gesundes Backend mitten im Senden."""
    try:
        import json
        with urllib.request.urlopen("http://127.0.0.1:%d/status" % port, timeout=8) as r:
            return json.loads(r.read().decode()).get("version")
    except Exception:
        return None

def stop_stale_backend(port):
    """Altes Backend beenden: erst hoeflich per /quit, dann pkill."""
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/quit" % port, timeout=2)
    except Exception:
        pass  # alte Backends kennen /quit nicht
    for _ in range(20):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/status" % port, timeout=1)
            time.sleep(0.1)
        except Exception:
            return True  # Port frei
    subprocess.call(["pkill", "-f", "/usr/share/harbour-badsapp/wa-backend|harbour-badsapp-daemon"])
    time.sleep(0.5)
    return True

def find_backend_port():
    """Return the port of a running backend, or None."""
    data_dir = os.path.expanduser("~/.local/share/harbour/harbour-badsapp")
    candidates = []
    try:
        with open(os.path.join(data_dir, "backend.port")) as f:
            candidates.append(int(f.read().strip()))
    except Exception:
        pass
    candidates += [p for p in range(8185, 8190) if p not in candidates]
    for p in candidates:
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/status" % p, timeout=5)
            return p
        except Exception:
            continue
    return None

def _take_over_old_data(data_dir):
    """One-time copy of the data of harbour-whatsapp, where BadsApp comes
    from: the pairing, the messages and the settings of the first account.
    The marker makes sure it never happens again, whatever the user resets
    later. The other application should not be used any more afterwards:
    both would share one WhatsApp session."""
    import shutil
    marker = os.path.join(data_dir, ".taken-over")
    old_dir = os.path.expanduser("~/.local/share/harbour/harbour-whatsapp")
    if os.path.exists(marker) or os.path.exists(os.path.join(data_dir, "wa.db")):
        return
    try:
        with open(marker, "w") as f:
            f.write("1")
        if not os.path.exists(os.path.join(old_dir, "wa.db")):
            return
        skip = {"backend.port", "backend.log", "backend.log.old", "accounts",
                "accounts.json", "ui-debug.log", "history-import.log"}
        for name in os.listdir(old_dir):
            if name in skip or name.endswith("-shm"):
                continue
            src, dst = os.path.join(old_dir, name), os.path.join(data_dir, name)
            if os.path.isdir(src):
                shutil.copytree(src, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(src, dst)
        with open(os.path.join(data_dir, ".legacy-key-wanted"), "w") as f:
            f.write("1")
        print("data of harbour-whatsapp taken over")
    except Exception as e:
        print("taking over the data of harbour-whatsapp failed: %r" % (e,))


def start():
    global backend_process
    # Under Sailjail (OrganizationName=harbour) the persistent app data dir is
    # ~/.local/share/harbour/harbour-badsapp - the old path was not persisted,
    # which made the login disappear on every app restart.
    data_dir = os.path.expanduser("~/.local/share/harbour/harbour-badsapp")
    os.makedirs(data_dir, exist_ok=True)
    # backend.log wuchs bisher unbegrenzt (Feldbericht: 600 kB) - beim
    # Start auf die letzten 128 kB stutzen, Kopfzeile markiert den Schnitt
    try:
        logp = os.path.join(data_dir, "backend.log")
        if os.path.exists(logp) and os.path.getsize(logp) > 512 * 1024:
            with open(logp, "rb") as f:
                f.seek(-128 * 1024, os.SEEK_END)
                tail = f.read()
            with open(logp, "wb") as f:
                f.write(b"[log trimmed at startup]\n")
                f.write(tail)
    except Exception:
        pass
    # Die fruehere Einmal-Migration aus ~/.local/share/harbour-badsapp ist
    # entfernt: sie hat nach "Reset & pair again" die dort liegende uralte
    # Klartext-wa.db immer wieder zurueckkopiert und so eine Endlosschleife
    # mit relogin_required erzeugt. Wer noch Altdaten dort hat, paart unter
    # der Secrets-only-Policy ohnehin neu.
    
    _take_over_old_data(data_dir)

    # Check if already running (scan the port range the backend may use)
    port = find_backend_port()
    if port:
        want = installed_version()
        have = backend_version(port)
        # NUR bei tatsaechlich abweichender Version ersetzen. Frueher galt
        # auch ein Timeout (have=None) als Konflikt - genau das schoss das
        # Backend waehrend eines laufenden Medien-Uploads ab: Anfrage ohne
        # Antwort, nichts gesendet, keine Fehlermeldung
        if want is not None and have is not None and have != want:
            # Veraltetes Backend von vor dem Update. ABER: ist es der
            # DAEMON, gehoert er systemd und darf NIE per /quit ersetzt
            # werden - /quit ist Exit 0, Restart=on-failure zieht nicht
            # neu hoch, und nach dem Schliessen der App laeuft dann GAR
            # NICHTS mehr (Lehrstueck vom 31.07., 17:16). Der Daemon wird
            # ueber den Exit-1-Weg getauscht: QML-Trigger beim Anheften
            # bzw. sein eigener VERSION-Poller binnen 5 Minuten.
            is_daemon = False
            try:
                r = urllib.request.urlopen("http://127.0.0.1:%d/status" % port, timeout=3)
                is_daemon = bool(json.loads(r.read().decode()).get("daemon"))
            except Exception as e:
                # NICHT verschlucken: genau hier starb die Wache still an
                # einem NameError (json war nur lokal in backend_version
                # importiert), is_daemon blieb False und /quit erledigte
                # den Daemon endgueltig. Ein Fehlschlag muss sichtbar sein
                print("daemon check failed (%r) - treating as own child" % (e,))
            if is_daemon:
                pyotherside.send('backendReady', True, port)
                return True
            # eigenes Kind von vor dem Update -> ersetzen wie gehabt
            stop_stale_backend(port)
            port = None
        else:
            pyotherside.send('backendReady', True, port)
            return True
    
    # Start backend
    if backend_process is None or backend_process.poll() is not None:
        # keep a log so users can actually report backend errors
        log_path = os.path.join(data_dir, "backend.log")
        try:
            if os.path.exists(log_path) and os.path.getsize(log_path) > 1024 * 1024:
                os.replace(log_path, log_path + ".old")
            log_file = open(log_path, "a")
        except Exception:
            log_file = subprocess.DEVNULL
        backend_process = subprocess.Popen(
            ["/usr/share/harbour-badsapp/wa-backend"],
            cwd=data_dir,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            preexec_fn=_pdeathsig
        )
        
        # Wait for backend to be ready. Cold start after a reboot can be slow
        # because sailfishsecretsd may still be coming up, so be patient
        # (up to ~25 s) and retry once if the backend exits early.
        for attempt in range(2):
            for i in range(250):
                port = find_backend_port()
                if port:
                    pyotherside.send('backendReady', True, port)
                    return True
                if backend_process.poll() is not None:
                    break  # backend exited - see backend.log; maybe retry
                time.sleep(0.1)
            # backend died before binding the port: try one more time
            if backend_process.poll() is not None and attempt == 0:
                time.sleep(1.0)
                try:
                    log_file2 = open(log_path, "a")
                except Exception:
                    log_file2 = subprocess.DEVNULL
                backend_process = subprocess.Popen(
                    ["/usr/share/harbour-badsapp/wa-backend"],
                    cwd=data_dir,
                    stdout=log_file2,
                    stderr=subprocess.STDOUT,
                    preexec_fn=_pdeathsig
                )
                continue
            break
    
    pyotherside.send('backendReady', False, 0)
    return False

def stop():
    global backend_process
    video_stop()
    for proc in list(extra_processes.values()):
        if proc.poll() is None:
            proc.terminate()
    extra_processes.clear()
    if backend_process:
        backend_process.terminate()
        try:
            backend_process.wait(timeout=2)
        except:
            backend_process.kill()
        backend_process = None



# --- History import from WhatsUp -------------------------------------------
# A linked device only receives what the phone still holds when it is paired.
# WhatsUp, another client, may hold more for the same account. Its database is
# copied (the sandbox lets its directory in read-only) and read here, because
# the SQLite of the Python runtime understands its schema while the one built
# into the backend does not. The converted messages go to the backend through
# its /import route. tools/import-whatsup.py does the same from a shell.

WHATSUP_DIR = os.path.expanduser("~/.local/share/harbour-whatsup")
APP_DATA_DIR = os.path.expanduser("~/.local/share/harbour/harbour-badsapp")
WHATSUP_IMPORT_FILE = "import-whatsup.json"
# WhatsUp kind -> (our media type, marker shown when the file is missing)
WHATSUP_KINDS = {
    "image": ("image", "\U0001F4F7"),
    "video": ("video", "\U0001F3A5"),
    "gif": ("video", "\U0001F3A5"),
    "document": ("document", "\U0001F4C4"),
    "voice": ("audio", "\U0001F3A4"),
    "sticker": ("sticker", "\U0001F5BC"),
    "album": ("", "\U0001F5BC"),
}
# WhatsUp delivery_state -> our status (1 sent, 2 delivered, 3 read)
WHATSUP_DELIVERY = {2: 1, 3: 2, 4: 3}


def _jid_user(jid):
    return jid.split("@")[0].split(":")[0] if jid else ""


def _whatsup_open(port, data_dir):
    """Open a private copy of the WhatsUp database of the paired account.
    Returns (connection, own number, temporary directory)."""
    import shutil
    import sqlite3
    import tempfile
    with urllib.request.urlopen("http://127.0.0.1:%d/status" % int(port), timeout=10) as r:
        phone = json.load(r).get("phone", "")
    if not phone:
        raise RuntimeError("not paired")
    with open(os.path.join(WHATSUP_DIR, "accounts.json")) as f:
        accounts = json.load(f).get("accounts", [])
    ids = [a["id"] for a in accounts if _jid_user(a.get("jid", "")) == phone]
    if not ids or ids[0] != os.path.basename(ids[0]):
        raise RuntimeError("no WhatsUp account for this number")
    src = os.path.join(WHATSUP_DIR, "accounts", ids[0], "whatsappd.db")
    tmp = tempfile.mkdtemp(prefix=".whatsup-copy-", dir=data_dir)
    dst = os.path.join(tmp, "copy.db")
    shutil.copyfile(src, dst)
    for suffix in ("-wal", "-shm"):
        if os.path.exists(src + suffix):
            shutil.copyfile(src + suffix, dst + suffix)
    con = sqlite3.connect(dst)
    con.row_factory = sqlite3.Row
    return con, phone, tmp


def _seconds(ts):
    ts = int(ts or 0)
    return ts // 1000 if ts > 100000000000 else ts


def whatsup_probe(port, data_dir=None):
    """What WhatsUp holds for the paired account (counts only)."""
    if data_dir is None:
        # The data directory follows from the port range of the account
        data_dir = _slot_dir(max(0, (int(port) - 8185) // 10))
    import shutil
    info = {"available": False, "messages": 0, "chats": 0, "oldest": 0}
    tmp = None
    try:
        con, _phone, tmp = _whatsup_open(port, data_dir)
        n, chats, oldest = con.execute(
            "select count(*), count(distinct chat_jid), min(timestamp) from messages").fetchone()
        con.close()
        info.update(available=n > 0, messages=n, chats=chats, oldest=_seconds(oldest))
    except Exception as e:
        info["error"] = str(e)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return info


def whatsup_import(port, data_dir=None):
    """Convert the WhatsUp messages and hand them to the backend."""
    if data_dir is None:
        # The data directory follows from the port range of the account
        data_dir = _slot_dir(max(0, (int(port) - 8185) // 10))
    import shutil
    tmp = None
    try:
        con, phone, tmp = _whatsup_open(port, data_dir)
        aliases = {_jid_user(a): _jid_user(c)
                   for a, c in con.execute("select alias, canonical from jid_aliases")}
        media_dir = os.path.join(data_dir, "media", "Imported")
        out = []
        rows = con.execute(
            "select m.*, mm.local_path, mm.mime_type, mm.file_name, mm.file_size "
            "from messages m left join message_media mm on mm.message_id = m.id "
            "order by m.timestamp")
        for r in rows:
            chat = _jid_user(r["chat_jid"])
            msg = {"id": r["wa_id"], "chatJid": chat, "timestamp": _seconds(r["timestamp"]),
                   "fromMe": bool(r["from_me"]), "text": r["body"] or ""}
            if r["from_me"]:
                msg["sender"] = phone
                msg["status"] = WHATSUP_DELIVERY.get(r["delivery_state"], 1)
            elif r["sender_jid"]:
                s = _jid_user(r["sender_jid"])
                if r["sender_jid"].endswith("@lid"):
                    if s in aliases:
                        s = aliases[s]
                    else:
                        msg["senderIsLid"] = True
                msg["sender"] = s
            else:
                msg["sender"] = "" if r["chat_jid"].endswith("@g.us") else chat
            if r["forwarded"]:
                msg["forwarded"] = True
            if r["quoted_wa_id"]:
                msg["quotedId"] = r["quoted_wa_id"]
            kind = r["kind"] or "text"
            if kind == "poll":
                msg["text"] = "\U0001F4CA " + msg["text"]
            elif kind != "text":
                media_type, marker = WHATSUP_KINDS.get(kind, ("", "\U0001F4CE"))
                path = r["local_path"]
                copied = False
                if media_type and path and os.path.exists(path):
                    dest = os.path.join(media_dir, "%s_%s" % (r["wa_id"], os.path.basename(path)))
                    try:
                        os.makedirs(media_dir, exist_ok=True)
                        if not os.path.exists(dest):
                            shutil.copyfile(path, dest)
                        msg.update(mediaType=media_type, localPath=dest,
                                   mimeType=r["mime_type"] or "",
                                   fileName=r["file_name"] or os.path.basename(path),
                                   fileSize=int(r["file_size"] or 0))
                        copied = True
                    except Exception:
                        pass
                if not copied:
                    # Never downloaded by WhatsUp: keep a marker so the
                    # message still shows in the conversation
                    msg["text"] = " ".join(
                        x for x in (marker, r["file_name"] or "", msg["text"]) if x)
            out.append(msg)
        con.close()
        target = os.path.join(data_dir, WHATSUP_IMPORT_FILE)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(out, f)
        with urllib.request.urlopen("http://127.0.0.1:%d/import?file=%s"
                                    % (int(port), WHATSUP_IMPORT_FILE), timeout=120) as resp:
            return json.load(resp)
    except Exception as e:
        return {"error": str(e)}
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


# --- Several accounts ------------------------------------------------------
# Each account is a backend of its own ("slot"): slot 0 is the first account,
# started by start() as always; further slots live in accounts/<slot>/ under
# the data directory and listen on their own port range (8185 + 10 * slot).
# accounts.json holds what the UI shows: name, emoji, selected view.

ACCOUNTS_FILE = os.path.join(APP_DATA_DIR, "accounts.json")
MAX_ACCOUNTS = 4
extra_processes = {}


def _slot_dir(slot):
    return APP_DATA_DIR if int(slot) == 0 else os.path.join(APP_DATA_DIR, "accounts", str(int(slot)))


def _slot_port(slot):
    """Port of the running backend of a slot, or 0."""
    slot = int(slot)
    if slot == 0:
        return find_backend_port() or 0
    candidates = []
    try:
        with open(os.path.join(_slot_dir(slot), "backend.port")) as f:
            candidates.append(int(f.read().strip()))
    except Exception:
        pass
    base = 8185 + 10 * slot
    candidates += [p for p in range(base, base + 5) if p not in candidates]
    for p in candidates:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/status" % p, timeout=2) as r:
                if json.load(r).get("slot", 0) == slot:
                    return p
        except Exception:
            continue
    return 0


def _accounts_load():
    try:
        with open(ACCOUNTS_FILE) as f:
            reg = json.load(f)
    except Exception:
        reg = {}
    accounts = reg.get("accounts") or [{"slot": 0, "name": "", "emoji": ""}]
    if not any(a.get("slot") == 0 for a in accounts):
        accounts.insert(0, {"slot": 0, "name": "", "emoji": ""})
    return {"accounts": accounts, "unified": bool(reg.get("unified", False)),
            "current": int(reg.get("current", 0))}


def _accounts_store(reg):
    os.makedirs(APP_DATA_DIR, exist_ok=True)
    fd = os.open(ACCOUNTS_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"accounts": [{"slot": a["slot"], "name": a.get("name", ""),
                                 "emoji": a.get("emoji", ""),
                                 "color": a.get("color", "")} for a in reg["accounts"]],
                   "unified": reg["unified"], "current": reg["current"]}, f)


def _slot_start(slot):
    """Start the backend of a further slot unless it is already running."""
    slot = int(slot)
    port = _slot_port(slot)
    if port:
        want, have = installed_version(), backend_version(port)
        if want is None or have is None or have == want:
            return port
        try:  # left over from before an update: replace it
            urllib.request.urlopen("http://127.0.0.1:%d/quit" % port, timeout=2)
        except Exception:
            pass
        time.sleep(1.0)
    d = _slot_dir(slot)
    os.makedirs(d, exist_ok=True)
    try:
        log_file = open(os.path.join(d, "backend.log"), "a")
    except Exception:
        log_file = subprocess.DEVNULL
    env = dict(os.environ, WA_SLOT=str(slot))
    env.pop("WA_DAEMON", None)
    extra_processes[slot] = subprocess.Popen(
        ["/usr/share/harbour-badsapp/wa-backend"], cwd=d, env=env,
        stdout=log_file, stderr=subprocess.STDOUT, preexec_fn=_pdeathsig)
    for _ in range(150):
        port = _slot_port(slot)
        if port or extra_processes[slot].poll() is not None:
            break
        time.sleep(0.1)
    return port


def accounts_get():
    """Registry with the port of every account; starts the further slots."""
    reg = _accounts_load()
    for a in reg["accounts"]:
        a["port"] = _slot_port(0) if a["slot"] == 0 else _slot_start(a["slot"])
    return reg


def accounts_set_view(unified, current):
    reg = _accounts_load()
    reg["unified"], reg["current"] = bool(unified), int(current)
    _accounts_store(reg)
    return True


def account_edit(slot, name, emoji, color=""):
    reg = _accounts_load()
    for a in reg["accounts"]:
        if a["slot"] == int(slot):
            a["name"], a["emoji"], a["color"] = name, emoji, color
    _accounts_store(reg)
    return accounts_get()


def account_add(name, emoji, color=""):
    reg = _accounts_load()
    used = {a["slot"] for a in reg["accounts"]}
    free = [s for s in range(1, MAX_ACCOUNTS) if s not in used]
    if not free:
        return accounts_get()
    reg["accounts"].append({"slot": free[0], "name": name, "emoji": emoji, "color": color})
    reg["unified"], reg["current"] = False, len(reg["accounts"]) - 1
    _accounts_store(reg)
    return accounts_get()


def account_remove(slot):
    """Unlink a further account and delete its data. Slot 0 cannot go.
    The registry of the result carries "error" when something went wrong."""
    import shutil
    slot = int(slot)
    if slot == 0:
        return accounts_get()
    error = ""
    try:
        port = _slot_port(slot)
        if port:
            for path in ("/logout", "/quit"):
                try:
                    urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=20)
                except Exception:
                    pass
            for _ in range(30):     # let it go before its files are taken away
                if not _slot_port(slot):
                    break
                time.sleep(0.2)
        proc = extra_processes.pop(slot, None)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
        d = _slot_dir(slot)
        shutil.rmtree(d, ignore_errors=True)
        if os.path.exists(d):
            error = "could not delete " + d
        reg = _accounts_load()
        reg["accounts"] = [a for a in reg["accounts"] if a["slot"] != slot]
        reg["current"], reg["unified"] = 0, False
        _accounts_store(reg)
    except Exception as e:
        error = repr(e)
    result = accounts_get()
    if error:
        result["error"] = error
    return result


# ---- video helper for calls ----
# The helper owns the camera and the decoder during a video call and talks to
# the backend that carries the call (see video_helper.py).

video_process = None


def video_start(port):
    """Start the video helper for the backend on this port (once)."""
    global video_process
    if video_process is not None and video_process.poll() is None:
        return True
    helper = "/usr/share/harbour-badsapp/video_helper.py"
    data_dir = os.path.expanduser("~/.local/share/harbour/harbour-badsapp")
    log_path = os.path.join(data_dir, "video.log")
    try:
        # Appended, so that a helper that keeps failing leaves its trace;
        # kept short across calls
        if os.path.exists(log_path) and os.path.getsize(log_path) > 200000:
            os.remove(log_path)
        log = open(log_path, "a")
        log.write("--- helper started %s for port %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), port))
        log.flush()
        video_process = subprocess.Popen(
            ["/usr/bin/python3", "-u", helper, str(int(port))],
            stdout=log, stderr=subprocess.STDOUT, cwd=data_dir)
        return True
    except Exception as e:
        try:
            with open(log_path, "a") as f:
                f.write("helper failed to start: %s\n" % e)
        except Exception:
            pass
        return False


def video_stop():
    """Stop the video helper if it is still there."""
    global video_process
    proc, video_process = video_process, None
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
    return True

