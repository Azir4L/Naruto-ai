# -*- coding: utf-8 -*-
"""按 opp_height(obs42[40]) 分档看冲刺技能的命中率 —— 验证「迪达拉骑鸟时冲刺招打不中」。"""
import glob, json, collections
SK = ["skill3", "skill1", "c3a", "c3c2", "attack", "c1a", "skill2", "ult_a"]
HB = [(0.0, 0.15), (0.15, 0.30), (0.30, 0.45), (0.45, 0.70), (0.70, 9.9)]
st = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
for f in glob.glob(".cap/teach-*.jsonl"):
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
            continue
        a = r.get("aname") or ""
        if a not in SK:
            continue
        # 用「出手前一拍」的 obs42，避免因果错位
        o = r.get("obs42") or []
        if len(o) < 42:
            continue
        h = o[40]
        try:
            h = float(h)
        except Exception:
            continue
        k = None
        for lo, hi in HB:
            if lo <= h < hi:
                k = "%.2f-%.2f" % (lo, hi)
                break
        if k is None:
            k = "big"
        st[a][k][0] += 1
        if (r.get("dmg") or 0) > 0.001:
            st[a][k][1] += 1
for a in SK:
    print("===", a)
    for k in [("%.2f-%.2f" % x) for x in HB]:
        n, hh = st[a][k]
        if n < 8:
            print("   %s n=%-4d  (样本不足)" % (k, n))
            continue
        print("   %s n=%-4d hit=%-4d rate=%.2f" % (k, n, hh, hh / max(1, n)))
