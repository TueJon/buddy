"""Which pictures let the planner hit small targets on three monitors? Drawn screens, real planner, no input is sent.

python lab.py SCREENS RESULT.jsonl now,three,focus [tasks] [workers] [part/parts]
"""

import base64
import io
import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[2]))
from buddy.codex import Codex  # noqa: E402
from buddy.monitors import arrange, locate  # noqa: E402
from buddy.providers import ALONE, Eager  # noqa: E402

W, H = 1920, 1080
ORDER = ["ersten", "zweiten", "dritten"]
STREAMS = [(i, {"size": (W, H), "position": (i * W, 0)}) for i in range(3)]
TILES = arrange(STREAMS)
HEIGHT = max(t.y + t.h for t in TILES)
SCREEN = "the current screen (1440x{height} pixels)"
LOOK = (
    " If what you need is on another monitor than the sharp picture, or you are not sure which one, return the single step "
    "look N (N is 1, 2 or 3) and nothing else. You then get monitor N sharp at once. Never click on or read out something "
    "that you only see blurred."
)
# Sizes of the pictures per monitor.
SIZES = {"mid": (1280, 720), "m1120": (1120, 630), "small": (960, 540)}
PICTURES = {
    "three": "three pictures, one per monitor from left to right, numbered 1 to 3, each 1920x1080 pixels. Every pointer step "
    "names the monitor first, then the pixels in its own picture: click N X Y, for example click 3 640 200",
    "focus": "two pictures. The first is a small, blurred overview of all three monitors, numbered 1 to 3 from left to right, "
    "in rows of two. The second is monitor {n} alone, sharp, 1920x1080 pixels. X and Y of every step are pixels of this "
    "second picture." + LOOK,
    "only": "one picture: monitor {n} of three monitors, numbered 1 to 3 from left to right, sharp, 1920x1080 pixels. X and Y "
    "are pixels of this picture. You do not see the other two." + LOOK,
    "zoom": "a small, blurred overview of all three monitors, numbered 1 to 3 from left to right, in rows of two, {width}x{height} "
    "pixels. You cannot point at anything in it. Your first answer is always the single step look N (N is 1, 2 or 3) with "
    "the monitor you need, you then get that monitor sharp",
}
for name, (wide, high) in SIZES.items():
    PICTURES[name] = PICTURES["three"].replace("1920x1080", f"{wide}x{high}")
PICTURES["mixed"] = (
    "three pictures, one per monitor from left to right, numbered 1 to 3. Picture {n} is sharp, 1920x1080 pixels, the other two are "
    "1280x720 pixels. Every pointer step names the monitor first, then the pixels in its own picture: click N X Y, for example "
    "click 3 640 200. If the target is on one of the two smaller pictures and you cannot read its label for certain, return the "
    "single step look N, you then get monitor N sharp"
)
CLOSE = (
    "You check a pointer position before a click. The picture is a close-up of the screen, 960x540 pixels, around the planned "
    "position. Return the exact center of the described target in the pixels of this picture. found is false when the target "
    "is not in the picture. Read labels carefully, neighbours look alike."
)
SPOT = {
    "type": "object",
    "properties": {"found": {"type": "boolean"}, "x": {"type": "integer"}, "y": {"type": "integer"}},
    "required": ["found", "x", "y"],
    "additionalProperties": False,
}


def jpeg(image, quality):
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()


def part(data):
    return {"type": "image", "url": "data:image/jpeg;base64," + base64.b64encode(data).decode()}


