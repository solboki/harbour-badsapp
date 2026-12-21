# BadsApp

Native WhatsApp client for Sailfish OS with several accounts, a unified
inbox, voice and video calls, and notifications while the application is
closed. BadsApp is a linked device of an existing WhatsApp account; it is
not affiliated with WhatsApp or Meta.

BadsApp is derived from [harbour-whatsapp](https://github.com/smatkovi/harbour-whatsapp)
by smatkovi (MIT) and keeps its history. What it adds:

- several accounts, each with its own name, sign and colour, and a unified
  inbox;
- pairing by QR code as well as by code, with a country selector;
- a background service (Rust, `service/`) that keeps one backend per account
  running, so that notifications arrive while the application is closed;
- video calls (`video_helper.py`: camera and decoder through GStreamer),
  adding a participant to a call, calls from the pulley menu;
- saving, forwarding and sharing received media, media on the memory card;
- the interface in 46 languages (`qml/translations.js`, maintained with
  `tools/translations.py`).

`third_party/meowcaller` is a copy of
[meowcaller](https://github.com/purpshell/meowcaller) (MIT) at the revision
required by `backend/go.mod`, with one addition: the rotation of outgoing
video (`badsapp_orientation.go`).

## Installation

[![Add to Harpoon](add-to-harpoon.png)](https://github.com/JuhaniLehtimaeki/Harpoon)

With [Harpoon](https://github.com/JuhaniLehtimaeki/Harpoon), scan this code
(or add `https://github.com/solboki/harbour-badsapp`): Harpoon installs the
package and follows its updates.

Or download the RPM from the [releases page](https://github.com/solboki/harbour-badsapp/releases)
and install it with `devel-su rpm -U harbour-badsapp-*.rpm`.

## Credits

- [harbour-whatsapp](https://github.com/smatkovi/harbour-whatsapp) by
  Sebastian Matkovich (smatkovi), MIT: the application BadsApp is derived
  from, and most of its code.
- [whatsmeow](https://github.com/tulir/whatsmeow) by Tulir Asokan and its
  contributors, MPL-2.0: the WhatsApp protocol library everything rests on.
- [meowcaller](https://github.com/purpshell/meowcaller) by Rajeh Taher
  (purpshell), MIT: voice and video calls.
- [SpeexDSP](https://www.speex.org/) by the Xiph.Org Foundation, BSD: echo
  cancellation (`backend/speexdsp`).
- The testers and translators of harbour-whatsapp named on the About page.

BadsApp itself is under the MIT licence (see `LICENSE`).

The rest of this document comes from harbour-whatsapp and still describes
its build; names and paths there refer to the original project.

---

# harbour-whatsapp

Native WhatsApp client for Sailfish OS using whatsmeow library.

## Requirements

- Sailfish OS 4.5+ device (tested on 5.1, Xperia 10 V)
- For building: Go **1.26 or newer** (the whatsmeow dependency requires it)

## Installing (prebuilt RPM)

Download the RPM for your architecture (aarch64 for most modern devices,
armv7hl for older 32-bit ones) from OpenRepos or the GitHub releases, then:

```bash
devel-su rpm -U ~/Downloads/harbour-whatsapp-*.rpm
```

On first start, pair the app as a linked device: WhatsApp on your phone →
Settings → Linked devices → Link with phone number, and enter the pairing
code the app shows. The app ships with minimal sandbox permissions
(Internet, Secrets); optional features are enabled by copy-paste commands
found in the app's Settings page:
- **Media storage** access (save/pick files outside the sandbox)
- **Location** (send your position / share live location)
- **Contacts** (address book suggestions, opt-in inside the app as well)
- **Audio** and **Microphone** (voice calls: earpiece/speaker routing and the microphone; without them a call connects but stays silent)

Encryption of the local database strictly requires Sailfish Secrets - the
app refuses to run unencrypted and will guide you through a reset if an
old unencrypted database is found.

## Building from source

### A) On the Sailfish device itself

Go 1.26+ is not in the Jolla repos, but community repositories carry it.
With the Rikudou_Sennin OpenRepos repository enabled (via Storeman):

```bash
# Toolchain + build dependencies
devel-su zypper in --repo openrepos-Rikudou_Sennin go
devel-su pkcon install gcc sqlcipher-devel rpm-build

git clone https://github.com/smatkovi/harbour-whatsapp.git
cd harbour-whatsapp
./build.sh

devel-su rpm -U ~/rpmbuild/RPMS/$(uname -m)/harbour-whatsapp-*.rpm
```

This builds the backend dynamically against the device's SQLCipher.

### B) Cross-compiling on a Linux desktop (recommended)

Produces fully static backend binaries - no runtime dependencies on the
device beyond a stock Sailfish OS:

```bash
# Debian/Ubuntu example
sudo apt install golang gcc-aarch64-linux-gnu gcc-arm-linux-gnueabihf rpm

git clone https://github.com/smatkovi/harbour-whatsapp.git
cd harbour-whatsapp/backend

VERSION=$(grep '^Version:' ../rpm/harbour-whatsapp.spec | awk '{print $2}')

# aarch64 (64-bit devices)
CGO_ENABLED=1 GOOS=linux GOARCH=arm64 CC=aarch64-linux-gnu-gcc \
  go build -tags netgo,osusergo \
  -ldflags "-s -w -X main.version=$VERSION -linkmode external -extldflags '-static'" \
  -o wa-backend .

# armv7hl (32-bit devices): GOARCH=arm GOARM=7 CC=arm-linux-gnueabihf-gcc

# Then package (see rpm/harbour-whatsapp.spec; sources are the wa-backend
# binary plus qml/, start_backend.py, harbour-whatsapp.desktop, icons/)
```

The committed `go.sum` makes builds reproducible - a fresh clone compiles
without running `go mod tidy` first.

## Structure
```
harbour-whatsapp-src/
├── backend/           # Go source files
│   ├── main.go
│   ├── secrets.go
│   ├── go.mod
│   └── go.sum
├── qml/               # QML UI
│   └── harbour-whatsapp.qml
├── icons/             # App icons
│   └── hicolor/
├── rpm/               # RPM spec
│   └── harbour-whatsapp.spec
├── harbour-whatsapp.desktop
├── build.sh
└── README.md
```

## License

MIT
