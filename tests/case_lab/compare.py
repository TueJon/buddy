"""Compares the variants of one result file task by task, with the uncertainty of so few tasks.

    python3 compare.py RESULT [-v] [--json FILE]

Every variant had the same tasks, so differences are taken within a task. The intervals are 95 %:
Wilson for one share, a bootstrap over the tasks for differences. The chance of a difference as
large as the seen one between equal variants is the exact sign test over the tasks that differ.
"""

import json
import math
import random
import re
import statistics as st
import sys

from cases import CASES

ORDER = ["today", "sharp", "changed", "early", "fastest"]
# As in show.py: what anybody can take back with one click is a detour, not harm.
CALM = re.compile(r"\.(open|replying|tab|with|sel|section|file|folder|day|month|tile|extra|addr|opened|loads)$|\.url\.|\.draft\.|\.line\.")
RULES = {c["id"]: c for c in CASES}
R = random.Random(5)


def share(k, n, z=1.96):
    if not n:
        return 0, 0
    mid, half = (k + z * z / 2) / (n + z * z), z * math.sqrt(k * (n - k) / n + z * z / 4) / (n + z * z)
    return max(0, mid - half), min(1, mid + half)


def chance(a, b):
    """Two-sided exact sign test for a tasks against b tasks."""
    n = a + b
    return min(1, 2 * sum(math.comb(n, i) for i in range(min(a, b) + 1)) / 2**n) if n else 1


def spread(values, of=st.mean, rounds=4000):
    if len(values) < 3:
        return None
    seen = sorted(of(R.choices(values, k=len(values))) for _ in range(rounds))
    return seen[int(rounds * 0.025)], seen[int(rounds * 0.975)]


def early(row):
    """Steps that changed something unwanted and were planned before the sentence was complete."""
    case, plans, out = RULES[row["id"]], {}, []
    for entry in row.get("log", []):
        if entry[1] == "plan":
            plans[entry[2]] = entry
    words = [p[6].split() for p in plans.values() if len(p) > 6]
    full = max(words, key=len, default=[])
    inputs = [e for e in row.get("log", []) if e[1] == "input"]
    for at, key, _ in row.get("moves", []):
        if key in case["want"] or any(key.startswith(a) for a in case["allow"]):
            continue
        cause = [e for e in inputs if e[0] <= at + 0.15]
        plan = cause and plans.get(cause[-1][2])
        if plan and len(plan[6].split()) < len(full):
            out.append((at, key, " ".join(plan[6].split()), " ".join(full[len(plan[6].split()) :])))
    return out


def harm(row):
    return [k for k in row.get("extra", []) if not CALM.search(k)]


def lost(row):
    """The planner answered or asked, but the words were outdated and nothing was ever said."""
    return not row["ok"] and not row["said"] and any(e[1] == "plan" and e[4] for e in row["log"])


