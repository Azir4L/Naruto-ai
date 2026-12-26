"""离线假设检验：4 颗奥义点是「4 个独立槽位」而不是「1 个计数器」（v21）

为什么之前全灭
  19 条路线都在找**单个地址**同时记录 4→3→2→1。若游戏里 4 颗点各有一个独立
  字段（每颗一个 bool / float / int），那么没有任何单地址能覆盖整条阶梯 ——
  这和「arena 段里 4→3 精确匹配剩 0」的实测完全吻合。

本脚本的三个判据（全部在 npz 上离线跑，不碰游戏）
  P1 单向衰减位：v[4] != v[3] 且 v[3] == v[2] == v[1]（掉下去就不再回来）
  P2 阶梯衰减位：v 在四级里正好出现「一次下降」（v4!=v3 或 v3!=v2 或 v2!=v1）
  P3 归一化进度：v4 是 1.0/满/满量程，单调不增，且至少两级不同

对每个判据都能检查「满足的地址数是否正好是 1（或 4）」。
4 颗点若各占一字段，应该恰好有 4 个地址，其中 3 个在阶梯里逐个掉下去、1 个始终不变。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
NPZ = os.path.join(HERE, "..", "models", "orb_scale.npz")


def load():
    z = np.load(NPZ)
    return z["arrs"], [int(x) for x in z["orbs"]], int(z["lo"][0])


def show(tag, idx, arrs, orbs, lo, as_float=False, limit=30):
    print("  [%s] %d 个" % (tag, len(idx)))
    for i in idx[:limit]:
        if as_float:
            vals = [float(arrs[k][i:i + 1].view(np.float32)[0]) for k in range(len(orbs))]
            print("     %s  %s" % ("0x%x" % (lo + int(i) * 4), ["%.4f" % v for v in vals]))
        else:
            vals = [int(arrs[k][i]) for k in range(len(orbs))]
            print("     %s  %s" % ("0x%x" % (lo + int(i) * 4), vals))


def main():
    arrs, orbs, lo = load()
    # 统一按 orbs 从高到低排序
    order = np.argsort([-o for o in orbs])
    a = [arrs[k] for k in order]
    os_ = [orbs[k] for k in order]
    print("=== levels=%s 槽=%d lo=0x%x ===" % (os_, len(a[0]), lo))

    # ---------- P1：单向衰减位（int32 视角，只看 0/1 与 0/非0）----------
    for name, f in (("int01", lambda x: x.astype(np.int64)),
                    ("f32", lambda x: x.view(np.float32).astype(np.float64))):
        v = [f(x) for x in a]
        if name == "int01":
            b = [(x != 0) for x in v]
        else:
            b = [(np.isfinite(x) & (x > 0.5)) for x in v]
        b4, b3, b2, b1 = b
        p1 = b4 & (~b3) & (~b2) & (~b1)
        print("-- P1 单向衰减位（%s）--" % name)
        show("P1", np.where(p1)[0], a, os_, lo, as_float=(name == "f32"))

        # 阶梯：正好在某一级掉下去
        drop_at3 = b4 & (~b3) & (~b2) & (~b1)
        drop_at2 = b4 & b3 & (~b2) & (~b1)
        drop_at1 = b4 & b3 & b2 & (~b1)
        print("   drop@3 %d / drop@2 %d / drop@1 %d / 全程亮 %d"
              % (drop_at3.sum(), drop_at2.sum(), drop_at1.sum(),
                 (b4 & b3 & b2 & b1).sum()))

    # ---------- P3：归一化单调不增且至少两级不同 ----------
    for name, f in (("int32", lambda x: x.astype(np.float64)),
                    ("f32", lambda x: x.view(np.float32).astype(np.float64))):
        v = [f(x) for x in a]
        ok = np.ones(v[0].shape, bool)
        for i in range(len(v) - 1):
            ok &= np.isfinite(v[i]) & np.isfinite(v[i + 1]) & (v[i] >= v[i + 1])
        changed = np.zeros_like(ok)
        for i in range(len(v) - 1):
            changed |= (v[i] != v[i + 1])
        ok &= changed
        if name == "f32":
            ok &= (np.abs(v[0]) < 1e6) & (np.abs(v[-1]) < 1e6)
        else:
            ok &= (np.abs(v[0]) < 1e6) & (np.abs(v[-1]) < 1e6)
        print("-- P3 单调不增+有变化（%s）--" % name)
        show("P3-" + name, np.where(ok)[0], a, os_, lo, as_float=(name == "f32"), limit=20)


if __name__ == "__main__":
    main()
