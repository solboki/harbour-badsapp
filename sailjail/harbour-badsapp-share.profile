# -*- mode: sh -*-

# Extra sandbox rules for harbour-badsapp, on top of the permissions of its
# desktop file.

# History import: WhatsUp, another WhatsApp client, may hold messages the
# phone no longer has. Its data directory is let in read-only so the app can
# offer to copy that history; nothing is ever written there.
whitelist ${HOME}/.local/share/harbour-whatsup
read-only ${HOME}/.local/share/harbour-whatsup
