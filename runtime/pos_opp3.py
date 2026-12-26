"""找敌方实时坐标 —— 「大跳 + 落点贴身」双判据（不依赖任何 y/z 约定）。

为什么前面几版全灭：
    `pos_rebuild.scan_shell` 用 `|y-z| < 0.35` 当站立判据（我方约定），
    但这条对敌方无效；`pos_opp2` 用「变化 >0.05」当判据，被动画噪声淹没
    （单段实测 233069 个三元组在动）。

核心判据（几何、与坐标系无关，因为三维距离在旋转下不变）：
    S0 = 复位后快照，S1 = 召唤后快照
    ① `plain_dist(p0, p1) > 1.0`  —— 一次召唤是一次**瞬移**，不是动画
    ② `plain_dist(p1, self)  < 2.0` —— 落点贴身
    ③ 再召唤一次必须**再跳一次**且仍贴身
三条全过才是真敌人。

用法：
    py pos_opp3.py                     # 写 models/pos_field.json 的 opp_cur
    py pos_opp3.py --self 0x76e5a5df3660
    py pos_opp3.py --all               # 扫全部大段（默认只扫我方所在段）
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread            # noqa: E402
import pos_quat as PQ     # noqa: E402
import pos_rebuild as PR  # noqa: E402
import relaunch as R      # noqa: E402

MAXB = 256 * 1024
JUMP_MIN = 1.0      # 召唤时敌人至少跳这么远
NEAR = 2.0          # 落点距我方上限
BOX_X = 14.0
BOX_Y = 12.0
BOX_Z = 12.0
CAP = 400000        # 单段最多留这么多候选做后续判定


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
    return float(np.sqrt((float(p[0]) - float(q[0])) ** 2
                         + (float(p[1]) - float(q[1])) ** 2
                         + (float(p[2]) - float(q[2])) ** 2))


def summon(act):
    import panel as P
    R.tap(*P.OPEN, wait=0.8)
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.6)
    R.tap(*P.CLOSE, wait=0.8)


def find_in_seg(rd, lo, hi, self_a):
    print("[opp3] 段 0x%x (%.0f MB)" % (lo, (hi - lo) / 1048576))
    A = snap(rd, lo, hi)
    s0 = PR.r3(self_a)
    summon(None)
    B = snap(rd, lo, hi)
    s1 = PR.r3(self_a)
    n = min(A.size, B.size)
    a, b = A[:n], B[:n]
    print("[opp3] 我方 %s → %s" % (tuple(round(v, 3) for v in s0),
                                   tuple(round(v, 3) for v in s1)))

    with np.errstate(invalid="ignore", over="ignore"):
        d = np.abs(b - a)
        d = np.where(np.isfinite(d), d, 0.0)
        big = d > JUMP_MIN
        any3 = big[:-2] | big[1:-1] | big[2:]
    idx = np.nonzero(any3)[0]
    print("[opp3] 召唤跳变三元组 %d 个" % idx.size)
    if idx.size > CAP:
        idx = idx[:CAP]

    rows = []
    for i in idx:
        i = int(i)
        p0, p1 = a[i:i + 3], b[i:i + 3]
        if not (np.all(np.isfinite(p0)) and np.all(np.isfinite(p1))):
            continue
        if abs(p1[0]) > BOX_X or abs(p1[1]) > BOX_Y or abs(p1[2]) > BOX_Z:
            continue
        dn = dist3(p1, s1)
        if dn > NEAR:
            continue
        rows.append((dn, lo + i * 4, p0.copy(), p1.copy()))
    rows.sort(key=lambda r: r[0])
    print("[opp3] 大跳且落点贴身 %d 个（前 12）" % len(rows))
    for dn, ad, p0, p1 in rows[:12]:
        print("  0x%x  %s → %s  d(self)=%.3f"
              % (ad, tuple(round(float(v), 2) for v in p0),
                 tuple(round(float(v), 2) for v in p1), dn))
    return rows


def confirm(rows, self_a, act):
    """第 2 次召唤：必须再跳一次且仍贴身。"""
    if not rows:
        return 0
    cands = [r[1] for r in rows[:40]]
    q1 = {a: PR.r3(a) for a in cands}
    PR.move(act, 2, 1.5)
    PR.move(act, 4, 1.2)
    s = PR.r3(self_a)
    summon(None)
    s2 = PR.r3(self_a)
    print("\n[opp3] 第二次召唤（我方 %s）" % (tuple(round(v, 3) for v in s2),))
    print("  %-16s %8s %8s  %s" % ("addr", "再跳", "距我方", "裁决"))
    best = 0
    for a in cands:
        q2 = PR.r3(a)
        jump = dist3(q2, q1[a])
        near = dist3(q2, s2)
        ok = jump > JUMP_MIN and near < NEAR
        print("  0x%012x %8.3f %8.3f  %s" % (a, jump, near, "★敌人" if ok else "-"))
        if ok and not best:
            best = a
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self", dest="self_a", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--min-mb", type=int, default=8)
    a = ap.parse_args()

    cache = os.path.join(HERE, "..", "models", "pos_field.json")
    self_a = int(a.self_a, 16) if a.self_a else 0
    if not self_a:
        self_a = int(json.load(open(cache, encoding="utf-8"))["self_cur"], 16)
    print("[opp3] pid=%s self=0x%x" % (R.pid(), self_a))

    rd = nrtread.open_reader()
    act = PR.act_client()

    if a.all:
        segs = [s for s in PQ.big_segs(min_bytes=a.min_mb * 1024 * 1024, limit=60)
                if s[0] >= 0x1000000000]
    else:
        segs = []
        for s in PQ.big_segs(min_bytes=a.min_mb * 1024 * 1024, limit=60):
            if s[0] >= 0x1000000000 and s[0] <= self_a < s[1]:
                segs = [s]
                break
        if not segs:
            print("[opp3] 找不到我方所在段，改用 --all 语义")
            segs = [s for s in PQ.big_segs(min_bytes=a.min_mb * 1024 * 1024, limit=60)
                    if s[0] >= 0x1000000000]

    PR.press_reset()
    rows = []
    for lo, hi in segs:
        rows += find_in_seg(rd, lo, hi, self_a)
    rows.sort(key=lambda r: r[0])
    best = confirm(rows, self_a, act)
    if not best:
        print("[opp3] 无候选通过两次召唤")
        return 1
    print("[opp3] 选定敌方 0x%x = %s"
          % (best, tuple(round(v, 3) for v in PR.r3(best))))
    d = json.load(open(cache, encoding="utf-8"))
    d.update({"pid": int(R.pid()), "opp_cur": "0x%x" % best,
              "opp_pos": [round(float(v), 4) for v in PR.r3(best)]})
    json.dump(d, open(cache, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[opp3] 已写入 %s" % cache)
    return 0


if __name__ == "__main__":
    sys.exit(main())