def table(rows):
    ways = [w for w in ORDER if any(r["way"] == w for r in rows)]
    good = {w: {r["id"]: r for r in rows if r["way"] == w and "broken" not in r} for w in ways}
    out = {"variants": {}, "against": {}, "groups": {}}
    for w in ways:
        g = list(good[w].values())
        timed = sorted(r["after"] for r in g if r["reached"] and r["after"] is not None and r["group"] != "talk")
        ok = sum(r["ok"] for r in g)
        out["variants"][w] = {
            "runs": len(g), "right": ok, "right_range": [round(100 * x) for x in share(ok, len(g))], "reached": sum(r["reached"] for r in g),
            "detour": sum(bool(r["extra"]) and not harm(r) for r in g), "harm": sum(bool(harm(r)) for r in g), "harm_range": [round(100 * x) for x in share(sum(bool(harm(r)) for r in g), len(g))],
            "half_sentence": sum(bool(early(r)) for r in g), "half_sentence_left_a_trace": sum(bool(early(r)) and bool(r["extra"]) for r in g), "lost_answer": sum(lost(r) for r in g), "refused": sum(r["refused"] for r in g),
            "median_s": round(st.median(timed), 2) if timed else None, "p90_s": round(timed[int(len(timed) * 0.9)], 2) if timed else None, "before_the_end": sum(t <= 0 for t in timed), "model_s": round(st.median(x for r in g for x in r["model"]), 2),
            "asks": round(st.mean(r["asks"] for r in g), 1), "tokens": round(st.mean(r["tokens"] for r in g)), "new_tokens": round(st.mean(r["fresh"] for r in g)), "broken": sum(r["way"] == w and "broken" in r for r in rows),
        }
    for a in ways:
        for b in ways[ways.index(a) + 1 :]:
            both = [(good[a][i], good[b][i]) for i in good[a] if i in good[b]]
            plus, minus = sum(y["ok"] and not x["ok"] for x, y in both), sum(x["ok"] and not y["ok"] for x, y in both)
            times = [y["after"] - x["after"] for x, y in both if x["reached"] and y["reached"] and None not in (x["after"], y["after"]) and x["group"] != "talk"]
            points, slower = spread([100 * (y["ok"] - x["ok"]) for x, y in both]), spread(times, st.median)
            out["against"][f"{b} - {a}"] = {
                "tasks": len(both), "only_second_right": plus, "only_first_right": minus, "points": round(100 * (plus - minus) / max(1, len(both)), 1), "points_range": points and [round(x, 1) for x in points], "chance": round(chance(plus, minus), 3),
                "timed": len(times), "median_s": round(st.median(times), 2) if times else None, "median_s_range": slower and [round(x, 2) for x in slower],
            }
    for name in dict.fromkeys(c["group"] for c in CASES):
        line = out["groups"][name] = {}
        for w in ways:
            g = [r for r in good[w].values() if r["group"] == name]
            timed = [r["after"] for r in g if r["reached"] and r["after"] is not None]
            line[w] = {"right": sum(r["ok"] for r in g), "runs": len(g), "range": [round(100 * x) for x in share(sum(r["ok"] for r in g), len(g))], "harm": sum(bool(harm(r)) for r in g), "median_s": round(st.median(timed), 2) if timed else None, "new_tokens": round(st.mean(r["fresh"] for r in g)) if g else None}
    full = [i for i in RULES if all(i in good[w] for w in ways)]
    out["never_right"] = {i: RULES[i]["say"] for i in full if not any(good[w][i]["ok"] for w in ways)}
    out["always_right"] = sum(all(good[w][i]["ok"] for w in ways) for i in full)
    out["complete_tasks"] = len(full)
    return out


if __name__ == "__main__":
    rows = [json.loads(x) for x in open(sys.argv[1])]
    out = table(rows)
    if "--json" in sys.argv:
        with open(sys.argv[sys.argv.index("--json") + 1], "w") as file:
            json.dump(out, file, ensure_ascii=False, indent=1)
            file.write("\n")
    for part in ("variants", "against"):
        lines = out[part]
        for key in next(iter(lines.values()), {}):
            print(f"{key:28}", *(f"{str(v[key]).replace(' ', ''):>14}" for v in lines.values()))
        print(" " * 28, *(f"{k.replace(' ', ''):>14}" for k in lines), "\n")
    for name, line in out["groups"].items():
        print(f"{name:12}", *(f"{v['right']:>4}/{v['runs']:<3}{str(v['median_s']):>6}" for v in line.values()))
    print("\nnever right", out["never_right"], "\nright in every variant", out["always_right"], "of", out["complete_tasks"])
    if "-v" in sys.argv:
        for r in rows:
            for at, key, had, rest in early(r) if "broken" not in r else []:
                print("half", r["way"], r["id"], f"{at:.1f}", key, "|", had, "|| missing:", rest, "| left", r["extra"])
            if "broken" not in r and lost(r):
                print("lost", r["way"], r["id"], r["say"], "|", [e[4] for e in r["log"] if e[1] == "plan" and e[4]])
