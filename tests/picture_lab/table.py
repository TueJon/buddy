import json
import statistics as st
import sys

rows = [json.loads(line) for line in open(sys.argv[1])]
print(f"{'way':14}{'n':>4}{'all':>6}{'text':>6}{'icon':>6}{'tiny':>6}{'read':>6}{'here':>6}{'median s':>10}{'p90 s':>7}{'rounds':>8}{'tokens':>8}{'kB':>6}{'err':>5}")
for way in dict.fromkeys(r["way"] for r in rows):
    mine = [r for r in rows if r["way"] == way]
    good = [r for r in mine if "error" not in r]
    def rate(part):
        return f"{100 * sum(r['ok'] for r in part) / len(part):.0f}%" if part else "-"
    s = sorted(r["seconds"] for r in good)
    kinds = "".join(f"{rate([r for r in good if r['kind'] == k]):>6}" for k in ("text", "icon", "tiny", "read", "here"))
    mean = lambda k: st.mean(r[k] for r in good)
    print(f"{way:14}{len(good):>4}{rate(good):>6}{kinds}{st.median(s):>10.2f}{s[int(len(s) * 0.9)]:>7.2f}{mean('rounds'):>8.2f}{mean('tokens'):>8.0f}{mean('bytes') / 1000:>6.0f}{len(mine) - len(good):>5}")
