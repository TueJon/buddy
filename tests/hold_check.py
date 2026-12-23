"""Play a small full-screen game in the private Shell: held keys, turning the view, letting go.

tests/shell_rig.sh python3 tests/hold_check.py [share]

With share the worker asks through the desktop portal, as for a chosen screen, and its dialog
is answered with clicks. Without it the worker takes every screen.
The game takes the pointer through SDL, like Moonlight does. The input comes from the real
worker process, so this also shows what a killed worker leaves behind.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GAME = r"""
import ctypes, json, struct, time
sdl = ctypes.CDLL("libSDL2-2.0.so.0")
sdl.SDL_CreateWindow.restype = sdl.SDL_GetWindowSurface.restype = ctypes.c_void_p
sdl.SDL_Init(0x20)
window = ctypes.c_void_p(sdl.SDL_CreateWindow(b"Game", 0, 0, 640, 480, 0x1001))
sdl.SDL_SetRelativeMouseMode(1)
event, color, drawn = ctypes.create_string_buffer(128), 0, 0
while True:
    while sdl.SDL_PollEvent(event):
        kind, = struct.unpack_from("I", event)
        now = time.monotonic()
        if kind in (0x300, 0x301) and not event.raw[13]:
            print(json.dumps(["key", now, struct.unpack_from("i", event, 16)[0], kind == 0x300]), flush=True)
        elif kind == 0x400:
            print(json.dumps(["move", now, *struct.unpack_from("ii", event, 28)]), flush=True)
        elif kind in (0x401, 0x402):
            print(json.dumps(["button", now, event.raw[16], kind == 0x401]), flush=True)
    if time.monotonic() - drawn > 0.033:
        drawn, color = time.monotonic(), (color + 5) % 256
        surface = ctypes.c_void_p(sdl.SDL_GetWindowSurface(window))
        sdl.SDL_FillRect(surface, None, 0xFF000000 | color * 0x10101)
        sdl.SDL_UpdateWindowSurface(window)
    time.sleep(0.002)
