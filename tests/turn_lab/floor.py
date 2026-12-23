"""What is left of the first-token time without any picture? Short against full instructions, short against full answer."""

import statistics as st
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parents[1] / "picture_lab"), str(Path(__file__).parents[2])]
from lab import Lab  # noqa: E402

lab = Lab(".")
(model, tier, long), full = lab.role("mid", 1)
tiny = {"type": "object", "properties": {"steps": {"type": "array", "items": {"type": "string"}}}, "required": ["steps"], "additionalProperties": False}
short = "You control a desktop. Return the next key press for the request as steps, such as key super."
for name, text, schema in (("full instructions, full answer", long, full), ("full instructions, steps only", long, tiny), ("short instructions, steps only", short, tiny)):
    thread, times, used = lab.codex.thread((model, tier, text)), [], None
    for i in range(11):
        start = time.monotonic()
        _, used = lab.codex.turn(thread, [{"type": "text", "text": f"Only this message counts.\nUser: Öffne die Übersicht, Versuch {i}.\n\nThe user has paused."}], schema)
        if i:
            times.append(time.monotonic() - start)
    print(f"{name:34} answer {1000 * st.median(times):.0f} ms, fastest {1000 * min(times):.0f}, slowest {1000 * max(times):.0f}, out {used['outputTokens']}, in {used['inputTokens']}")
lab.codex.close()
