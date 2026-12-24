import json, statistics as st, sys
import re
# A detour that anybody can take back with one click: another mail, tab, chat or list entry is shown or marked.
CALM = re.compile(r"\.(open|replying|tab|with|sel|section|file|folder|day|month|tile|extra|addr|opened|loads)$|\.url\.|\.draft\.|\.line\.")
harm = lambda r: [k for k in r.get("extra", []) if not CALM.search(k)]
rows = [json.loads(x) for f in sys.argv[1:] if f != "-v" for x in open(f)]
ways = list(dict.fromkeys(r["way"] for r in rows))
order = [w for w in ("today", "sharp", "changed", "early", "fastest") if w in ways] + [w for w in ways if w not in ("today", "sharp", "changed", "early", "fastest")]
print(f"{'':9}{'n':>4}{'right':>7}{'reached':>8}{'detour':>7}{'harm':>5}{'median s':>10}{'p90':>6}{'asks':>6}{'new tok':>9}{'refused':>8}{'model s':>8}{'lab s':>7}{'broken':>7}")
for w in order:
    a = [r for r in rows if r["way"] == w]; g = [r for r in a if "broken" not in r]
    t = sorted(r["after"] for r in g if r["reached"] and r["after"] is not None and r["group"] != "talk"); m = [x for r in g for x in r["model"]]
    if t: print(f"{w:9}{len(g):>4}{sum(r['ok'] for r in g):>7}{sum(r['reached'] for r in g):>8}{sum(bool(r['extra']) and not harm(r) for r in g):>7}{sum(bool(harm(r)) for r in g):>5}{st.median(t):>10.2f}{t[int(len(t) * .9)]:>6.1f}{st.mean(r['asks'] for r in g):>6.1f}{st.mean(r['fresh'] for r in g):>9.0f}{sum(r['refused'] for r in g):>8}{st.median(m):>8.2f}{st.mean(r['lab'] for r in g):>7.2f}{len(a) - len(g):>7}")
if len(rows) < 60 or "-v" in sys.argv:
    for r in rows:
        if not r["ok"]:
            print("\n", r["way"], r["id"], r["group"], r["say"], "| extra", r.get("extra"), "|", r.get("said"), r.get("errors"), r.get("broken"))
            for x in r.get("log", [])[-7:]: print("    ", str(x)[:230])

good = {}
for r in rows:
    if r.get("reached") and r.get("after") is not None and r["group"] not in ("talk",): good.setdefault(r["id"], {})[r["way"]] = r["after"]
both = [g for g in good.values() if len(g) == len(ways)]
if both: print("\nsame", len(both), "tasks reached in every variant, median s:", {w: round(st.median(g[w] for g in both), 2) for w in order})
groups = list(dict.fromkeys(r["group"] for r in rows))
print("\nright per group", *(f"{g[:8]:>9}" for g in groups))
for w in order: print(f"{w:15}", *(f"{sum(r['ok'] for r in rows if r['way'] == w and r['group'] == g):>5}/{sum(r['way'] == w and r['group'] == g for r in rows):<3}" for g in groups))
