#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""build_bc_fact.py —— 因子化建集：移动头 + 出招头，不再丢移动帧。

## 为什么必须换建集口径

`build_bc_atk.py` 只留 `9..21`（排除 15），把 `0..8` 全部丢掉。实测语料：

    总行 380,163   有 obs34 157,535 (41.4%)
    移动帧 357,355 (obs34 146,978)     ← 全被扔掉
    攻击帧  22,808 (obs34  10,557)     ← 只用了这一份

也就是**只用了 6.7% 的可用帧**。而官方 `pata_ai_anbu_model.tflite` 是
因子化三头（`ud3 × lr3 × fight21`），移动与出招可以同时发生 —— 我们的
22 维扁平空间把它压成互斥，才是真正丢信息的地方。

## 本脚本产出什么

一个 npz，四种标签（对应官方三头的拆分方式）：

    states      (N,34)  obs34
    move        (N,)    0..8   移动头标签（9 类：八向 + still）
    attack      (N,)    0..10  出招头标签（`ATK_CLASSES` 索引，0 = 无招）
    has_attack  (N,)    bool   本帧是否真的出了招（attack != 0）
    groups      (N,)    文件名#局号

两个头各自独立训练、独立评估，再按官方做法合成一个动作：
    先按移动头给方向，若出招头给出非零招则这一拍改为出招（并补朝向）。

## 关键取舍（都写在这里，避免以后又踩）

1. **still（8）算移动头的一类**，不算「没动」。它是有意义的行为（等 CD、
   原地架招），丢掉它等于丢掉「什么时候该站着」这条决策。
2. **`attack` 标签从日志的 `aname`/`action` 直接取**，不做 CD 过滤 ——
   CD 状态已在 obs34 的后 10 维里，模型能自己学到「这招还没好」。
3. **不做 `--drop-still`**：那是在扁平 22 类口径下的权宜之计（still 占
   15% 会压垮多数类）；因子化以后 still 只是移动头 9 类里的一类，占比
   合理，不需要丢。
4. **`--min-dist/--max-dist` 可选**，用来研究距离分布的影响，默认不筛。

## 用法

    py train/build_bc_fact.py --glob "../.cap/teach-*.jsonl" --out data/bc_fact.npz
    py train/build_bc_fact.py --glob "../.cap/teach-11*.jsonl" --min-dist 0.4
"""
import argparse
import collections
import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# 出招头类别（与 nrt_actions.ACTION_NAMES 对齐；0 = 本帧不出招）
ATK_CLASSES = [9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 21]
ATK_NAME = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3", 13: "sub",
            16: "scroll", 17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}
ATK_IDX = {v: i + 1 for i, v in enumerate(ATK_CLASSES)}      # 1..11
MOVE_NAMES = ["move_%d" % i for i in range(8)] + ["still"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="../.cap/teach-*.jsonl")
    ap.add_argument("--out", default="../data/bc_fact.npz")
    ap.add_argument("--dim", type=int, default=34, choices=[24, 34, 35])
    ap.add_argument("--min-dist", type=float, default=0.0)
    ap.add_argument("--max-dist", type=float, default=99.0)
    ap.add_argument("--exclude", default="", help="逗号分隔的文件名子串，排除")
    a = ap.parse_args()

    base = HERE if not os.path.isabs(a.glob) else "/"
    files = sorted(glob.glob(a.glob, root_dir=None))
    if not files:
        files = sorted(glob.glob(os.path.join(base, a.glob)))
    if a.exclude:
        ex = [s for s in a.exclude.split(",") if s]
        n0 = len(files)
        files = [f for f in files if not any(s in os.path.basename(f) for s in ex)]
        print("[fact] --exclude %s：%d → %d 个文件" % (a.exclude, n0, len(files)))

    key = {24: "obs", 34: "obs34", 35: "obs35"}[a.dim]
    S, M, K, G = [], [], [], []
    miss = 0
    dist_c = collections.Counter()

    for f in files:
        fb = os.path.basename(f)
        for ln in open(f, encoding="utf-8", errors="ignore"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            o = r.get(key)
            if o is None or len(o) != a.dim:
                miss += 1
                continue
            act = r.get("action")
            if act is None or not (0 <= act <= 21):
                continue
            loc = r.get("loc") or {}
            d = loc.get("dist")
            if d is not None and not (a.min_dist <= d <= a.max_dist):
                continue
            if d is not None:
                dist_c[int(d)] += 1

            vals = np.asarray(o, dtype=np.float32)
            if not np.all(np.isfinite(vals)):
                continue

            if act <= 8:
                m = act                       # 0..8 移动头
                k = 0                         # 无招
            else:
                m = 8                         # 出招帧当作 still（朝向后由招覆盖）
                k = ATK_IDX.get(act, 0)
                if k == 0:
                    continue

            S.append(vals)
            M.append(m)
            K.append(k)
            G.append("%s#%s" % (fb, r.get("ep", 0)))

    if not S:
        print("[fact] 0 样本，检查 --glob / --dim")
        return 1

    S = np.asarray(S, dtype=np.float32)
    M = np.asarray(M, dtype=np.int64)
    K = np.asarray(K, dtype=np.int64)
    G = np.asarray(G)

    np.savez_compressed(os.path.join(HERE, a.out) if not os.path.isabs(a.out) else a.out,
                        states=S, move=M, attack=K,
                        has_attack=(K > 0).astype(np.int8), groups=G)

    print("[fact] 文件 %d 个 / 样本 %d / 缺 obs%d 跳过 %d"
          % (len(files), len(S), a.dim, miss))
    print("[fact] 移动头 9 类分布：%s"
          % {MOVE_NAMES[i]: int(c) for i, c in sorted(collections.Counter(M.tolist()).items())})
    print("[fact] 出招头 12 类分布：无招 %d / %s"
          % (int((K == 0).sum()),
             {ATK_NAME[ATK_CLASSES[i - 1]]: int(c) for i, c in
              sorted(collections.Counter(K[K > 0].tolist()).items())}))
    print("[fact] 移动头多数类基线 %.4f / 出招头（仅出招帧）多数类基线 %.4f"
          % (collections.Counter(M.tolist()).most_common(1)[0][1] / float(len(M)),
             (collections.Counter(K[K > 0].tolist()).most_common(1)[0][1]
              / float((K > 0).sum())) if (K > 0).any() else 0.0))
    print("[fact] 分组 %d 个" % len(set(G.tolist())))
    if dist_c:
        tot = sum(dist_c.values())
        print("[fact] 距离分布（前 10）：%s"
              % [(k, round(100.0 * v / tot, 1)) for k, v in dist_c.most_common(10)])
    print("[save] %s" % (os.path.join(HERE, a.out) if not os.path.isabs(a.out) else a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
