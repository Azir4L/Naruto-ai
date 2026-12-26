# -*- coding: utf-8 -*-
"""判定哪一张 CD 索引表是对的：A 表（obs_contract）还是 B 表（错位一位的手写副本）。

## 判据：标签自己会说话

专家（规则 AI）永远不会在 CD 未就绪时出招 —— `pick_skill()` 里有
`now - self.last.get(nm, -1e9) < cd_of(nm)` 的过滤。所以对任意一份
「专家采集」的数据集，用哪张表算出的「标签招的 CD 未就绪率」越低，
那张表就越对。这个判据不需要任何外部真值。

## 实测（2026-11-13）

    bc_atk_v19rcd2  n=5794 : A表   0/517  =  0.0%   B表 322/517  = 62.3%
    bc_atk_v18nf    n=194923: A表   2/8783 =  0.0%   B表 1685/8783 = 19.2%
    bc_atk_v13pure  n=4381 : A表   0/4161 =  0.0%   B表 1052/4161 = 25.3%
    bc_atk_v15full  n=48969: A表 788/9029 =  8.7%   B表 1498/9029 = 16.6%

v15full 的 8.7% 不是 A 表的错 —— 那批数据里混着 `--bc-takeover` 的
接管行（`action` 是网络 argmax，网络不读 CD 位）。按 group 拆开之后
专家组的违规率是 **0/4161 = 0.0%**，见 `prog/cd_takeover_check.py`
与文档 20.11.7。

## 为什么 MAP_A / MAP_B 要写死

这是对照实验，两张表都必须**独立于** `obs_contract` 写出来，否则就变成
「自己证明自己」。为了防手抄出错，下面用 assert 检查 MAP_A 与
`obs_contract.CD_SKILLS` 逐位一致 —— 抄错了会立刻炸，而不是悄悄给出
一个看起来合理的百分比。

（这个 assert 曾经救过一次：最早 `.tmp/mask_ab.py` 里手写的 CD 表把
idx24 写成 skill1、idx33 写成 attack，算出了「专家在 CD 未就绪时出招
61.4%」这种荒谬结果，并让第二十章 §20.11 的结论建立在一个假数字上。）
"""
import os
import sys

import numpy as np

AID = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3", 16: "scroll",
       17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}

# A 表：`runtime/obs_contract.py:102` 的顺序（attack 在 idx24）
MAP_A = {"attack": 24, "skill1": 25, "skill2": 26, "skill3": 27, "c1a": 28,
         "c1c2": 29, "c2a": 30, "c3c2": 31, "c3a": 32, "scroll": 33}
# B 表：`train/_chk_cd_reliance.py:38` 的旧手写 CDMAP（整体错位一位）
MAP_B = {"attack": 33, "skill1": 24, "skill2": 25, "skill3": 26, "c1a": 27,
         "c1c2": 28, "c2a": 29, "c3c2": 30, "c3a": 31, "scroll": 32}

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
from obs_contract import CD_SKILLS, I_CD_BASE        # noqa: E402

_CONTRACT = {nm: I_CD_BASE + k for k, nm in enumerate(CD_SKILLS)}
assert _CONTRACT == MAP_A, "MAP_A 与 obs_contract 不一致：%s vs %s" % (_CONTRACT, MAP_A)


def score(S, A, m):
    """返回 (bad, tot, per)：标签招在该表的 CD 位上是否为 0。"""
    bad = tot = 0
    per = {}
    for i, a in enumerate(A.tolist()):
        nm = AID.get(a)
        j = m.get(nm)
        if j is None:
            continue
        tot += 1
        d = per.setdefault(nm, [0, 0])
        d[1] += 1
        if S[i, j] < 0.5:
            bad += 1
            d[0] += 1
    return bad, tot, per


def main():
    files = ["data/bc_atk_v19rcd2.npz", "data/bc_atk_v18nf.npz",
             "data/bc_atk_v13pure.npz", "data/bc_atk_v15full.npz"]
    for f in files:
        p = os.path.join(ROOT, f)
        if not os.path.exists(p):
            continue
        d = np.load(p, allow_pickle=True)
        S = d["states"].astype(np.float32)
        A = d["actions"].astype(np.int64)
        print("\n=== %s  n=%d ===" % (f, len(S)))
        for tag, m in (("A 表(obs_contract attack@24)", MAP_A),
                       ("B 表(_chk_cd_reliance 旧)", MAP_B)):
            bad, tot, per = score(S, A, m)
            print("  %-30s 标签未就绪 %d/%d = %5.1f%%"
                  % (tag, bad, tot, bad / tot * 100 if tot else 0.0))
            if tot:
                det = " ".join("%s %.0f%%" % (k, v[0] / v[1] * 100)
                               for k, v in sorted(per.items(),
                                                  key=lambda kv: -kv[1][1]))
                print("      分招 %s" % det)


if __name__ == "__main__":
    main()
