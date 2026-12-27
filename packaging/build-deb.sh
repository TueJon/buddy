#!/bin/bash
# Builds dist/buddy_VERSION_all.deb from this checkout. Needs no root.
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION="$(sed -nE 's/^VERSION = "(.*)"/\1/p' buddy/ui/__init__.py)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
P="$WORK/root" APP="$WORK/root/usr/share/buddy"
umask 022
mkdir -p "$P/DEBIAN" "$P/usr/bin" "$APP" "$P/usr/share/"{applications,metainfo,gnome-shell/extensions,doc/buddy} dist

# The code of the app and the engine.
cp -r buddy po "$APP/"
mkdir -p "$APP/data"; cp -r data/icons "$APP/data/"
find "$APP" -name __pycache__ -prune -exec rm -rf {} +

# The browser driver in the version of uv.lock, checked against its hash. Ubuntu's own
# packages do not match each other. The bundled Node is left out, nodejs does its job.
read -r URL HASH < <(python3 - <<'E'
import tomllib
lock = tomllib.load(open("uv.lock", "rb"))
wheels = next(p for p in lock["package"] if p["name"] == "playwright")["wheels"]
wheel = next(w for w in wheels if "manylinux" in w["url"] and "x86_64" in w["url"])
print(wheel["url"], wheel["hash"].removeprefix("sha256:"))
E
)
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/buddy-build"; mkdir -p "$CACHE"
FILE="$CACHE/$(basename "$URL")"
[ -f "$FILE" ] || { curl -fsSL "$URL" -o "$FILE.part" && mv "$FILE.part" "$FILE"; }
echo "$HASH  $FILE" | sha256sum -c --quiet
mkdir "$APP/vendor"
python3 -I -m zipfile -e "$FILE" "$APP/vendor"
rm -f "$APP/vendor/playwright/driver/node"

install -m 755 packaging/buddy "$P/usr/bin/buddy"
cp data/*.desktop "$P/usr/share/applications/"
cp data/*.metainfo.xml "$P/usr/share/metainfo/"
cp -r data/icons "$P/usr/share/"
cp -r extension/* "$P/usr/share/gnome-shell/extensions/"
cp LICENSE "$P/usr/share/doc/buddy/copyright"
cat >>"$P/usr/share/doc/buddy/copyright" <<'E'

usr/share/buddy/buddy/wake/*.onnx: see usr/share/buddy/buddy/wake/NOTICE.

usr/share/buddy/vendor/playwright: Copyright Microsoft Corporation, Apache License 2.0.
The licence text is on Debian systems in /usr/share/common-licenses/Apache-2.0.
E
cat >"$P/DEBIAN/control" <<E
Package: buddy
Version: $VERSION
Architecture: all
Maintainer: Jonas Tüchler <TueJon@users.noreply.github.com>
Installed-Size: $(du -sk "$P" | cut -f1)
Section: gnome
Priority: optional
Homepage: https://github.com/TueJon/buddy
Depends: python3 (>= 3.12), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0 (>= 4.18), gir1.2-adw-1 (>= 1.8), gir1.2-secret-1, gir1.2-gst-plugins-base-1.0, gstreamer1.0-plugins-good, gstreamer1.0-pipewire, libxkbcommon0, pulseaudio-utils, python3-greenlet (>= 3.1), python3-pyee (>= 13), python3-typing-extensions, nodejs (>= 18), gnome-shell (>= 50)
Recommends: google-chrome-stable, python3-onnxruntime, python3-numpy
Description: Speak, and your desktop does it
 Buddy sees your screen, clicks and types for you, and starts while you
 are still talking. It asks before a step that it recognizes as sending to other
 people or deleting. It can miss one.
 .
 It needs GNOME on Wayland, Google Chrome and an OpenAI API key. During a session
 the microphone and the shared screens go to OpenAI.
E
dpkg-deb --root-owner-group -Zxz --build "$P" "dist/buddy_${VERSION}_all.deb"
