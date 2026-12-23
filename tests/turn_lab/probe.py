"""What happens inside one planner call through Codex: timestamps of every notification. Uses drawn screens."""

import json
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parents[1] / "picture_lab"), str(Path(__file__).parents[2])]
from lab import ALONE, Lab, choose, part, jpeg  # noqa: E402

lab = Lab(sys.argv[1])
codex = lab.codex
models = codex.call("model/list", {})
for m in models.get("data", []):
    print(m.get("model") or m.get("id"), [e.get("reasoningEffort") for e in m.get("supportedReasoningEfforts", [])], [t.get("id") for t in m.get("serviceTiers", [])] or m.get("additionalSpeedTiers"), m.get("inputModalities"))
marks = []
load = json.loads


class Tap:
    def __getattr__(self, name):
        return getattr(json, name)

    @staticmethod
    def loads(text):
        m = load(text)
        if isinstance(m, dict) and "method" in m:
            item = (m.get("params") or {}).get("item") or {}
            marks.append((time.monotonic(), m["method"] + (":" + item["type"] if item.get("type") else "")))
        return m


import buddy.codex as module  # noqa: E402

module.json = Tap()
tasks = choose(json.load(open(sys.argv[1] + "/tasks.json")), 36)
role, schema = lab.role("mid", 1)
thread = codex.thread(role)
codex.turn(thread, [{"type": "text", "text": "Nothing was said yet."}], schema)
for task in tasks[:4]:
    images = [part(jpeg(lab.screen(task["scene"], i).resize((1280, 720)), 75)) for i in range(3)]
    marks.clear()
    start = time.monotonic()
    text, usage = codex.turn(thread, [{"type": "text", "text": ALONE + "User: " + task["say"]}, *images], schema)
    seen, out = set(), []
    for t, name in marks:
        if name not in seen:
            seen.add(name)
            out.append(f"{name} {1000 * (t - start):.0f}")
    print(f"total {1000 * (time.monotonic() - start):.0f} ms, out {usage['outputTokens']} reasoning {usage.get('reasoningOutputTokens')} |", " · ".join(out))
codex.close()
