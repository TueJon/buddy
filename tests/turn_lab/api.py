"""The same request straight to the API instead of through Codex. api.py SCREENS [turns]. Costs a few cents."""

import json
import statistics as st
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parents[1] / "picture_lab"), str(Path(__file__).parents[2])]
from lab import SIZES, Eager, Image, Lab, choose, jpeg, judge, part  # noqa: E402

lab = Lab(sys.argv[1])
tasks = choose(json.loads(Path(sys.argv[1], "tasks.json").read_text()), 36)[::2][: int(sys.argv[2])]
role, _ = lab.role("mid", 1)
eager = Eager(planner="api", voice=False)
eager.instructions = role[2]
rows = []
for i, task in enumerate(tasks):
    body = eager.request({"story": [["user", task["say"]]], "speaking": False})
    for m in range(3):
        im = lab.screen(task["scene"], m).resize(SIZES["mid"], Image.Resampling.LANCZOS)
        body["input"][0]["content"].append({"type": "input_image", "image_url": part(jpeg(im, 75))["url"]})
    start = time.monotonic()
    answer = eager.read(eager.ask(body))
    took = time.monotonic() - start
    ok = judge(task, {"said": answer["say"], "point": lab.point("mid", 1, answer["steps"])})
    if i:  # the first one opens the connection and fills the cache
        rows.append((took, answer["output_tokens"], answer["input_tokens"], answer["cached_tokens"], ok))
t, o, n, c, ok = zip(*rows)
print(f"API, mid: n {len(t)} answer {1000 * st.median(t):.0f} ms slowest {1000 * max(t):.0f} out {st.mean(o):.0f} in {st.mean(n):.0f} cached {st.mean(c):.0f} hits {sum(ok)}/{len(ok)}")
lab.codex.close()