"""
W, SHIFT, SPACE = 26, 225, 44
SHARE = "share" in sys.argv
failed = False
seen = []


def check(name, good, detail=""):
    global failed
    failed |= not good
    print("ok  " if good else "FAIL", name, detail, flush=True)


def follow(stream):
    for line in stream:
        seen.append(json.loads(line))


class Worker:
    def __init__(self):
        self.frames, self.replies, self.ready = 0, [], threading.Event()
        self.process = subprocess.Popen(
            ["/usr/bin/python3", "-m", "buddy.portal", "--share" if SHARE else "--all", "0"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT,
        )
        threading.Thread(target=self.read, daemon=True).start()
        if SHARE:
            time.sleep(3)
            for x, y in ((1050, 371), (1087, 289)):  # Allow interaction, then Share.
                tap = ["-d", "at.buddy.Rig", "-o", "/at/buddy/Rig", "-m", "at.buddy.Rig.Tap", str(x), str(y)]
                subprocess.run(["gdbus", "call", "--session", *tap], check=True, stdout=subprocess.DEVNULL)
                time.sleep(0.5)
        if not self.ready.wait(20):
            raise SystemExit("FAIL the worker did not start")
        self.game = subprocess.Popen(["/usr/bin/python3", "-c", GAME], stdout=subprocess.PIPE, env={**os.environ, "SDL_VIDEODRIVER": "wayland"})
        threading.Thread(target=follow, args=(self.game.stdout,), daemon=True).start()
        time.sleep(2)

    def read(self):
        for line in self.process.stdout:
            data = json.loads(line)
            if "v" in data:
                self.frames += 1
            elif "state" in data:
                self.replies.append(data)
            elif data.get("ready"):
                self.ready.set()

    def tell(self, value):
        self.process.stdin.write(json.dumps(value).encode() + b"\n")
        self.process.stdin.flush()

    def play(self, *steps):
        """Send steps in the words of the planner and wait for the answer."""
        count = len(self.replies)
        self.send(*steps)
        end = time.monotonic() + 9
        while len(self.replies) == count and time.monotonic() < end:
            time.sleep(0.01)
        time.sleep(0.2)
        return self.replies[-1]

    def send(self, *steps):
        self.tell(expand({"steps": list(steps)}, native=True))

    def end(self):
        with suppress(BrokenPipeError):
            self.process.stdin.close()
        self.process.wait(5)
        self.game.kill()
        self.game.wait()


def keys(since=0):
    return [e[2:] for e in seen[since:] if e[0] == "key" and e[2] != SHIFT]


def lasted(code, since):
    down, up = ([e[1] for e in seen[since:] if e[0] == "key" and e[2] == code and e[3] is on] for on in (True, False))
    return round(up[-1] - down[0], 2) if down and up else None


def way(since):
    return [sum(e[i] for e in seen[since:] if e[0] == "move") for i in (2, 3)]


sys.path.insert(0, str(ROOT))
from buddy.compact import expand

subprocess.run(["gsettings", "set", "org.gnome.desktop.input-sources", "sources", "[('xkb', 'us')]"], check=True)
sound = [subprocess.Popen([name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for name in ("pipewire", "wireplumber")]
time.sleep(1.5)
try:
    worker = Worker()
    worker.play("hold w 2")
    check("the very first hold lasts as long as asked", abs((lasted(W, 0) or 0) - 2) < 0.15, lasted(W, 0))
    mark = len(seen)
    worker.play("hold shift+w+space 1")
    times = [lasted(code, mark) for code in (SHIFT, W, SPACE)]
    check("three keys are down together", all(t and abs(t - 1) < 0.15 for t in times), times)
    mark = len(seen)
    worker.play("key w")
    check("a single letter is pressed once", keys(mark) == [[W, True], [W, False]], keys(mark))
    mark = len(seen)
    worker.play("drag 300 300 500 300")
    check("a drag does not turn the view", way(mark) == [0, 0] and any(e[0] == "button" for e in seen[mark:]), way(mark))
    mark = len(seen)
    worker.play("move 330 -125")
    parts = sum(e[0] == "move" for e in seen[mark:])
    check("a move arrives as relative motion", way(mark) == [330, -125] and not any(e[0] == "button" for e in seen[mark:]), f"{way(mark)} in {parts} parts")
    before, start = worker.frames, time.monotonic()
    time.sleep(4)
    print("     pictures per second of the full-screen window", round((worker.frames - before) / (time.monotonic() - start), 1))

    def let_go(name, action, limit=0.5):
        """Hold for the longest time and see how soon the game notices the end."""
        mark = len(seen)
        worker.send("hold shift+w 5")
        time.sleep(1)
        asked = time.monotonic()
        action()
        time.sleep(1.5)
        up = {e[2]: e[1] for e in seen[mark:] if e[0] == "key" and not e[3] and e[1] >= asked}
        down = any(e[0] == "key" and e[2] == W and e[3] for e in seen[mark:])
        took = max(up.get(W, 99), up.get(SHIFT, 99)) - asked
        check(name, down and took < limit, f"{1000 * took:.0f} ms" if took < 9 else "still down")

    let_go("a correction lets go", lambda: worker.tell({"interrupt": 1}))
    worker.end()
    for name, action in (
        ("a stop lets go", lambda: worker.tell("stop")),
        ("a vanished host lets go", lambda: worker.process.stdin.close()),
        ("a terminated worker lets go", lambda: worker.process.send_signal(signal.SIGTERM)),
        ("a killed worker lets go", lambda: worker.process.kill()),
    ):
        worker = Worker()
        let_go(name, action)
        worker.end()
    mark = len(seen)
    worker = Worker()
    worker.play("move 100 0")
    check("the first move of a new session is complete", way(mark) == [100, 0], way(mark))
    worker.end()
finally:
    for process in sound:
        process.terminate()
sys.exit(failed)
