# -*- coding: utf-8 -*-
"""把「CD 位与标签不同步」的行按来源拆成 接管 / 专家 两组。

## 为什么需要这个脚本

`prog/cd_maptest.py` 用「专家永远不会在 CD 未就绪时出招」当判据，测出
A 表（`runtime/obs_contract.py:102` 的 `CD_SKILLS`，idx24=attack）在
v19rcd2 / v18nf / v13pure 上是 0.0%，但在 **v15full / v15nf / v16nf /
v17nf 上是 8.7% / 10.3% / 10.9% / 40.6%**。

当时有两种解释：
  ① A 表本身在某些批次里有采集时点偏差（决策前 vs 决策后快照错位）；
  ② 数据里混进了不是专家出的动作。

这个脚本判定是哪一种：把每个 group（`文件名#局号`）按文件名是否命中
`build_bc_atk.TAKEOVER_TAGS` 分成两组，各自统计
「同一 group 内，本招上一次出现之后若干行内 CD 位仍是 0，但这次又出了这招」。

## 判据为什么用「同一 group 内的行距」而不是直接看 CD 位

`cd_ready()` 用的是 `now - last[nm] >= cd_of(nm)`（墙钟秒），而数据集是
按拍重采样的，所以「上一行出这招」与「CD 位翻回 1」之间隔几行取决于
采样间隔。只要 **同一 group 内上一行出过、这一行又出**（gap=1）而
CD 位是 0，就一定是「CD 未就绪仍出招」——与采样间隔无关。

## 实测结论（2026-11-13）

    v15full   接管组  308/4868 =  6.3%    专家组 0/4161 = 0.0%
    v15nf     接管组  383/5466 =  7.0%    专家组 0/4161 = 0.0%
    v16nf     接管组  455/6519 =  7.0%    专家组 0/4161 = 0.0%
    v17nf     接管组  489/2727 = 17.9%    专家组 0/510  = 0.0%
    v18nf     接管组 -（已被默认排除）     专家组 0/8783 = 0.0%
    v19atk    接管组 -（已被默认排除）     专家组 0/8783 = 0.0%
    v19rcd2   接管组 -（已被默认排除）     专家组 0/517  = 0.0%

（若把判据放宽成「任意行距」而不只是 gap==1，接管组会升到
 14.7% / 16.3% / 15.8% / 42.0%，专家组仍然是 0.0%。两句结论一样，
 只是 gap==1 这一列更硬——它排除了「采样间隔」这个唯一的替代解释。）

→ **解释 ② 成立，A 表没有错。** v15~v17 那三个数据集是在
`build_bc_atk.py` 加 `TAKEOVER_TAGS` 默认排除**之前**建的，里面混着
`--bc-takeover` 的网络接管批次；网络不看 CD 位就出招，于是
「标签招的 CD 位 = 0」在接管行上必然出现（接管行上 `action` 根本不是
专家动作）。v18nf 之后接管批次默认被排除，违规率回落到 0.0%。

这也说明第二十章 19.20~19.24 记的「数据卫生事故」影响比当初估的更大：
它不只稀释了动作标签的分布，还污染了「CD 位 ↔ 标签」的联合分布——
而后者正是第二十章整章想测的东西。

用法：`py -u prog/cd_takeover_check.py [数据集名...]`
"""
import collections
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, os.path.join(ROOT, "train"))

from obs_contract import CD_SKILLS, I_CD_BASE        # noqa: E402
from build_bc_atk import TAKEOVER_TAGS               # noqa: E402

# 动作号 → 招式名（与 autoplay.NAME_IDX 一致，只列进 CD 表的那些）
AID = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3", 16: "scroll",
       17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}
MAP = {nm: I_CD_BASE + k for k, nm in enumerate(CD_SKILLS)}

DEFAULT_SETS = ("v15full", "v15nf", "v16nf", "v17nf", "v18nf", "v19atk",
                "v19rcd", "v19rcd2", "v13pure")


def is_takeover(group):
    base = str(group).split("#")[0]
    return any(t in base for t in TAKEOVER_TAGS)


def scan(path):
    """返回 (viol, tot)：两个 Counter，键是 "TAKE" / "EXPT"。"""
    d = np.load(path, allow_pickle=True)
    S, A, G = d["states"], d["actions"], d["groups"]
    viol = collections.Counter()
    tot = collections.Counter()
    for g in np.unique(G):
        key = "TAKE" if is_takeover(g) else "EXPT"
        last = {}
        for i in np.where(G == g)[0]:
            nm = AID.get(int(A[i]))
            if nm is None:
                continue
            j = MAP[nm]
            tot[key] += 1
            prev = last.get(nm)
            # gap==1 是硬判据：上一行刚出这招、这一行又出，CD 位却还是 0，
            # 没有任何采样间隔能解释，只能是「未就绪仍出招」。
            if prev is not None and i - prev == 1 and S[i, j] < 0.5:
                viol[key] += 1
            last[nm] = i
    return viol, tot


def fmt(viol, tot, key):
    if not tot[key]:
        return "  -（该组为空）"
    return "%5d/%-6d = %5.1f%%" % (viol[key], tot[key],
                                   100.0 * viol[key] / tot[key])


def main(argv):
    names = argv or list(DEFAULT_SETS)
    print("[cd_takeover] 判据：同 group 内 gap==1 且 CD 位 = 0 仍出该招")
    print("[cd_takeover] 接管标签 %d 个：%s"
          % (len(TAKEOVER_TAGS), ", ".join(TAKEOVER_TAGS)))
    print()
    print("%-9s  %-24s  %-24s" % ("数据集", "接管组", "专家组"))
    for nm in names:
        p = os.path.join(ROOT, "data", "bc_atk_%s.npz" % nm)
        if not os.path.exists(p):
            continue
        viol, tot = scan(p)
        print("%-9s  %-24s  %-24s"
              % (nm, fmt(viol, tot, "TAKE"), fmt(viol, tot, "EXPT")))
    print()
    print("[cd_takeover] 读法：专家组的百分比就是 A 表的自检结果。"
          "接管组不为 0 是必然的——接管行的 action 是网络 argmax，"
          "网络不读 CD 位。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
