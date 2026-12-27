"""The running session as the window and the overlay see it."""

import json
import math
import os
import re
import time
from collections import deque
from pathlib import Path

from gi.repository import Gio, GLib, GObject

from ..service import rate
from . import history, secrets
from .i18n import _
from .settings import ROOT, browser, codex, engine_python

# Seconds before the end from which on the windows offer more time, and how much.
WARNING = 180
MORE = (1800, 3600)

STAGES = {
    "microphone": _("Checking your microphone. Say something."),
    "screens": _("Connecting your screens"),
    "connect": _("Almost there"),
}
VERBS = {
    "click": ("input-mouse-symbolic", _("Click")),
    "double": ("input-mouse-symbolic", _("Double click")),
    "rightclick": ("input-mouse-symbolic", _("Right click")),
    "drag": ("input-mouse-symbolic", _("Drag")),
    "scroll": ("input-mouse-symbolic", _("Scroll")),
    "type": ("input-keyboard-symbolic", _("Type")),
    "erase": ("edit-clear-symbolic", _("Erase")),
    "key": ("input-keyboard-symbolic", _("Press")),
}


SCREENS = {
    "left": _("left screen"),
    "middle": _("middle screen"),
    "right": _("right screen"),
    "top": _("top screen"),
    "bottom": _("bottom screen"),
    "top-left": _("top left screen"),
    "top-right": _("top right screen"),
    "bottom-left": _("bottom left screen"),
    "bottom-right": _("bottom right screen"),
}


def unseen(missing):
    """Which screens Buddy can not see, in words."""
    if not missing:
        return ""
    names = [SCREENS.get(s["where"]) or _("screen {number}").format(number=s["number"]) for s in missing]
    return _(
        "No picture yet: {screens}. Buddy sees nothing there and does nothing there. "
        "It joins by itself as soon as a picture arrives."
    ).format(screens=", ".join(names))


