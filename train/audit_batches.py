# -*- coding: utf-8 -*-
"""审计全部 teach-11*.jsonl：坐标是否冻结、hk 字段是否真采集、攻击样本数。

判定冻结：self[0]（x）的 unique 值 <= 1（坐标读死）。
判定 hk 真值：日志里存在 hk 且 hk[0] >= 0 的记录。
"""
import glob
import json
import os
import sys

CAP = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "..", ".cap"))
EXCL = set()
for a in sys.argv[1:]:
    EXCL.add(a)


def main():
    rows = []
    for p in sorted(glob.glob(os.path.join(CAP, "teach-11*.jsonl"))):
        nm = os.path.basename(p)
        if any(x and x in nm for x in EXCL):
            continue
        xs = set()
        n = 0
        n_hk = 0
        n_hk_real = 0
        n_atk = 0
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                for ln in f:
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        r = json.loads(ln)
                    except Exception:
                        continue
                    n += 1
                    loc = r.get("loc") or {}
                    me = loc.get("self")
                    if isinstance(me, (list, tuple)) and me:
                        xs.add(round(float(me[0]), 4))
                    if "hk" in r:
                        n_hk += 1
                        h = r.get("hk")
                        if isinstance(h, (list, tuple)) and h and isinstance(h[0], int) and h[0] >= 0:
                            n_hk_real += 1
                    if int(r.get("action", -1)) >= 9:
                        n_atk += 1
        except Exception as e:
            print("!! %s %s" % (nm, e))
            continue
        if n == 0:
            continue
        rows.append((nm, n, len(xs), n_atk, n_hk, n_hk_real))

    rows.sort(key=lambda r: -r[1])
    print("%-38s %6s %5s %6s %6s %7s" % ("file", "rows", "uniqx", "atk", "hk", "hk_real"))
    froz = []
    for nm, n, ux, na, nh, nr in rows:
        flag = "  FROZEN" if ux <= 1 else ""
        print("%-38s %6d %5d %6d %6d %7d%s" % (nm, n, ux, na, nh, nr, flag))
        if ux <= 1:
            froz.append(nm)
    print("\n[sum] files=%d rows=%d frozen=%d atk=%d hk_real=%d"
          % (len(rows), sum(r[1] for r in rows), len(froz),
             sum(r[3] for r in rows), sum(r[5] for r in rows)))
    print("[frozen]", ",".join(froz) if froz else "(none)")


if __name__ == "__main__":
    main()
