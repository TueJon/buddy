"""The app keeps a conversation for up to ten turns. What do sharp pictures cost when they pile up in it?"""

import json
import sys
import time

from lab import ALONE, SIZES, Image, Lab, choose, jpeg, part

lab = Lab(sys.argv[1])
way = sys.argv[2]
tasks = choose(json.load(open(sys.argv[1] + "/tasks.json")), 36)[:9]
role, schema = lab.role(way, 2)
thread = lab.codex.thread(role)
lab.codex.turn(thread, [{"type": "text", "text": "Nothing was said yet."}], schema)
out = []
for task in tasks:
    s = task["scene"]
    images = {"now": [jpeg(lab.overview(s), 64)], "three": [jpeg(lab.screen(s, i), 75) for i in range(3)]}
    images["mid"] = [jpeg(lab.screen(s, i).resize(SIZES["mid"], Image.Resampling.LANCZOS), 75) for i in range(3)]
    images["focus"] = images["now"] + images["three"][1:2]
    content = [{"type": "text", "text": ALONE + f"User: {task['say']}\n\nThe user has paused."}, *map(part, images[way])]
    start = time.monotonic()
    _, usage = lab.codex.turn(thread, content, schema)
    out.append((round(time.monotonic() - start, 1), usage["inputTokens"], usage["inputTokens"] - usage["cachedInputTokens"]))
print(way, "seconds, tokens, uncached per turn:", out)
lab.codex.close()
