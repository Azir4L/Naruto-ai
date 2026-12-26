"""离线判据 v22：4 颗奥义点 = 4 个相邻槽位（结构体），不是一个计数器

为什么这条判据到目前为止没人试过
  前 20 条路线都在找「单个地址同时记录 4→3→2→1」。但对 Unity/UGUI 的 4 颗
  指示灯，最自然的实现是「4 个相邻字段，每颗一个 bool/float/int」——
  任何单地址判据都必然全灭，这正好解释了 arena 段 4→3 精确匹配剩 0。

判据（三个硬约束叠加，噪声极难同时满足）
  1. 4 个槽位地址相邻，步长 s ∈ {1,2,4,8,16,32,64,128}
  2. 亮灭模式必须是「前缀」（从左往右点亮）或「后缀」：
     level=4 → 1111, level=3 → 1110 (或 0111), level=2 → 1100, level=1 → 1000
  3. 相邻帧之间只允许「关掉一位」，不允许重新点亮已关掉的位

用法
  py orb_slots2.py                  # 用 models/orb_scale.npz
  py orb_slots2.py --region 0x... --len 0x...   # 只在指定范围搜（更快）
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
NPZ = os.path.join(HERE, "..", "models", "orb_scale.npz")

STRIDES = (1, 2, 4, 8, 16, 32, 64, 128)
CHUNK = 4 * 1024 * 1024  # 4M 槽 = 16MB，控制内存


def load():
    z = np.load(NPZ)
    return z["arrs"], [int(x) for x in z["orbs"]], int(z["lo"][0])


def patterns(order_reverse=False):
    """返回 [(lit4, lit3, lit2, lit1), ...] 期望的四级亮灭序列（右上到左下）。"""
    seq = [(1, 1, 1, 1), (1, 1, 1, 0), (1, 1, 0, 0), (1, 0, 0, 0)]
    if order_reverse:
        seq = [(1, 1, 1, 1), (0, 1, 1, 1), (0, 0, 1, 1), (0, 0, 0, 1)]
    return seq


def scan(arrs, orbs, lo, region=None, mode="bool"):
    """对每个候选 base，检查 4 个相邻槽（base + j*stride）在四级状态下的亮灭序列。

    第 k 级快照 a[k] 对应 orbs = 4-k；槽位 j 的期望亮灭由 patterns() 给出。
    """
    order = np.argsort([-o for o in orbs])
    a = [arrs[k] for k in order]
    n = len(a[0])

    if mode == "bool":
        lit = [(x != 0) for x in a]
    else:
        lit = []
        for x in a:
            f = x.view(np.float32)
            lit.append(np.isfinite(f) & (f > 0.5))

    if region:
        r0, r1 = region
        s0 = max(0, (r0 - lo) // 4)
        s1 = min(n, (r1 - lo) // 4)
    else:
        s0, s1 = 0, n
    print("搜索范围 槽[%d,%d) = %.1f MB，步长 %s"
          % (s0, s1, (s1 - s0) * 4 / 1048576.0, STRIDES))

    found = []
    for stride in STRIDES:
        span = 3 * stride
        L = n - span              # 合法 base 位置数
        if L <= 0:
            continue
        for rev in (False, True):
            pat = patterns(rev)
            m = np.zeros(L, bool)
            m[s0:min(L, s1)] = True
            for lv in range(4):
                for j in range(4):
                    want = bool(pat[lv][j])
                    sl = lit[lv][j * stride: j * stride + L]
                    m &= (sl == want)
                    if not m.any():
                        break
                if not m.any():
                    break
            if not m.any():
                continue
            hits = np.where(m)[0]
            print("  [stride %d rev=%s] 命中 %d 个" % (stride, rev, len(hits)))
            for h in hits[:12]:
                h = int(h)
                vals = [int(a[lv][h + j * stride]) for lv in range(4) for j in range(4)]
                print("     base=0x%x  grid=%s" % (lo + h * 4, vals))
                found.append({"base": "0x%x" % (lo + h * 4), "stride": stride,
                              "rev": rev, "grid": vals})
    return found


def main():
    region = None
    for i, x in enumerate(sys.argv):
        if x == "--region" and i + 2 < len(sys.argv):
            region = (int(sys.argv[i + 1], 0), int(sys.argv[i + 2], 0))
    arrs, orbs, lo = load()
    print("=== levels=%s 槽=%d lo=0x%x ===" % (orbs, len(arrs[0]), lo))
    for mode in ("bool", "float"):
        print("-- 模式 %s --" % mode)
        res = scan(arrs, orbs, lo, region=region, mode=mode)
        if res:
            import json
            p = os.path.join(HERE, "..", "models", "orb_slots_%s.json" % mode)
            json.dump(res, open(p, "w"), indent=1)
            print("  写入 %s（%d 条）" % (p, len(res)))
        else:
            print("  0 命中")


if __name__ == "__main__":
    main()
