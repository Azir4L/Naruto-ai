# -*- coding: utf-8 -*-
"""临时诊断：lag 字段的语义、与 hit/dmg 的关系、以及能否当观测。"""
import collections
import glob
import json
import os

import numpy as np

CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")

c = collections.Counter()
cross = collections.Counter()
n_att = 0
for p in sorted(glob.glob(os.path.join(CAP, "teach-*.jsonl"))):
    if p.endswith("-reattr.jsonl"):
        continue
    for line in open(p, encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        an = r.get("aname") or ""
        if an.startswith("move_") or an == "still":
            continue
        n_att += 1
        lg = r.get("lag")
        c[repr(lg)] += 1
        cross[(repr(lg), bool(r.get("hit")), bool(r.get("dmg")))] += 1

print("攻击行 n =", n_att)
print("lag 取值 top10:")
for k, v in c.most_common(10):
    print("   %-10s %d" % (k, v))
print("lag × (hit, dmg) top10:")
for k, v in cross.most_common(10):
    print("   lag=%-8s hit=%-5s dmg=%-5s -> %d" % (k[0], k[1], k[2], v))

# npz 里 lag 列的实际取值
z = np.load(os.path.join(CAP, "..", "data", "bc_all_g_obs34.npz"), allow_pickle=True)
print("\nnpz keys:", list(z.files))