class Lab:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.codex = Codex()
        self.codex.open()
        self.guard = threading.Lock()
        self.cache = {}

    def screen(self, scene, monitor):
        key = scene, monitor
        with self.guard:
            if key not in self.cache:
                self.cache[key] = Image.open(self.folder / f"s{scene}m{monitor}.png").convert("RGB")
            return self.cache[key]

    def overview(self, scene):
        canvas = Image.new("RGB", (1440, HEIGHT))
        for i, t in enumerate(TILES):
            canvas.paste(self.screen(scene, i).resize((t.w, t.h), Image.Resampling.BILINEAR), (t.x, t.y))
        return canvas

    def role(self, way, n):
        eager = Eager(planner="codex", voice=False)
        eager.configuration(HEIGHT, [t.rect() for t in TILES] if way == "now" else None)
        text = eager.instructions
        if way != "now":
            old = SCREEN.format(height=HEIGHT)
            assert old in text
            text = text.replace(old, PICTURES[way].format(n=n, height=HEIGHT, width=1440))
        schema = eager.request({"story": [], "speaking": False})["text"]["format"]["schema"]
        return (eager.backend, eager.tier, text), schema

    def ask(self, role, schema, content, log):
        # The first turn of a thread is slow. The app warms its threads as well.
        thread = self.codex.thread(role)
        self.codex.turn(thread, [{"type": "text", "text": "Nothing was said yet."}], schema)
        start = time.monotonic()
        text, usage = self.codex.turn(thread, content, schema)
        log["seconds"] += time.monotonic() - start
        log["rounds"] += 1
        log["tokens"] += usage.get("inputTokens", 0)
        log["fresh"] += usage.get("inputTokens", 0) - usage.get("cachedInputTokens", 0)
        return json.loads(text)

    def solve(self, way, task):
        base, *extras = way.split("+")
        scene, log = task["scene"], {"seconds": 0, "rounds": 0, "tokens": 0, "fresh": 0, "bytes": 0}
        # Free knowledge of the host: the monitor under the pointer. In the lab it is the right one or a neighbour.
        mouse = f"\nThe mouse pointer of the user is on monitor {task['guess'] + 1}." if "mouse" in extras else ""
        says = [{"type": "text", "text": ALONE + f"User: {task['say']}\n\nThe user has paused.{mouse}"}]
        n, seen = task["guess"] + 1, []
        for _ in range(3):
            if base == "now":
                images = [jpeg(self.overview(scene), 64)]
            elif base == "three":
                images = [jpeg(self.screen(scene, i), 75) for i in range(3)]
            elif base == "mixed":
                images = [self.screen(scene, i) for i in range(3)]
                images = [
                    jpeg(im if i == n - 1 else im.resize(SIZES["mid"], Image.Resampling.LANCZOS), 75)
                    for i, im in enumerate(images)
                ]
            elif base in SIZES:
                images = [
                    jpeg(self.screen(scene, i).resize(SIZES[base], Image.Resampling.LANCZOS), 75) for i in range(3)
                ]
            elif base == "zoom" and not seen:
                images = [jpeg(self.overview(scene), 64)]
            elif base == "only":
                images = [jpeg(self.screen(scene, n - 1), 75)]
            else:
                images = [jpeg(self.overview(scene), 64), jpeg(self.screen(scene, n - 1), 75)]
            log["bytes"] += sum(map(len, images))
            role, schema = self.role("focus" if base == "zoom" and seen else base, n)
            answer = self.ask(role, schema, says + [part(i) for i in images], log)
            look = next((s.split() for s in answer["steps"] if s.startswith("look ")), None)
            if not look or not look[1].isdigit() or not 1 <= int(look[1]) <= 3:
                break
            n = int(look[1])
            seen.append(n)
        log.update(steps=answer["steps"], said=answer["say"], aim=answer["aim"], looked=seen)
        point = self.point(base, n, answer["steps"])
        if "close" in extras and point:
            point = self.close(scene, point, answer["aim"] + ". Request: " + task["say"], log)
        log["point"] = point
        return log

    def point(self, base, n, steps):
        for step in steps:
            word, *rest = step.split()
            if word in ("click", "double", "rightclick"):
                try:
                    v = [float(x) for x in rest]
                    if base == "now":
                        return list(locate(TILES, *v[:2]))
                    if base == "mixed":
                        scale = 1 if int(v[0]) == n else W / SIZES["mid"][0]
                        return [int(v[0]) - 1, v[1] * scale, v[2] * scale]
                    if base in SIZES:
                        wide, high = SIZES[base]
                        return [int(v[0]) - 1, v[1] * W / wide, v[2] * H / high]
                    return [int(v[0]) - 1, *v[1:3]] if base == "three" else [n - 1, *v[:2]]
                except (ValueError, IndexError):
                    return None
        return None

    def close(self, scene, point, aim, log):
        m, x, y = point
        left, top = min(max(round(x) - 240, 0), W - 480), min(max(round(y) - 135, 0), H - 270)
        crop = self.screen(scene, m).crop((left, top, left + 480, top + 270)).resize((960, 540), Image.Resampling.LANCZOS)
        data = jpeg(crop, 80)
        log["bytes"] += len(data)
        content = [{"type": "text", "text": ALONE + "Target: " + aim}, part(data)]
        eager = Eager(planner="codex", voice=False)
        spot = self.ask((eager.backend, eager.tier, CLOSE), SPOT, content, log)
        log["found"] = spot["found"]
        return [m, left + spot["x"] / 2, top + spot["y"] / 2] if spot["found"] else None


