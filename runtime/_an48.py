# -*- coding: utf-8 -*-
"""★ 关键：用「出手前一拍」的 obs42[40]（opp_height）分档，看各招命中率。

上一版 `_an47.py` 用的是**同一行**的 obs42 —— 那是「出招之后」采的，因果错位，
会把手打浮空的招算成「浮空也能中」。这里改成 prev-tick。
"""
import glob, json, collections
SK = ["skill3", "skill1", "c3a", "c3c2", "attack", "c1a", "skill2", "ult_a", "c1La"]
HB = [(0.0, 0.15), (0.15, 0.30), (0.30, 0.45), (0.45, 0.70), (0.70, 9.9)]
st = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))

def band(h):
    for lo, hi in HB:
        if lo <= h < hi:
            return "%.2f-%.2f" % (lo, hi)
    return "big"

for f in glob.glob(".cap/teach-*.jsonl"):
    prev = None
    try:
        fh = open(f, encoding="utf-8")
    except Exception:
        continue
    for line in fh:
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            prev = None
            continue
        a = r.get("aname") or ""
        if a in SK and prev is not None:
            po = prev.get("obs42") or []
            if len(po) >= 42:
                try:
                    h = float(po[40])
                except Exception:
                    h = None
                if h is not None:
                    k = band(h)
                    st[a][k][0] += 1
                    if (r.get("dmg") or 0) > 0.001:
                        st[a][k][1] += 1
        prev = r

print("按【出手前一拍】的 opp_height 分档（n>=10 才打印）")
for a in SK:
    print("===", a)
    for lo, hi in HB:
        k = "%.2f-%.2f" % (lo, hi)
        n, hh = st[a][k]
        if n < 10:
            print("   %s n=%-4d  -" % (k, n))
        else:
            print("   %s n=%-4d hit=%-4d rate=%.2f" % (k, n, hh, hh / max(1, n)))
