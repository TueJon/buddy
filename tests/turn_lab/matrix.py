"""Time to the first token and to the full answer for one variant. matrix.py SCREENS VARIANT [turns]"""

import json
import os
import statistics as st
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parents[1] / "picture_lab"), str(Path(__file__).parents[2])]
import buddy.codex as module  # noqa: E402
from lab import ALONE, SIZES, Image, Lab, choose, jpeg, judge, part  # noqa: E402

VARIANTS = {
    # name: (pictures, model, tier, effort)
    "text only": ("none", None, None, "low"),
    "today": ("now", None, None, "low"),
    "mid": ("mid", None, None, "low"),
    "mixed": ("mixed", None, None, "low"),
    "full": ("three", None, None, "low"),
    "mid, picture kept": ("kept", None, None, "low"),
    "mid, one screen new": ("one", None, None, "low"),
    "terra normal tier": ("mid", None, "default", "low"),
    "sol ultrafast": ("mid", "gpt-6.2-sol", "ultrafast", "low"),
    "sol priority": ("mid", "gpt-6.2-sol", "priority", "low"),
    "luna priority": ("mid", "gpt-6-luna", "priority", "low"),
    "old luna priority": ("mid", "gpt-5.6-luna", "priority", "low"),
}
first = {}
real = json.loads


class Tap:
    def __getattr__(self, name):
        return getattr(json, name)

    @staticmethod
    def loads(text):
        m = real(text)
        if isinstance(m, dict) and m.get("method") == "item/agentMessage/delta":
            first.setdefault("t", time.monotonic())
        return m


module.json = Tap()
folder, name = sys.argv[1], sys.argv[2]
turns = int(sys.argv[3]) if len(sys.argv) > 3 else 9
pictures, model, tier, effort = VARIANTS[name]
lab = Lab(folder)
tasks = choose(real(Path(folder, "tasks.json").read_text()), 36)[::2]
way = {"none": "mid", "kept": "mid", "one": "mid"}.get(pictures, pictures)


def shots(task, kind):
    s, n = task["scene"], task["guess"]
    full = [lab.screen(s, i) for i in range(3)]
    small = [im.resize(SIZES["mid"], Image.Resampling.LANCZOS) for im in full]
    if kind == "now":
        return [jpeg(lab.overview(s), 64)]
    chosen = {"three": full, "mid": small, "mixed": [full[i] if i == n else small[i] for i in range(3)], "none": []}[kind]
    return [jpeg(im, 75) for im in chosen]


rows, thread, scene = [], None, None
for task in tasks[:turns]:
    role, schema = lab.role(way, task["guess"] + 1)
    role = (model or role[0], tier or role[1], role[2])
    if pictures in ("kept", "one"):
        task = next(t for t in tasks if t["scene"] == 0) if scene is None else task
    if thread is None or way == "mixed":
        thread = lab.codex.thread(role)
        lab.codex.turn(thread, [{"type": "text", "text": "Nothing was said yet."}], schema)
    if pictures in ("kept", "one") and scene is None:
        # The pictures arrive once, later turns only add words.
        scene = task["scene"]
        lab.codex.turn(thread, [{"type": "text", "text": "The screen now. Nothing was said yet."}, *map(part, shots(task, "mid"))], schema)
        tasks_here = [t for t in choose(real(Path(folder, "tasks.json").read_text()), 100) if t["scene"] == scene]
        for t in tasks_here[:turns]:
            first.clear()
            new = [part(shots(t, "mid")[t["guess"]])] if pictures == "one" else []
            what = f"Only the picture of monitor {t['guess'] + 1} is new, the others are unchanged." if new else "The screen is unchanged."
            start = time.monotonic()
            text, usage = lab.codex.turn(thread, [{"type": "text", "text": f"{what} Only this message counts.\nUser: {t['say']}\n\nThe user has paused."}, *new], schema)
            end = time.monotonic()
            answer = real(text)
            ok = judge(t, {"said": answer["say"], "point": lab.point("mid", 1, answer["steps"])})
            rows.append((first["t"] - start, end - start, usage["outputTokens"], usage["inputTokens"] - usage["cachedInputTokens"], ok))
        break
    content = [{"type": "text", "text": ALONE + f"User: {task['say']}\n\nThe user has paused."}, *map(part, shots(task, pictures))]
    first.clear()
    start = time.monotonic()
    try:
        text, usage = lab.codex.turn(thread, content, schema)
    except (RuntimeError, TimeoutError) as error:
        print(name, "failed:", str(error)[:90])
        thread = None
        continue
    end = time.monotonic()
    answer = real(text)
    ok = judge(task, {"said": answer["say"], "point": lab.point(way, task["guess"] + 1, answer["steps"])})
    rows.append((first["t"] - start, end - start, usage["outputTokens"], usage["inputTokens"] - usage["cachedInputTokens"], ok))
if rows:
    f, t, o, u, ok = zip(*rows)
    print(f"{name:22} n {len(rows):2} first token {1000 * st.median(f):5.0f} ms  answer {1000 * st.median(t):5.0f}  slowest {1000 * max(t):5.0f}  out {st.mean(o):3.0f}  new tokens {st.mean(u):5.0f}  hits {sum(ok)}/{len(ok)}")
lab.codex.close()
