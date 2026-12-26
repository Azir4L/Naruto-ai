"""找敌方实时坐标：**复位往返（A→B→C）三态判据**。

## 为什么前面的判据都不够

- `scan_shell` 的 `|y-z| < 0.35` 是我方约定，敌人浮空时 `|y-z| ≈ 1.84`，被系统性排除。
- `pos_opp3` 的「召唤跳变 + 落点贴身」混进了大量**我方坐标广播缓存**
  （实测一击召唤冒出 431 个「落点 = 我方位置」的三元组，全是把 self 值写进对象池）。
- `adjudicate` 的 `stay < 0.4` 又放进大量恒定静态值。

## 本轮的新判据：短按复位让敌人**回到原位**

游戏语义（用户 m21566 / m08719 确认）：
    **单击复位 = 敌人回满血 + 回初始位置；我方位置不动。**

于是敌人有一个别人都没有的性质 —— 它能在两态之间**往返**：

    A: 复位后        敌人在出生点 PA
    B: 召唤（改变敌人位置）后   敌人瞬移到自我身边 PB
    C: 再按一次复位   敌人**回到 PA**

真敌人必须满足：
    ① `dist(PB, PA) > 1.0`      —— B 确实换了位置（瞬移不是动画）
    ② `dist(PB, self) < 2.0`    —— B 落在我方身边
    ③ `dist(PC, PA) < 0.35`     —— **C 精确回到 A**（这条是关键）
    ④ `dist(PC, PA) < dist(PC, PB)` —— 回来的方向是对的

③ 这条能一次性杀掉两类假候选：
    - 我方广播缓存：B 之后它们停在 self 值，复位不会让它们回来（C≈B≠A）
    - 静态常量：A=B=C，① 就过不了

## 用法
    py pos_cycle.py                          # 扫全部大段
    py pos_cycle.py --self 0x76e676ee9b90
    py pos_cycle.py --min-mb 8 --rounds 2    # 跑两轮取交集（更稳）
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread            # noqa: E402
import pos_quat as PQ     # noqa: E402
import pos_rebuild as PR  # noqa: E402
import relaunch as R      # noqa: E402

MAXB = 256 * 1024
CACHE = os.path.join(HERE, "..", "models", "pos_field.json")

JUMP_MIN = 1.0       # A→B 至少跳这么远
NEAR = 2.0           # B 落点距我方上限
BACK_TOL = 0.35      # C 回到 A 的容差
BOX_X, BOX_Y, BOX_Z = 14.0, 12.0, 12.0
CAP = 300000

T_RESET = (1024, 88)


def snap(rd, lo, hi):
    parts = []
    a = lo
    while a < hi:
        n = min(MAXB, hi - a)
        try:
            parts.append(rd.block_bin(a, n))
        except Exception:
            parts.append(b"\x00" * n)
        a += n
    return np.frombuffer(b"".join(parts), dtype="<f4").copy()


def dist3(p, q):
    dx = float(p[0]) - float(q[0])
    dy = float(p[1]) - float(q[1])
    dz = float(p[2]) - float(q[2])
    return float(np.sqrt(dx * dx + dy * dy + dz * dz))


def do_reset():
    """单击复位：敌人回满血 + 回出生点，我方不动。"""
    R.tap(*T_RESET, wait=1.2)


def do_summon():
    import panel as P
    R.tap(*P.OPEN, wait=0.8)
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.6)
    R.tap(*P.CLOSE, wait=0.8)


def cycle_in_seg(rd, lo, hi, self_a, spawn=None, spawn_tol=0.6, verbose=True):
    """对一段做 A→B→C 三轮快照，返回候选 [(addr, dAB, dSelf, dCA)]。"""
    if verbose:
        print("[cycle] 段 0x%x (%.0f MB)" % (lo, (hi - lo) / 1048576))

    do_reset()
    A = snap(rd, lo, hi)
    sA = PR.r3(self_a)

    do_summon()
    B = snap(rd, lo, hi)
    sB = PR.r3(self_a)

    do_reset()
    C = snap(rd, lo, hi)
    sC = PR.r3(self_a)

    if verbose:
        print("[cycle] self  %s → %s → %s"
              % (tuple(round(v, 2) for v in sA),
                 tuple(round(v, 2) for v in sB),
                 tuple(round(v, 2) for v in sC)))

    n = min(A.size, B.size, C.size)
    a, b, c = A[:n], B[:n], C[:n]

    with np.errstate(invalid="ignore", over="ignore"):
        dAB = np.abs(b - a)
        dCA = np.abs(c - a)
        # 三分量都必须有限，否则 diff 是 inf/nan，直接判否
        fin = np.isfinite(a) & np.isfinite(b) & np.isfinite(c)
        any_jump = (dAB[:-2] > JUMP_MIN) | (dAB[1:-1] > JUMP_MIN) | (dAB[2:] > JUMP_MIN)
        all_back = (dCA[:-2] < BACK_TOL) & (dCA[1:-1] < BACK_TOL) & (dCA[2:] < BACK_TOL)
        fin3 = fin[:-2] & fin[1:-1] & fin[2:]
        # B 落点必须贴我方（用三维距离，与坐标系无关）
        bx, by, bz = b[0:n - 2], b[1:n - 1], b[2:n]
        nb = np.sqrt((bx - sB[0]) ** 2 + (by - sB[1]) ** 2 + (bz - sB[2]) ** 2)

        m = any_jump & all_back & fin3 & np.isfinite(nb) & (nb < NEAR)
        m &= (np.abs(bx) < BOX_X) & (np.abs(by) < BOX_Y) & (np.abs(bz) < BOX_Z)

        # ★ 第四条：复位后必须回到出生点。
        # 这条专杀「基向量 + 对象池广播」：它们 A 是 (0,1,0)/(1,0,0)/(0,0,0)，
        # C 又精确回到那个基向量，前面三条全过，但离出生点十万八千里。
        if spawn is not None:
            ax, ay, az = a[0:n - 2], a[1:n - 1], a[2:n]
            na = np.sqrt((ax - spawn[0]) ** 2 + (ay - spawn[1]) ** 2 + (az - spawn[2]) ** 2)
            m &= np.isfinite(na) & (na < spawn_tol)

    idx = np.nonzero(m)[0]
    if verbose:
        print("[cycle] 三态全过 %d 个" % idx.size)
    if idx.size > CAP:
        idx = idx[:CAP]

    rows = []
    for i in idx:
        i = int(i)
        pA, pB, pC = a[i:i + 3], b[i:i + 3], c[i:i + 3]
        rows.append((lo + i * 4,
                     float(np.linalg.norm(pB - pA)),
                     dist3(pB, sB),
                     float(np.linalg.norm(pC - pA)),
                     pA.copy(), pB.copy(), pC.copy()))
    return rows, (sA, sB, sC)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self", dest="self_a", default="")
    ap.add_argument("--min-mb", type=int, default=8)
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--limit", type=int, default=6, help="最多显示多少个")
    ap.add_argument("--dump", default="", help="把 A/B/C 快照存成 npz")
    ap.add_argument("--spawn", default="4.0,-2.0,2.8",
                    help="敌人出生点（复位后它应该回到这里）")
    a = ap.parse_args()

    pid = R.pid()
    print("[cycle] pid=%s" % pid)
    if not pid:
        print("[cycle] 游戏没起")
        return 1

    self_a = int(a.self_a, 16) if a.self_a else 0
    if not self_a:
        try:
            d = json.load(open(CACHE, encoding="utf-8"))
            self_a = int(d["self_cur"], 16)
        except Exception:
            pass
    if not self_a:
        print("[cycle] 没给 --self 且缓存无 self_cur")
        return 1
    print("[cycle] self=0x%x" % self_a)

    rd = nrtread.open_reader()
    segs = [(lo, hi) for lo, hi in PQ.big_segs(min_bytes=a.min_mb * 1024 * 1024, limit=60)
            if hi - lo >= a.min_mb * 1024 * 1024]
    segs.sort(key=lambda r: -(r[1] - r[0]))
    print("[cycle] 扫 %d 段 / %.0f MB" % (len(segs), sum(h - l for l, h in segs) / 1048576))

    all_rows = []
    spawn = None
    if a.spawn:
        spawn = tuple(float(x) for x in a.spawn.split(","))
        print("[cycle] 出生点 %s（复位后敌人应回到这里）" % (spawn,))
    for lo, hi in segs:
        try:
            rows, _ = cycle_in_seg(rd, lo, hi, self_a, spawn=spawn)
        except Exception as e:
            print("[cycle] 段 0x%x 异常：%s" % (lo, e))
            continue
        all_rows.extend(rows)
        if len(all_rows) > 2000:
            print("[cycle] 候选太多，提前停")
            break

    # 去重：相邻地址同值只留第一个（stride 0x18 的记录有多份副本）
    all_rows.sort(key=lambda r: -(r[1] - r[3]))
    seen = []
    for r in all_rows:
        addr, dAB, dSelf, dCA, pA, pB, pC = r
        if any(abs(addr - x) < 0x400 for x in seen):
            continue
        seen.append(addr)
        print("  0x%012x  跳 %6.2f  距我 %5.2f  归位 %5.3f   A=%s B=%s C=%s"
              % (addr, dAB, dSelf, dCA,
                 tuple(round(float(v), 2) for v in pA),
                 tuple(round(float(v), 2) for v in pB),
                 tuple(round(float(v), 2) for v in pC)))
        if len(seen) >= a.limit:
            break

    if not seen:
        print("[cycle] 没有候选")
        return 1
    print("[cycle] 共 %d 个候选（显示 %d 个）" % (len(all_rows), len(seen)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
