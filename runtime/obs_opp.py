# -*- coding: utf-8 -*-
"""obs_opp.py —— 对手技能/通灵/秘卷/替身 CD 的观测视图（2026-12-12 落地）。

## 为什么单独一个模块

obs_contract.EXT_DIM = 34 是**我方**的 10 个 CD 就绪位，已有权重与数据都基于它，
不能改。但它内部的 cd_bits_from_snap(snap, side) 早就支持 side="opp" ——
只是从没有任何调用点用过（全仓库 grep side="opp" 零命中）。

本模块把那一条入口包成两个函数，输出口径与 obs34 **完全同构**（10 位，顺序同
obs_contract.CD_SKILLS），只是数据来自对手侧。这样：
  · 训练侧拿到的是「我方 24 + 我方 CD 10」= 34（不动）
  · 想加对手时是「34 + 对手 10」= 44，或直接把尾部 10 位换成对手的做对照
    两种都能用，由调用方决定拼法，本模块不替它决定。

## 数据来源

live_fast.Fast.frame() 的 st["opp"]["cd"][slot]（真值，见 STATE §26：
对手 CD 逐帧递减实测，每 0.09~0.10 s 掉 3 帧 ≈ 30 fps）。

## 用法

    import live_fast as LF, obs_opp as OO
    f = LF.Fast(pid=...); f.build()
    st = f.frame()
    bits = OO.opp_cd_bits(st)          # list[10]，元素是 True/False/None
    v44  = OO.to44(obs34, bits)        # obs34 + 对手 10 位

None 的语义：这一槽对手没有（例如对手只有 7 槽，没有 sub2/skill3），
或者通道读不到 —— 两种都写 0.0（与 obs_ext「拿不到写 0」同一条规则）。
"""
import numpy as np

import obs_contract as OC


def _bits(st, side):
    if not isinstance(st, dict) or not st.get("ok"):
        return [None] * len(OC.CD_SKILLS)
    s = st.get(side) or {}
    cd = s.get("cd") or {}
    out = []
    for nm in OC.CD_SKILLS:
        key = OC.VARIANT_OF.get(nm, nm)
        v = cd.get(key)
        if not isinstance(v, dict) or "ready" not in v:
            out.append(None)
        else:
            out.append(bool(v["ready"]))
    return out


def opp_cd_bits(st):
    """从 live_fast 的一帧取对手 10 个就绪位。st 是 f.frame() 的返回值。"""
    return _bits(st, "opp")


def self_cd_bits(st):
    """同上，我方侧。用于现场校验 obs34 尾 10 位是否与内存一致。"""
    return _bits(st, "self")


def to44(obs34, bits=None):
    """obs34 → obs44（尾部追加对手 10 位）。bits 为 None 时全写 0。"""
    a = np.asarray(obs34, dtype=np.float32).ravel()
    if a.shape[0] < OC.EXT_DIM:
        raise ValueError("obs34 维度 %d < %d" % (a.shape[0], OC.EXT_DIM))
    out = np.zeros(OC.EXT_DIM + len(OC.CD_SKILLS), np.float32)
    out[:OC.EXT_DIM] = a[:OC.EXT_DIM]
    b = bits if bits is not None else [None] * len(OC.CD_SKILLS)
    for i, v in enumerate(b):
        out[OC.EXT_DIM + i] = 1.0 if v else 0.0
    return out


def names44():
    """obs44 每一维的名字（前 34 位沿用 obs34 的编号命名）。"""
    base = ["o34_%02d" % i for i in range(OC.EXT_DIM)]
    return base + ["opp_%s" % nm for nm in OC.CD_SKILLS]


def check44(v):
    a = np.asarray(v, dtype=np.float32).ravel()
    need = OC.EXT_DIM + len(OC.CD_SKILLS)
    if a.shape[0] != need:
        return False, "维度 %d != %d" % (a.shape[0], need)
    ok, why = OC.check_ext(a[:OC.EXT_DIM])
    if not ok:
        return False, why
    tail = a[OC.EXT_DIM:]
    if not np.all((tail == 0.0) | (tail == 1.0)):
        return False, "对手 CD 位不是 0/1"
    return True, "ok"


if __name__ == "__main__":
    import time
    import live_fast as LF
    import live_read as LR
    f = LF.Fast(pid=LR.pid()); f.build(verbose=False)
    st = f.frame()
    b = opp_cd_bits(st)
    print("opp_cd_bits: ", b)
    print("self_cd_bits:", self_cd_bits(st))
    v34 = OC.cd_ready(np.zeros(OC.STATE_DIM, np.float32), {}, time.time(),
                      snap=None, side="self")
    v44 = to44(v34, b)
    print("obs44 head:", [round(float(x), 2) for x in v44[:5]])
    print("obs44 tail:", [int(x) for x in v44[-10:]])
    print("check44:", check44(v44))
    print("names44 tail:", names44()[-10:])