def judge(task, log):
    if task["kind"] == "read":
        said = log["said"].replace(" ", "").lower()
        return task["answer"].replace(" ", "").lower() in said
    if not log["point"] or log["point"][0] != task["monitor"]:
        return False
    _, x, y = log["point"]
    return any(b[0] <= x <= b[0] + b[2] and b[1] <= y <= b[1] + b[3] for b in task["boxes"])


def choose(tasks, count):
    """The same mix every time. Half name the monitor, and half of the others start with a wrong guess."""
    r = random.Random(5)
    chosen = []
    for kind, share in (("text", 0.28), ("icon", 0.28), ("tiny", 0.28), ("read", 0.16)):
        some = [t for t in tasks if t["kind"] == kind]
        r.shuffle(some)
        chosen += some[: round(count * share)]
    here = [t for t in tasks if t["kind"] == "here"]
    r.shuffle(here)
    chosen += here[: count // 4]
    for i, task in enumerate(chosen):
        task["id"] = i
        task["named"] = task["kind"] != "here" and (task["twins"] or i % 2 == 0)
        where = f"Am {ORDER[task['monitor']]} Bildschirm, " if task["named"] else ""
        task["say"] = where + task["text"]
        wrong = task["kind"] != "here" and not task["named"] and i % 4 == 1
        task["guess"] = (task["monitor"] + 1) % 3 if wrong else task["monitor"]
    return chosen


def main():
    folder, result, ways = sys.argv[1], Path(sys.argv[2]), sys.argv[3].split(",")
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 36
    workers = int(sys.argv[5]) if len(sys.argv) > 5 else 4
    tasks = choose(json.loads((Path(folder) / "tasks.json").read_text()), count)
    if len(sys.argv) > 6:
        number, parts = map(int, sys.argv[6].split("/"))
        tasks = tasks[number::parts]
    if only := os.environ.get("KIND"):
        tasks = [t for t in tasks if t["kind"] == only]
    if os.environ.get("WRONG"):
        # The host always focuses the wrong monitor. Does the planner notice?
        tasks = [t | {"guess": (t["monitor"] + 1 + t["id"] % 2) % 3} for t in tasks if t["kind"] != "here"]
    lab = Lab(folder)
    before = lab.codex.used()
    jobs = [(way, task) for task in tasks for way in ways]

    def work(job):
        way, task = job
        for attempt in range(3):
            try:
                log = lab.solve(way, task)
                break
            except (OSError, RuntimeError, TimeoutError, ValueError) as error:
                log = {"error": str(error)}
                time.sleep(2 * attempt + 1)
        log.update(way=way, id=task["id"], kind=task["kind"], named=task["named"], right=task["guess"] == task["monitor"])
        log.update(say=task["say"], monitor=task["monitor"], scene=task["scene"], ok="error" not in log and judge(task, log))
        with lab.guard, result.open("a") as file:
            file.write(json.dumps(log, ensure_ascii=False) + "\n")

    start = time.monotonic()
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(work, jobs))
    print(f"{len(jobs)} runs, {time.monotonic() - start:.0f} s")
    try:
        print(f"plan {before} -> {lab.codex.used()} %")
    except (RuntimeError, TimeoutError) as error:
        print("plan unknown:", error)
    lab.codex.close()


if __name__ == "__main__":
    main()
