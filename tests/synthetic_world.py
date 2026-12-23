"""An artificial desktop behind the real input fence, with an independent observer.

No screen, window system or credential is touched. Targets have analytic
positions, so every press is judged against the scene at that exact moment.
"""

import base64
import json
import os
import queue
import random
import struct
import subprocess
import sys
import threading
import time

import numpy as np

from buddy.intake import operate
from buddy.monitors import arrange

COLORS = {  # Y, U, V
    "target": (107, 202, 222),
    "other": (170, 166, 16),
    "decoy": (165, 44, 180),
    "done": (150, 44, 21),
}
FPS = 30
GAP = 0.45


class World:
    def __init__(self, scenario, seed, speed, monitors, trials, log):
        self.rng = random.Random(seed)
        self.scenario, self.speed, self.trials, self.log = scenario, speed, trials, log
        self.tiles = arrange([(i, {"size": (1920, 1080)}) for i in range(monitors)])
        self.closed = threading.Event()
        self.lock = threading.Lock()
        self.pointer = (0.0, 0.0)
        self.trial = -1
        self.started = time.time() + 1e9
        self.hit = None
        self.encode = []
        self.note("tiles", tiles=[t.rect() for t in self.tiles])

    def note(self, event, **data):
        self.log.write(json.dumps({"at": time.time(), "event": event, **data}) + "\n")
        self.log.flush()

    def begin(self):
        rng = self.rng
        self.trial += 1
        if self.trial >= self.trials:
            self.closed.set()
            return
        # Three separate places keep distractors from overlapping the target.
        places = []
        while len(places) < 4:
            i = rng.randrange(len(self.tiles))
            t = self.tiles[i]
            p = (i, rng.uniform(70, t.w - 70), rng.uniform(50, t.h - 50))
            if all(
                p[0] != q[0] or abs(p[1] - q[1]) > 130 or abs(p[2] - q[2]) > 80
                for q in places
            ):
                places.append(p)
        self.places = places
        self.sign = rng.choice((-1, 1))
        self.swap = rng.uniform(0.25, 1.4)
        self.overview = False
        self.dead = self.scenario == "false" and self.trial % 2 == 0
        self.hit = None
        self.held = None
        self.started = time.time()
        self.note("begin", trial=self.trial, dead=self.dead, swap=self.swap)

    def bounce(self, place, age):
        i, x, y = place
        width = self.tiles[i].w - 140
        phase = (x - 70 + self.sign * self.speed * age) % (2 * width)
        return i, 70 + (phase if phase <= width else 2 * width - phase), y

    def objects(self, at):
        if self.trial < 0 or at < self.started:
            return []
        age = at - self.started
        p = self.places
        if self.hit:
            return [("done", *self.hit[1:])] if at - self.hit[0] < GAP - 0.1 else []
        if self.scenario == "hidden":
            if not self.overview:
                return [("decoy", *p[1])]
            return [("decoy", *p[2]), ("target", *p[3])]
        if self.scenario == "swap":
            if age > self.swap:
                return [("decoy", *p[0]), ("target", *p[1]), ("decoy", *p[2])]
            return [("target", *p[0]), ("decoy", *p[1]), ("decoy", *p[2])]
        found = [
            ("decoy", *p[1]),
            ("decoy", *p[2]),
            ("target", *self.bounce(p[0], age)),
        ]
        if self.scenario in ("interrupt", "stop"):
            found.append(("other", *p[3]))
        return found

    def at(self, x, y, at):
        for name, i, cx, cy in reversed(self.objects(at)):
            t = self.tiles[i]
            if abs(x - t.x - cx) <= 32 and abs(y - t.y - cy) <= 18:
                return name, i, cx, cy
        return "miss", 0, 0, 0

    def send(self, method, pattern, args, interrupted=None):
        now = time.time()
        with self.lock:
            if method == "NotifyPointerMotionAbsolute":
                self.pointer = args
                self.note("move", x=args[0], y=args[1])
            elif method == "NotifyPointerButton":
                name, *place = self.at(*self.pointer, now)
                goal = "other" if self.scenario == "interrupt" else "target"
                off = [
                    round(self.pointer[k] - self.tiles[i].rect()[k] - c)
                    for n, i, *p in self.objects(now)
                    if n == goal
                    for k, c in enumerate(p)
                ]
                self.note(
                    "press" if args[-1] else "release",
                    on=name,
                    trial=self.trial,
                    off=off,
                )
                if not args[-1]:
                    return
                if name == goal and not self.dead and self.scenario != "stop":
                    self.hit = (now, *place)
                    self.note(
                        "success", trial=self.trial, ms=1000 * (now - self.started)
                    )
            elif method == "NotifyKeyboardKeycode":
                self.note("key", code=args[0], down=args[1], trial=self.trial)
                if args == (125, True):
                    self.overview = not self.overview
                if args == (115, True) and self.scenario == "system" and not self.hit:
                    self.hit = (now, *self.places[0])
                    self.note(
                        "success", trial=self.trial, ms=1000 * (now - self.started)
                    )

    def tick(self, limit):
        now = time.time()
        with self.lock:
            if self.hit and now - self.hit[0] > GAP:
                self.begin()
            elif not self.hit and now - self.started > limit:
                self.note("timeout", trial=self.trial)
                self.begin()


