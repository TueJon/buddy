"""Where the time of each turn goes, from the event logs of real sessions. Prints numbers only, no content."""

import json
import statistics as st
import sys
from pathlib import Path


def line(name, values):
    v = sorted(values)
    if v:
        print(f"{name:58}{len(v):>4}{st.median(v):>8.0f}{v[int(len(v) * 0.9)] if len(v) > 1 else v[0]:>8.0f}{sum(v) / 1000:>8.1f}")


total = {}
add = lambda k, v: total.setdefault(k, []).append(v)
for folder in map(Path, sys.argv[1:]):
    rows = [json.loads(x) for x in (folder / "events.jsonl").open()]
    if not any(r["kind"] == "plan" for r in rows):
        continue
    plans = [(r["ms"] - r["data"]["ms"], r["ms"], r["data"]) for r in rows if r["kind"] == "plan"]
    heard = [r["ms"] for r in rows if r["kind"] == "heard" and r["data"]["text"].strip()]
    at = lambda kind: [r for r in rows if r["kind"] == kind]
    results, delivered, inputs, dispatch = at("result"), at("delivered"), at("input"), at("dispatch")
    acts = {r["data"]["response"]: r["ms"] for r in at("request")}
    print(f"{folder.name}: {len(plans)} plans, {len(acts)} with input, {sum(p[2]['stale'] for p in plans)} stale, "
          f"{sum(not p[2]['steps'] and not p[2]['say'] and not p[2]['stale'] for p in plans)} empty")
    for start, end, d in plans:
        add("3 plan, all", end - start)
        add("3 plan with input" if d["steps"] else "3 plan without input", end - start)
        before = [h for h in heard if h <= start + 5]
        after = [r["ms"] for r in results if r["ms"] <= start + 60]
        chained = after and (not before or after[-1] > before[-1]) and start - after[-1] < 100
        d["why"] = "chain" if chained else "words"
        if not chained and before:
            add("2 last word shown -> plan starts", start - before[-1])
    for start, end, d in plans:
        if d["response"] not in acts:
            continue
        asked = acts[d["response"]]
        first = next((r["ms"] for r in inputs if r["ms"] >= asked - 5), None)
        done = next((r["ms"] for r in delivered if r["ms"] >= asked - 5), None)
        result = next((r["ms"] for r in results if r["data"]["call"] == d["response"]), None)
        add("4 answer -> request", asked - end)
        if first and done and first <= done:
            add("5 request -> first key or mouse event", first - asked)
            add("6 first event -> all sent", done - first)
        if done and result and result >= done:
            add("7 sent -> screen judged settled", result - done)
        words = [h for h in heard if h <= start + 5]
        if d["why"] == "words" and words and first:
            add("A last word shown -> first event (speech turn)", first - words[-1])
        if d["why"] == "chain" and first:
            previous = [r["ms"] for r in inputs if r["ms"] < start]
            if previous:
                add("B last event -> next event (follow-up step)", first - previous[-1])
print(f"\n{'stage':58}{'n':>4}{'median':>8}{'p90':>8}{'sum s':>8}")
for name in sorted(total):
    line(name, total[name])
