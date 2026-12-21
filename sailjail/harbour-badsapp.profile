# -*- mode: sh -*-

# Extra sandbox rules for harbour-badsapp, on top of the permissions of its
# desktop file.

# History import: WhatsUp, another WhatsApp client, may hold messages the
# phone no longer has. Its data directory is let in read-only so the app can
# offer to copy that history; nothing is ever written there.
whitelist ${HOME}/.local/share/harbour-whatsup
read-only ${HOME}/.local/share/harbour-whatsup

# First start: the data of harbour-whatsapp, the application BadsApp comes
# from, is copied once. Read-only, nothing is ever written there.
whitelist ${HOME}/.local/share/harbour/harbour-whatsapp
read-only ${HOME}/.local/share/harbour/harbour-whatsapp

# The video helper of calls is a Python program of its own
private-bin python3