def background(t, seed):
    rng = np.random.default_rng(seed)
    y = np.full((t.h, t.w), 40, np.uint8)
    for _ in range(26):
        a, b = rng.integers(0, t.h - 40), rng.integers(0, t.w - 90)
        y[a : a + rng.integers(30, 220), b : b + rng.integers(80, 420)] = rng.integers(
            30, 215
        )
    for _ in range(420):  # text-like strokes
        a, b = rng.integers(0, t.h - 3), rng.integers(0, t.w - 30)
        y[a : a + 2, b : b + rng.integers(4, 30)] = rng.integers(20, 235)
    return y, *(np.full((t.h // 2, t.w // 2), 128, np.uint8) for _ in range(2))


def paint(world, i, t, base, at):
    y, u, v = (p.copy() for p in base)
    for name, tile, cx, cy in world.objects(at):
        if tile != i:
            continue
        a, b = max(0, round(cy) - 18), max(0, round(cx) - 32)
        for plane, value, k in zip((y, u, v), COLORS[name], (1, 2, 2), strict=True):
            plane[a // k : (a + 36) // k, b // k : (b + 64) // k] = value
        y[a + 12 : a + 24, b + 10 : b + 14] = 235  # label strokes
        y[a + 12 : a + 15, b + 20 : b + 52] = 235
        y[a + 20 : a + 23, b + 20 : b + 44] = 235
        if world.scenario == "busy" and name == "target":  # like a playing video
            for k in range(6):
                y[a + 6 * k : a + 6 * k + 6, b : b + 64] = 90 + (at * 977 + 61 * k) % 90
    if i == 0:  # The picture carries its own capture time, 20 bits of 10 ms.
        code = int(at * 100)
        for bit in range(20):
            y[:16, 16 * bit : 16 * bit + 16] = 235 if code >> bit & 1 else 16
    return y.tobytes() + u.tobytes() + v.tobytes()


def stream(world, i, t, out, lock):
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-probesize", "32", "-f", "rawvideo", "-pix_fmt", "yuv420p",
         "-s", f"{t.w}x{t.h}", "-r", str(FPS), "-i", "-", "-c:v", "libvpx", "-deadline", "realtime",
         "-cpu-used", "8", "-threads", "2", "-lag-in-frames", "0", "-g", "60", "-b:v", "6M",
         "-flush_packets", "1", "-f", "ivf", "-"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )  # fmt: skip

    taken = queue.SimpleQueue()

    def feed():
        base, due = background(t, i), time.monotonic()
        while not world.closed.is_set():
            taken.put(at := time.time())
            proc.stdin.write(paint(world, i, t, base, at))
            proc.stdin.flush()
            due = max(due + 1 / FPS, time.monotonic() - 0.1)
            time.sleep(max(0, due - time.monotonic()))
        proc.kill()

    threading.Thread(target=feed, daemon=True).start()
    proc.stdout.read(32)
    n = 0
    while len(head := proc.stdout.read(12)) == 12:
        data = proc.stdout.read(struct.unpack("<I", head[:4])[0])
        line = {
            "index": i,
            "v": base64.b64encode(data).decode(),
            "key": not data[0] & 1,
            "ts": n * 33333,
        }
        world.encode.append(time.time() - taken.get())
        n += 1
        with lock:
            out.write(json.dumps(line) + "\n")
            out.flush()


def main(path, scenario, seed, speed, monitors, trials, limit):
    log = open(path, "w")  # noqa: SIM115
    world = World(scenario, int(seed), float(speed), int(monitors), int(trials), log)
    lock = threading.Lock()

    def emit(**reply):
        world.note("reply", **reply)
        with lock:
            print(json.dumps(reply), flush=True)

    height = max(t.y + t.h for t in world.tiles)
    with lock:
        print(
            json.dumps(
                {
                    "ready": True,
                    "tiles": [t.rect() for t in world.tiles],
                    "height": height,
                }
            ),
            flush=True,
        )
    for i, t in enumerate(world.tiles):
        threading.Thread(
            target=stream, args=(world, i, t, sys.stdout, lock), daemon=True
        ).start()
    threading.Thread(target=operate, args=(world, None, 0), daemon=True,
                     kwargs={"stream": sys.stdin.buffer.raw, "emit": emit}).start()  # fmt: skip
    time.sleep(2.2)
    world.begin()
    while not world.closed.wait(0.01):
        world.tick(float(limit))
    late = sorted(world.encode)
    world.note(
        "end",
        frames=len(late),
        encode_ms=[round(1000 * late[int(q * (len(late) - 1))]) for q in (0.5, 0.95)],
    )
    log.close()
    os._exit(0)


if __name__ == "__main__":
    main(*sys.argv[1:])
