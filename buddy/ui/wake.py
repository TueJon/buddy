"""Keeps the wake word process running while no session does, and at login."""

import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

from gi.repository import Gio, GLib, GObject

from .settings import ROOT, engine_python

AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart/at.jonastuechler.Buddy.desktop"
# On 14 hours of read German without a pause they started by mistake 0.2, 0.5 and 2 times an hour.
THRESHOLDS = {"careful": 0.5, "normal": 0.3, "eager": 0.2}
# Bytes the pipe to the session can hold, half a minute of sound.
ROOM = 1 << 20
LOCK = "org.gnome.ScreenSaver"


def ready():
    """Whether the parts for the wake word are installed."""
    try:
        done = subprocess.run(
            [engine_python(), "-c", "import sys; from buddy.wake import available; sys.exit(not available())"],
            env={**os.environ, "PYTHONPATH": str(ROOT)}, capture_output=True, timeout=20, check=False,
        )
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def autostart(on, launcher):
    """Wait for the wake word from the login on."""
    if not on:
        AUTOSTART.unlink(missing_ok=True)
        return
    AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
    AUTOSTART.write_text(
        "[Desktop Entry]\nType=Application\nName=Buddy\nIcon=at.jonastuechler.Buddy\n"
        f"Exec={launcher} --background\nX-GNOME-Autostart-enabled=true\nNoDisplay=true\n"
    )


class Wake(GObject.Object):
    """Listens while it is wanted, no session runs and the screen is not locked."""

    __gsignals__ = {
        "woken": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, settings, command=None):
        super().__init__()
        self.settings, self.command = settings, command
        self.wanted = self.busy = self.locked = False
        self.process, self.problem, self.asked = None, "", None
        self.tries, self.began, self.again = 0, 0.0, 0
        # The end of a pipe from which the sound after the name comes.
        self.sound = None

    def watch_lock(self, bus):
        bus.signal_subscribe(
            LOCK, LOCK, "ActiveChanged", None, None, Gio.DBusSignalFlags.NONE,
            lambda *a: self.update(locked=a[5].unpack()[0]),
        )

        def answered(source, result):
            try:
                self.update(locked=source.call_finish(result).unpack()[0])
            except GLib.Error:
                pass

        bus.call(LOCK, "/org/gnome/ScreenSaver", LOCK, "GetActive", None, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None, answered)

    @property
    def listening(self):
        return self.process is not None

    def update(self, **now):
        """Something changed: wanted, busy, locked, or the settings."""
        for name, value in now.items():
            setattr(self, name, value)
        options = {
            "microphone": self.settings["microphone"],
            "threshold": THRESHOLDS.get(self.settings["wake_level"], THRESHOLDS["normal"]),
        }
        wish = options if self.wanted and not self.busy and not self.locked else None
        if wish == self.asked:
            return
        self.end()
        self.asked, self.tries, self.problem = wish, 0, ""
        if wish:
            self.begin()
        self.emit("changed")

    def begin(self):
        self.again = 0
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        launcher.setenv("PYTHONPATH", str(ROOT), True)
        command = self.command or [engine_python(), "-m", "buddy.wake"]
        self.began = time.monotonic()
        self.hush()
        self.sound, there = os.pipe()
        try:
            fcntl.fcntl(there, fcntl.F_SETPIPE_SZ, ROOM)
        except OSError:
            pass  # Then it holds two seconds.
        launcher.take_fd(there, 3)
        try:
            self.process = launcher.spawnv([*command, json.dumps({**self.asked, "sound": 3})])
        except GLib.Error:
            return self.failed("missing")
        finally:
            launcher.close()
        reader = Gio.DataInputStream.new(self.process.get_stdout_pipe())
        reader.read_line_async(GLib.PRIORITY_DEFAULT, None, self.line, self.process)
        return False

    def take(self):
        """The sound after the name, for the session. The listener ends when it is closed."""
        sound, self.sound = self.sound, None
        return sound

    def hush(self):
        if self.sound is not None:
            os.close(self.take())

    def end(self):
        self.hush()
        if self.again:
            GLib.source_remove(self.again)
            self.again = 0
        if self.process:
            self.process.send_signal(15)
            self.process = None

    def line(self, reader, result, process):
        try:
            data, _length = reader.read_line_finish_utf8(result)
        except GLib.Error:
            data = None
        if process is not self.process:
            return
        try:
            event = json.loads(data) if data else {"e": "error", "code": "ended"}
        except ValueError:
            event = {}
        if event.get("e") == "woken":
            self.process = self.asked = None
            self.emit("woken")
            self.hush()
            # The session did not start: listen on.
            return self.update()
        if event.get("e") == "error":
            return self.failed(event.get("code", "ended"))
        if event.get("e") == "listening":
            self.problem = ""
            self.emit("changed")
        reader.read_line_async(GLib.PRIORITY_DEFAULT, None, self.line, process)

    def failed(self, code):
        """A microphone can come back, a missing package does not."""
        self.process = None
        self.hush()
        self.problem = code
        if code != "missing":
            self.tries = 0 if time.monotonic() - self.began > 60 else self.tries + 1
            self.again = GLib.timeout_add_seconds(min(60, 2 ** self.tries), self.begin)
        self.emit("changed")
        return False
