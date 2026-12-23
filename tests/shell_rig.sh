#!/bin/bash
# Runs a command inside a private headless GNOME Shell with its own home, bus and runtime
# folder. Nothing in it can reach the real desktop, its keyring, sound or settings.
# It sees no graphics card either: even with software rendering a headless Shell opens the
# NVIDIA driver, whose lock can then stall every program on the real desktop for seconds.
# Its system bus is empty, otherwise it offers itself to the real NetworkManager and shows
# that one's messages, which take clicks and keys at the place of the floating window.
#   tests/shell_rig.sh COMMAND [ARGS...]
# RIG_SIZE ("1600x1000 1280x800" for two monitors), RIG_SCALE, RIG_LANG, RIG_LANGUAGE,
# RIG_SCHEME and RIG_BACKGROUND change what it looks like.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RIG="$(mktemp -d "${TMPDIR:-/tmp}/buddy-rig-XXXXXX")"
trap 'fusermount3 -qu "$RIG/run/doc" 2>/dev/null || true; rm -rf --one-file-system "$RIG" || true' EXIT
mkdir -p "$RIG"/{home,run,config,data/gnome-shell/extensions,data/applications,state,cache}
printf '#!/bin/sh\nPYTHONPATH="%s" exec /usr/bin/python3 -m buddy.ui --demo "$@"\n' "$ROOT" >"$RIG/home/start"
chmod 755 "$RIG/home/start"
sed "s#^Exec=buddy#Exec=$RIG/home/start#" "$ROOT/data/at.jonastuechler.Buddy.desktop" >"$RIG/data/applications/at.jonastuechler.Buddy.desktop"
chmod 700 "$RIG/run"
ln -s "$ROOT/extension/buddy@jonastuechler.at" "$RIG/data/gnome-shell/extensions/"
ln -s "$ROOT/tests/rig@buddy" "$RIG/data/gnome-shell/extensions/"
env -i PATH="$PATH" LANG="${RIG_LANG:-en_US.UTF-8}" LANGUAGE="${RIG_LANGUAGE:-en}" HOME="$RIG/home" \
  XDG_RUNTIME_DIR="$RIG/run" XDG_CONFIG_HOME="$RIG/config" XDG_DATA_HOME="$RIG/data" XDG_STATE_HOME="$RIG/state" \
  XDG_CACHE_HOME="$RIG/cache" XDG_CURRENT_DESKTOP=ubuntu:GNOME XDG_SESSION_TYPE=wayland GSETTINGS_BACKEND=keyfile \
  LIBGL_ALWAYS_SOFTWARE=1 GTK_A11Y=none NO_AT_BRIDGE=1 PULSE_SERVER=none ROOT="$ROOT" RIG_SIZE="${RIG_SIZE:-1600x1000}" RIG_SCALE="${RIG_SCALE:-}" RIG_SCHEME="${RIG_SCHEME:-prefer-dark}" RIG_BACKGROUND="${RIG_BACKGROUND:-#3d4654}" OUT="${OUT:-$PWD}" \
  bwrap --dev-bind / / --dev /dev --unshare-pid --proc /proc --die-with-parent dbus-run-session -- bash -c '
    exec 3>&2 2>/dev/null
    export DBUS_SYSTEM_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS"
    gsettings set org.gnome.shell enabled-extensions "[\"buddy@jonastuechler.at\", \"rig@buddy\"]"
    gsettings set org.gnome.shell welcome-dialog-last-shown-version 99
    gsettings set org.gnome.desktop.interface color-scheme "$RIG_SCHEME"
    gsettings set org.gnome.desktop.background picture-options none
    gsettings set org.gnome.desktop.background primary-color "$RIG_BACKGROUND"
    gnome-shell --headless --no-x11 --wayland-display=buddy-rig --virtual-monitor ${RIG_SIZE// / --virtual-monitor } >"$XDG_STATE_HOME/shell.log" 2>&1 &
    shell=$!
    for _ in $(seq 80); do gdbus call --session -d at.buddy.Rig -o /at/buddy/Rig -m at.buddy.Rig.Ready >/dev/null 2>&1 && break; sleep 0.2; done
    export WAYLAND_DISPLAY=buddy-rig GDK_BACKEND=wayland
    "$@" 2>&3; code=$?
    grep -iE "buddy|JS ERROR|rig@" "$XDG_STATE_HOME/shell.log" | head -20 >&3
    kill $shell; wait $shell 2>/dev/null
    exit $code' rig "$@"
