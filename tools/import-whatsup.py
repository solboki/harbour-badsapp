#!/usr/bin/env python3
"""Copy the message history kept by WhatsUp into harbour-badsapp.

A linked device only receives what the phone still holds when it is paired.
WhatsUp may hold older messages; this script reads its database (read-only),
converts the messages of the account harbour-badsapp is paired with, and
hands them to the running backend through its /import route.

Run it outside the sandbox, as the device user, while the app is running:

    python3 tools/import-whatsup.py            # dry run, prints the counts
    python3 tools/import-whatsup.py --import   # really import
"""
import json
import os
import shutil
import sqlite3
import sys
import urllib.request

HOME = os.path.expanduser("~")
WHATSUP = os.path.join(HOME, ".local/share/harbour-whatsup")
APPDIR = os.path.join(HOME, ".local/share/harbour/harbour-badsapp")
MEDIA_DIR = os.path.join(APPDIR, "media", "Imported")
IMPORT_FILE = "import-whatsup.json"

# WhatsUp kind -> (our mediaType, marker shown when the file is not available)
KINDS = {
    "image": ("image", "\U0001F4F7"),
    "video": ("video", "\U0001F3A5"),
    "gif": ("video", "\U0001F3A5"),
    "document": ("document", "\U0001F4C4"),
    "voice": ("audio", "\U0001F3A4"),
    "sticker": ("sticker", "\U0001F5BC"),
    "album": ("", "\U0001F5BC"),
}
# WhatsUp delivery_state -> our status (1 sent, 2 delivered, 3 read)
DELIVERY = {2: 1, 3: 2, 4: 3}


def user(jid):
    return jid.split("@")[0].split(":")[0] if jid else ""


def backend(path):
    port = open(os.path.join(APPDIR, "backend.port")).read().strip()
    with urllib.request.urlopen("http://127.0.0.1:%s%s" % (port, path), timeout=60) as r:
        return json.load(r)


def main():
    really = "--import" in sys.argv
    phone = backend("/status").get("phone", "")
    if not phone:
        sys.exit("harbour-badsapp is not paired")

    accounts = json.load(open(os.path.join(WHATSUP, "accounts.json")))["accounts"]
    match = [a for a in accounts if user(a.get("jid", "")) == phone]
    if not match:
        sys.exit("WhatsUp has no account for the number harbour-badsapp is paired with")
    db = os.path.join(WHATSUP, "accounts", match[0]["id"], "whatsappd.db")
    con = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    con.row_factory = sqlite3.Row

    aliases = {user(a): user(c) for a, c in con.execute("select alias, canonical from jid_aliases")}
    out, stats = [], {"text": 0, "media with file": 0, "media without file": 0, "unresolved sender": 0}
    rows = con.execute(
        "select m.*, mm.local_path, mm.mime_type, mm.file_name, mm.file_size "
        "from messages m left join message_media mm on mm.message_id = m.id order by m.timestamp")
    for r in rows:
        chat = user(r["chat_jid"])
        is_group = r["chat_jid"].endswith("@g.us")
        msg = {"id": r["wa_id"], "chatJid": chat, "timestamp": int(r["timestamp"]),
               "fromMe": bool(r["from_me"]), "text": r["body"] or ""}
        if r["from_me"]:
            msg["sender"] = phone
            msg["status"] = DELIVERY.get(r["delivery_state"], 1)
        elif r["sender_jid"]:
            s = user(r["sender_jid"])
            if r["sender_jid"].endswith("@lid"):
                if s in aliases:
                    s = aliases[s]
                else:
                    msg["senderIsLid"] = True
                    stats["unresolved sender"] += 1
            msg["sender"] = s
        else:
            msg["sender"] = "" if is_group else chat
        if r["forwarded"]:
            msg["forwarded"] = True
        if r["quoted_wa_id"]:
            msg["quotedId"] = r["quoted_wa_id"]

        kind = r["kind"]
        if kind == "text":
            stats["text"] += 1
        elif kind == "poll":
            msg["text"] = "\U0001F4CA " + msg["text"]
            stats["text"] += 1
        else:
            media_type, marker = KINDS.get(kind, ("", "\U0001F4CE"))
            path = r["local_path"]
            if media_type and path and os.path.exists(path):
                dest = os.path.join(MEDIA_DIR, "%s_%s" % (r["wa_id"], os.path.basename(path)))
                if really:
                    os.makedirs(MEDIA_DIR, exist_ok=True)
                    if not os.path.exists(dest):
                        shutil.copy2(path, dest)
                msg.update(mediaType=media_type, localPath=dest, mimeType=r["mime_type"] or "",
                           fileName=r["file_name"] or os.path.basename(path),
                           fileSize=int(r["file_size"] or 0))
                stats["media with file"] += 1
            else:
                # The file was never downloaded by WhatsUp: keep a marker
                # so the message still shows in the conversation
                label = r["file_name"] or ""
                msg["text"] = " ".join(x for x in (marker, label, msg["text"]) if x)
                stats["media without file"] += 1
        out.append(msg)

    print("account matched, %d messages in %d conversations: %s"
          % (len(out), len({m["chatJid"] for m in out}), stats))
    if not really:
        print("dry run - nothing written; pass --import to import")
        return
    target = os.path.join(APPDIR, IMPORT_FILE)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(out, f)
    print("backend answered:", backend("/import?file=" + IMPORT_FILE))


if __name__ == "__main__":
    main()
