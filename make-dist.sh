#!/bin/sh
# Builds the RPMs into dist/ from binaries that are already compiled:
#
#   ./make-dist.sh <rpm arch>=<backend binary>:<service binary> ...
#
# for example
#   ./make-dist.sh aarch64=build/wa-backend-arm64:service/target/aarch64-unknown-linux-gnu/release/harbour-badsapp-service
#
# RELEASE=<n> overrides the Release of the spec (test builds).
set -e
cd "$(dirname "$0")"
TOP=$(pwd)
V=$(awk '/^Version:/ {print $2}' rpm/harbour-badsapp.spec)
R=${RELEASE:-$(awk '/^Release:/ {print $2}' rpm/harbour-badsapp.spec)}
[ $# -gt 0 ] || { echo "usage: $0 <rpm arch>=<backend binary>:<service binary> ..." >&2; exit 1; }

rm -rf dist rpmbuild
mkdir -p dist
for pair in "$@"; do
    ARCH=${pair%%=*}
    BINS=${pair#*=}
    BACKEND=$(readlink -f "${BINS%%:*}")
    SERVICE=$(readlink -f "${BINS#*:}")
    [ -f "$BACKEND" ] || { echo "no backend binary for $ARCH" >&2; exit 1; }
    [ -f "$SERVICE" ] || { echo "no service binary for $ARCH" >&2; exit 1; }
    T="$TOP/rpmbuild/$ARCH"
    mkdir -p "$T/BUILD" "$T/RPMS" "$T/SOURCES" "$T/SPECS" "$T/SRPMS"
    cp -r qml icons sailjail "$T/SOURCES/"
    cp "$BACKEND" "$T/SOURCES/wa-backend"
    cp "$SERVICE" "$T/SOURCES/harbour-badsapp-service"
    cp start_backend.py video_helper.py harbour-badsapp.desktop \
       harbour-badsapp-daemon.desktop harbour-badsapp-share.desktop \
       service/data/harbour-badsapp-service.service "$T/SOURCES/"
    sed "s/^Release:.*/Release:    $R/" rpm/harbour-badsapp.spec > "$T/SPECS/harbour-badsapp.spec"
    rpmbuild --define "_topdir $T" --define "_binary_payload w9.gzdio" \
        --target "$ARCH" --nodeps -bb "$T/SPECS/harbour-badsapp.spec"
    cp "$T/RPMS/$ARCH/harbour-badsapp-$V-$R.$ARCH.rpm" dist/
done
rm -rf rpmbuild
ls -l dist
