import json, re, sys
t = json.load(open(sys.argv[1])); plain = lambda s: re.sub(r"[^\wäöüß ]", " ", s.lower()).split()
for f in sys.argv[2:]:
    o = json.load(open(f)); wrong = []; n = 0
    for k, v in t.items():
        got = o.get(k) or o.get(v)
        if not got: print("missing", k); continue
        h = "".join(w for _, w in got["words"]); a, b = plain(v), plain(h); n += len(a)
        miss = [x for x in a if x not in b]
        if miss: wrong.append((len(miss), v, h))
    print(f.split("/")[-1], "different words", sum(w[0] for w in wrong), "of", n, "in", len(wrong), "sentences")
    for w in sorted(wrong, reverse=True)[:7]: print("   ", w[1], "=>", w[2])
