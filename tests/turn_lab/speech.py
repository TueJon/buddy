"""Delay of the live transcript: end of each spoken stretch against the last word shown for it. Loudness only, no words."""

import json
import statistics as st
import subprocess
import sys
from pathlib import Path

import numpy as np

late, first = [], []
for folder in map(Path, sys.argv[1:]):
    rows = [json.loads(x) for x in (folder / "events.jsonl").open()]
    start = next(r["ms"] for r in rows if r["kind"] == "recording" and r["data"]["name"] == "microphone")
    heard = [r["ms"] for r in rows if r["kind"] == "heard" and r["data"]["text"].strip()]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", folder / "microphone.webm", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.int16).astype(float)[: len(raw) // 2 // 320 * 320].reshape(-1, 320)
    level = np.sqrt((x**2).mean(1)) + 1
    loud = level > max(np.percentile(level, 30) * 4, 250)
    spans = []
    for i in np.flatnonzero(loud):
        t = start + i * 20
        if spans and t - spans[-1][1] < 600:
            spans[-1][1] = t + 20
        else:
            spans.append([t, t + 20])
    spans = [s for s in spans if s[1] - s[0] > 400]
    for (a, b), after in zip(spans, [*spans[1:], [1e12, 0]]):
        words = [h for h in heard if a + 150 <= h < min(after[0] + 200, b + 3000)]
        if words:
            late.append(words[-1] - b)
            first.append(words[0] - a)
    print(folder.name, len(spans), "stretches", len(heard), "words")
for name, v in (("start of speech -> first word shown", first), ("end of speech -> last word shown", late)):
    v.sort()
    print(f"{name:42} n {len(v)} median {st.median(v):.0f} p90 {v[int(len(v) * 0.9)]:.0f} min {v[0]:.0f} max {v[-1]:.0f}")
