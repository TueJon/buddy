#!/bin/bash
# Installs Buddy from this checkout for the current user. Needs no root.
#   ./install.sh            install or update
#   ./install.sh --remove   remove it again (keeps settings, history and the key)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
ID=at.jonastuechler.Buddy EXT=buddy@jonastuechler.at
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
START="$DATA/buddy/buddy"
LINK="$HOME/.local/bin/buddy"
# GNOME trusts an existing icon cache, so a new icon stays invisible until it is rebuilt.
refresh_icons() {
  local tool
  tool="$(command -v gtk-update-icon-cache gtk4-update-icon-cache | head -1 || true)"
  if [ -n "$tool" ]; then "$tool" -qft "$DATA/icons/hicolor" || true; fi
  touch "$DATA/icons/hicolor"
}
say() { printf '\033[1;34m•\033[0m %s\n' "$*"; }

if [ "${1:-}" = --remove ]; then
  rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/$ID.desktop" "$DATA/applications/$ID.desktop" "$DATA/icons/hicolor/scalable/apps/$ID.svg" "$DATA/icons/hicolor/symbolic/apps/$ID-symbolic.svg" "$START"
  rm -rf "${DATA:?}/gnome-shell/extensions/$EXT"
  refresh_icons
  [ "$(readlink "$LINK" 2>/dev/null)" = "$START" ] && rm "$LINK"
  PYTHONPATH="$ROOT" /usr/bin/python3 -c 'from buddy.ui import shortcut; shortcut.install("", "")' || true
  say "Removed. Settings and history are still in ~/.config/buddy and ~/.local/state/buddy."
  exit
fi

missing=()
check() { /usr/bin/python3 -c "import gi; gi.require_version('$1', '$2')" 2>/dev/null || missing+=("$3"); }
check Gtk 4.0 gir1.2-gtk-4.0; check Adw 1 gir1.2-adw-1; check Secret 1 gir1.2-secret-1; check Gst 1.0 gir1.2-gst-plugins-base-1.0
/usr/bin/python3 -c "import gi; gi.require_foreign('cairo')" 2>/dev/null || missing+=(python3-gi-cairo)
command -v parec >/dev/null || missing+=(pulseaudio-utils)
for pair in vp8enc:gstreamer1.0-plugins-good pipewiresrc:gstreamer1.0-pipewire; do
  /usr/bin/python3 -c "import gi; gi.require_version('Gst','1.0'); from gi.repository import Gst; Gst.init(None); raise SystemExit(not Gst.ElementFactory.find('${pair%%:*}'))" 2>/dev/null || missing+=("${pair##*:}")
done
if [ ${#missing[@]} -gt 0 ]; then
  echo "Please install these first:  sudo apt install ${missing[*]}" >&2
  exit 1
fi

say "Preparing the engine"
if command -v uv >/dev/null; then
  (cd "$ROOT" && uv sync --quiet --extra guest --extra wake)
else
  [ -x "$ROOT/.venv/bin/python" ] || /usr/bin/python3 -m venv "$ROOT/.venv" || { echo "Please install python3-venv." >&2; exit 1; }
  "$ROOT/.venv/bin/pip" install --quiet -e "$ROOT[guest,wake]"
fi

say "Adding the app, its icon and the live overlay"
mkdir -p "$DATA"/{applications,buddy,gnome-shell/extensions} "$DATA/icons/hicolor/"{scalable,symbolic}/apps "$HOME/.local/bin"
printf '#!/bin/sh\nexport BUDDY_LAUNCHER=%q\nexport PYTHONPATH=%q\nexec /usr/bin/python3 -m buddy.ui "$@"\n' "$START" "$ROOT" >"$START"
chmod 755 "$START"
cp "$ROOT/data/icons/hicolor/scalable/apps/$ID.svg" "$DATA/icons/hicolor/scalable/apps/"
cp "$ROOT/data/icons/hicolor/symbolic/apps/$ID-symbolic.svg" "$DATA/icons/hicolor/symbolic/apps/"
refresh_icons
sed "s#^Exec=buddy#Exec=$START#" "$ROOT/data/$ID.desktop" >"$DATA/applications/$ID.desktop"
rm -rf "${DATA:?}/gnome-shell/extensions/$EXT"
cp -r "$ROOT/extension/$EXT" "$DATA/gnome-shell/extensions/"
if [ ! -e "$LINK" ] || [ "$(readlink "$LINK" 2>/dev/null)" = "$START" ]; then
  ln -sfn "$START" "$LINK"
else
  say "$LINK belongs to something else and stays as it is. Start the app from the app grid."
fi
command -v update-desktop-database >/dev/null && update-desktop-database -q "$DATA/applications" || true
[ -n "$(command -v google-chrome-stable google-chrome)" ] || say "Google Chrome is missing. Get it from https://www.google.com/chrome/"
say "Done. Open “Buddy”. The overlay appears after the next login."
