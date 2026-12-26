"""What the user chose, and what this computer offers."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from .i18n import language

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "buddy"
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "buddy"
ROOT = Path(__file__).resolve().parents[2]


def layouts():
    """The keyboard layouts of the desktop as (type, name), empty without GNOME."""
    try:
        from gi.repository import Gio

        source = Gio.SettingsSchemaSource.get_default()
        if source and source.lookup("org.gnome.desktop.input-sources", True):
            return Gio.Settings.new("org.gnome.desktop.input-sources").get_value("sources").unpack()
    except ImportError:
        pass
    return []


def spoken():
    """Many people use an English system and speak German. Their keyboard tells."""
    german = any(name.split("+")[0] in ("de", "at") for _kind, name in layouts())
    return "de" if german or language() == "de" else "en"


DEFAULTS = {
    "welcomed": False,
    "language": spoken(),
    "provider": "silent",
    "planner": "codex",
    "models": {},
    "efforts": {},
    "listener": "check",
    "picture": "overview",
    "seconds": 1800,
    "pick": False,
    "keys": True,
    "microphone": "",
    "keywords": [],
    "debug": False,
    "history": True,
    "step_aside": True,
    "overlay": True,
    "messages": True,
    "places": {},
    "glow": True,
    "tuning": {},
    "wake": False,
    "wake_level": "normal",
    "shortcut": "<Super><Alt>space",
}


class Settings(dict):
    def __init__(self, path=None):
        super().__init__(DEFAULTS)
        self.path = path or CONFIG / "app.json"
        try:
            stored = json.loads(self.path.read_text())
        except (OSError, ValueError):
            stored = {}
        for name, default in DEFAULTS.items():
            if isinstance(stored, dict) and type(stored.get(name)) is type(default):
                self[name] = stored[name]

    def put(self, name, value):
        if name not in DEFAULTS:
            raise KeyError(name)
        if self[name] == value:
            return
        self[name] = value
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fresh = self.path.with_suffix(".new")
        fresh.write_text(json.dumps(self, indent=2, ensure_ascii=False) + "\n")
        fresh.replace(self.path)


def browser():
    """A Chromium based browser that Ubuntu allows to use its own sandbox."""
    names = (
        os.environ.get("BUDDY_CHROME"),
        "google-chrome-stable",
        "google-chrome",
        "chromium",
        "chromium-browser",
        "brave-browser",
        "microsoft-edge-stable",
    )
    for name in filter(None, names):
        path = shutil.which(name)
        # The snap package cannot be driven from outside.
        if path and "/snap/" not in os.path.realpath(path) and not path.startswith("/snap/"):
            return path
    return None


def codex():
    """The Codex command, also when a version manager keeps it out of the session's PATH."""
    if path := shutil.which("codex"):
        return path
    home = Path.home()
    places = [home / ".local/bin/codex", home / ".npm-global/bin/codex", Path("/usr/local/bin/codex")]
    places += sorted((home / ".nvm/versions/node").glob("*/bin/codex"), reverse=True)
    return next((str(p) for p in places if os.access(p, os.X_OK)), None)


def codex_ready():
    path = codex()
    if not path:
        return False
    try:
        env = {**os.environ, "PATH": f"{Path(path).parent}:{os.environ.get('PATH', '')}"}
        done = subprocess.run([path, "login", "status"], capture_output=True, timeout=8, env=env, check=False)
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def engine_python():
    """A checkout brings its own environment, the package uses the system one."""
    for path in (os.environ.get("BUDDY_PYTHON"), ROOT / ".venv/bin/python"):
        if path and os.access(path, os.X_OK):
            return str(path)
    return "/usr/bin/python3"


def microphones():
    try:
        done = subprocess.run(
            ["pactl", "-f", "json", "list", "sources"], capture_output=True, timeout=4, check=True
        )
        return [
            (s["name"], s["description"])
            for s in json.loads(done.stdout)
            if not s["name"].endswith(".monitor")
        ]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return []


def problems():
    """What keeps a session from starting here, as codes the window explains."""
    found = []
    if not browser():
        found.append("browser")
    if "GNOME" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        found.append("desktop")
    sources = layouts()
    if sources and (len(sources) != 1 or sources[0][0] != "xkb"):
        found.append("keyboard")
    return found