def longer(seconds):
    """The button that moves the end of the session."""
    if seconds % 3600:
        return _("{n} minutes more").format(n=seconds // 60)
    return _("1 hour more") if seconds == 3600 else _("{n} hours more").format(n=seconds // 3600)


def describe(steps):
    """One line for a batch of input."""
    parts = []
    for step in steps:
        verb = VERBS.get(step["kind"], ("", step["kind"]))[1]
        if step["kind"] == "type":
            parts.append(f"{verb} “{step['text'].strip()}”")
        elif step["kind"] == "key":
            keys = "+".join(k.capitalize() for k in step["text"].split("+"))
            parts.append(f"{verb} {keys}")
        else:
            parts.append(verb)
    return " · ".join(parts)


def icon(steps):
    for wanted in ("type", "click", "double", "rightclick", "drag", "erase", "scroll", "key"):
        if any(s["kind"] == wanted for s in steps):
            return VERBS[wanted][0]
    return "input-mouse-symbolic"


class Buddy(GObject.Object):
    """States: idle, starting, live, ending. While live, mood says what is going on."""

    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "level": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
        "item": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "click": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "look": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "plan": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "refused": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "ended": (GObject.SignalFlags.RUN_FIRST, None, (str, str)),
    }

    def __init__(self, settings, demo=False):
        super().__init__()
        self.settings, self.demo = settings, demo
        self.process = self.input = None
        # The floating window of the Shell extension: whether it is there and the area it covers.
        self.overlay = self.cover = None
        self.reset()

    def reset(self):
        self.state, self.mood, self.stage = "idle", "listening", ""
        self.items, self.caption = [], ""
        self.question = None
        self.muted = self.silent = False
        # The sound is kept already, although the session is still starting.
        self.early = False
        self.missing = []
        self.began = self.live_at = None
        self.limit = None
        # The newest answers of the planner and faults, for the details window.
        self.plans = deque(maxlen=200)
        self.record = self.quota = None
        self.loud = self.spoke = self.acted = 0.0
        self.volume = 0.0
        self.hands = False
        self.said = -math.inf
        self.note, self.note_until = None, 0.0
        self.origin = "window"
        self.shown = ("", None, False)

    # What is worth reading ----------------------------------------------------
    @property
    def message(self):
        """The newest answer, until it was read or the user goes on."""
        index = next((i for i in reversed(range(len(self.items))) if self.items[i]["kind"] == "buddy"), None)
        if self.question or index is None:
            return ""
        text, newer = self.items[index]["text"], self.items[index + 1:]
        if any(i["kind"] == "user" for i in newer):
            return ""
        reading = 3 + len(text) / 16
        return text if time.monotonic() - self.said < (reading if newer else 10 + 2 * reading) else ""

    @property
    def notice(self):
        """Something that did not fit, such as an input held back or a silent microphone."""
        if self.note and time.monotonic() < self.note_until:
            return self.note
        if self.silent and not self.muted:
            return {"kind": "silent"}
        return {"kind": "missing", "screens": self.missing} if self.missing else None

    def notify(self, kind, seconds, **more):
        number = self.note["id"] + 1 if self.note else 1
        self.note = {"kind": kind, "id": number, **more}
        self.note_until = time.monotonic() + seconds

    @property
    def preparing(self):
        """What to read while the session starts: a title and a line."""
        if self.early and not self.muted:
            return _("You can speak already"), _("Buddy is still getting ready and keeps every word.")
        return _("Getting ready"), STAGES.get(self.stage, "")

    # Commands ---------------------------------------------------------------
    @property
    def busy(self):
        return self.state != "idle"

    def toggle(self):
        self.stop() if self.busy else self.start()

    def start(self, sound=None):
        """``sound`` is a pipe with what the user has said since the wake word."""
        launcher = Gio.SubprocessLauncher.new(
            Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE
        )
        if sound is not None:
            launcher.take_fd(sound, 3)
        try:
            if not self.busy:
                self.launch(launcher, sound is not None)
        finally:
            launcher.close()

    def launch(self, launcher, heard):
        self.reset()
        s = self.settings
        options = {
            name: s[name]
            for name in ("provider", "planner", "models", "efforts", "listener", "picture", "language", "seconds", "pick", "keys", "microphone", "keywords", "history", "debug", "tuning")
        }
        if self.demo:
            options["demo"] = True
        if heard:
            options["sound"] = 3
        if self.cover and s["overlay"]:
            options["overlay"] = self.cover
        # The package brings the browser driver without its own copy of Node.
        vendor = ROOT / "vendor"
        launcher.setenv("PYTHONPATH", f"{ROOT}:{vendor}" if vendor.is_dir() else str(ROOT), True)
        if vendor.is_dir():
            launcher.setenv("PLAYWRIGHT_NODEJS_PATH", "/usr/bin/node", True)
        launcher.unsetenv("GEMINI_API_KEY")
        if not self.demo:
            value, _source = secrets.key()
            if not value:
                return self.emit("ended", "key", "")
            path = browser()
            if not path:
                return self.emit("ended", "browser", "")
            launcher.setenv("OPENAI_API_KEY", value, True)
            launcher.setenv("BUDDY_CHROME", path, True)
            if tool := codex():
                launcher.setenv("PATH", f"{Path(tool).parent}:{os.environ.get('PATH', '')}", True)
        python = "/usr/bin/python3" if self.demo else engine_python()
        try:
            self.process = launcher.spawnv([python, "-m", "buddy.service", json.dumps(options)])
        except GLib.Error as error:
            return self.emit("ended", "unknown", error.message)
        self.input = self.process.get_stdin_pipe()
        self.reader = Gio.DataInputStream.new(self.process.get_stdout_pipe())
        self.began = time.time()
        self.options = options
        self.state, self.stage = "starting", "microphone"
        self.emit("changed")
        self.read()

    def send(self, **command):
        if not self.input:
            return
        try:
            self.input.write_all((json.dumps(command) + "\n").encode(), None)
        except GLib.Error:
            pass

    def stop(self):
        if self.state in ("idle", "ending"):
            return
        self.send(do="stop")
        self.state = "ending"
        self.emit("changed")
        process = self.process
        # A hanging engine must not keep control of the desktop.
        GLib.timeout_add_seconds(12, lambda: process is self.process and process.force_exit() and False)

    def mute(self, on):
        self.muted = on
        self.send(do="mute", on=on)
        self.emit("changed")

    def say(self, text, origin="window"):
        text = text.strip()
        if text and self.state == "live":
            self.origin = origin
            self.send(do="say", text=text)

    def extend(self, seconds):
        """Move the end of the session."""
        self.send(do="extend", seconds=seconds)

    @property
    def left(self):
        """Seconds until the session ends, or None when only the user ends it."""
        return max(0, self.limit - self.elapsed) if self.limit and self.live_at else None

    @property
    def soon(self):
        """Whether it is time to ask if the session shall go on."""
        return self.state == "live" and self.left is not None and self.left <= WARNING

    def covering(self, box):
        """The model must not see or press the floating window, wherever it is now."""
        self.cover = box
        self.send(do="cover", box=box)

    def pointing(self, at):
        """The pointer of the user came to another monitor."""
        self.send(do="pointer", at=at)

    def typing(self, on):
        """Buddy keeps its hands still while the user types to it."""
        self.send(do="typing", on=on)

    # Events -----------------------------------------------------------------
    def read(self):
        self.reader.read_line_async(GLib.PRIORITY_DEFAULT, None, self.line)

    def line(self, reader, result):
        try:
            data, _length = reader.read_line_finish_utf8(result)
        except GLib.Error:
            data = None
        if data is None:
            return self.finish("unknown" if self.state != "ending" else "", "")
        try:
            event = json.loads(data)
        except ValueError:
            event = {}
        if event.get("e") == "end":
            error = event.get("error") or {}
            reason = error.get("code") or {"timeout": "timeout"}.get(event.get("reason"), "")
            return self.finish(reason, error.get("detail", ""))
        self.take(event)
        self.read()

    def add(self, kind, text, **more):
        at = round(time.time() - (self.live_at or self.began), 1)
        self.items.append({"at": at, "kind": kind, "text": text, **more})
        self.emit("item", len(self.items) - 1)

    def take(self, event):
        kind, now = event.get("e"), time.monotonic()
        if kind == "level":
            self.volume = 0.0 if self.muted else event["v"]
            if self.volume > 0.35:
                self.loud = now
            self.emit("level", self.volume)
            mood = (
                "asking" if self.question
                else "acting" if now - self.acted < 1.4
                else "listening"
            )
            shown = (self.message, self.notice, self.soon)
            if mood != self.mood or shown != self.shown:
                self.mood, self.shown = mood, shown
                self.emit("changed")
            return
        last = self.items[-1] if self.items else None
        if kind == "stage":
            self.stage = event["stage"]
        elif kind == "early":
            self.early = True
        elif kind == "live":
            self.state, self.live_at = "live", time.time()
            self.limit, self.record = event.get("seconds"), event.get("record")
            if self.muted:
                self.send(do="mute", on=True)
        elif kind == "heard":
            self.question = None
            if last and last["kind"] == "user" and now - self.spoke < 4:
                last["text"] += event["text"]
                self.emit("item", len(self.items) - 1)
            elif event["text"].strip():
                self.add("user", event["text"].lstrip())
            # Recognizers put a space on both sides of a pause.
            if self.items and self.items[-1]["kind"] == "user":
                self.items[-1]["text"] = re.sub(r"\s{2,}", " ", self.items[-1]["text"])
            self.spoke = now
            self.caption = self.items[-1]["text"] if self.items else ""
        elif kind == "understood":
            for index in range(len(self.items) - 1, -1, -1):
                if self.items[index]["kind"] == "user":
                    self.items[index]["understood"] = event["text"]
                    self.emit("item", index)
                    break
        elif kind == "act":
            self.acted, self.mood = now, "acting"
            self.question, self.hands = None, True
            what = describe(event["steps"])
            self.add("act", event.get("aim") or what, detail=what, icon=icon(event["steps"]))
        elif kind == "delivered":
            self.hands = False
        elif kind == "result":
            index = next((i for i in reversed(range(len(self.items))) if self.items[i]["kind"] == "act"), None)
            aim = event.get("aim")
            if event.get("why"):
                self.notify("blocked", 6, step=aim or "", why=event["why"])
            # An input that was refused before it started is not the last one that ran.
            if index is not None and (not aim or aim == self.items[index]["text"]):
                self.items[index]["state"] = event["state"]
                self.emit("item", index)
        elif kind == "say":
            if event.get("part") and last and last["kind"] == "buddy" and last.get("part"):
                last["text"] += event["text"]
                self.emit("item", len(self.items) - 1)
            else:
                self.add("buddy", event["text"], part=bool(event.get("part")))
            self.said = -math.inf if event.get("ask") else now
            if event.get("ask"):
                self.question = {"text": event["text"], "lock": event.get("lock")}
        elif kind == "click":
            return self.emit("click")
        elif kind == "look":
            return self.emit("look", event["boxes"])
        elif kind in ("plan", "trouble"):
            self.plans.append({**event, "at": time.time()})
            return self.emit("plan")
        elif kind == "limit":
            self.limit = self.elapsed + event["left"]
        elif kind == "refused":
            if self.origin == "overlay":
                self.notify("refused", 8, back=event["text"])
            self.emit("refused", event["text"])
        elif kind == "warn":
            self.silent = event["code"] == "silent" and not self.muted
        elif kind == "screens":
            self.missing = event["missing"]
        elif kind == "quota":
            self.quota = event
        self.emit("changed")

    @property
    def elapsed(self):
        return max(0, time.time() - self.live_at) if self.live_at else 0

    @property
    def cost(self):
        return 0 if self.demo or not self.live_at else rate(self.options) * self.elapsed / 60

    def finish(self, reason, detail):
        if self.state == "idle":
            return
        if self.input:
            try:
                self.input.close(None)
            except GLib.Error:
                pass
        if self.live_at and self.items and self.settings["history"] and not self.demo:
            history.save(
                {
                    "began": self.began,
                    "seconds": round(self.elapsed),
                    "cost": round(self.cost, 3),
                    "record": self.record,
                    "items": self.items,
                }
            )
        self.process = self.input = None
        self.state, self.question, self.hands = "idle", None, False
        self.volume = 0.0
        self.emit("changed")
        self.emit("ended", reason, detail)
