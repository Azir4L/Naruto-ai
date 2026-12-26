"""找敌方坐标：把「召唤前/后」两态快照**落盘**，离线筛。

## 为什么换到离线

`pos_opp3` / `pos_cycle` 每调一次门限就要重扫一遍 1.8 GB（4~6 分钟）。
本脚本只做一 pass：把主段的 A（复位后）与 B（召唤后）存成 npz，
之后所有门限实验都在本地做，设备时间只花一次。

## 判据（全部与坐标系约定无关）

    ① `|pB − self| < NEAR(2.0)`        召唤是把我方对手拉到我身边
    ② `|pB − pA| > JUMP(1.0)`         瞬移，不是动画
    ③ `pA` 必须是**场内合法位置**：|x|≤8.2、|y|,|z|≤6、**不是零向量、不是单位基向量**
       —— 这一条专杀「对象池把 self 坐标广播进来」的假候选：
          它们的 pA 恒为 (0,0,0)/(1,0,0)/(0,1,0)
    ④ `pB` 三分量有限且在场内

## 用法
    py pos_enemy2.py --self 0x76e676ee9b90 --dump
    py pos_enemy2.py --analyze            # 只做本地分析，不碰设备

筛选逻辑放在 `analyze()`，npz 字段 `A/B/lo/hi/self_a/selfB`。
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
NPZ = os.path.join(HERE, "..", "models", "opp_cycle_raw.npz")

JUMP = 1.0
NEAR = 2.0
STAY_TOL = 0.35       # 召唤后走开，敌人不能跟着动
BOX_X, BOX_Y, BOX_Z = 8.2, 6.0, 6.0
MIN_NORM = 1.5        # pA 与原点距离下限（杀零向量）
MAX_NORM = 13.0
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


def do_reset():
    R.tap(*T_RESET, wait=1.2)


def do_summon():
    import panel as P
    R.tap(*P.OPEN, wait=0.8)
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.6)
    R.tap(*P.CLOSE, wait=0.8)


# ------------------------------------------------------------------ 采集

def collect(self_a, segs, path):
    rd = nrtread.open_reader()
    act = PR.act_client()
    store = {}
    for k, (lo, hi) in enumerate(segs):
        print("[en2] 段 %d/%d 0x%x (%.0f MB)" % (k + 1, len(segs), lo, (hi - lo) / 1048576))
        # ★ 三态采集。前两版都栽在同一个坑上：
        #   A 与 B 只差「召唤」一次动作，但引擎里有一大堆**我方坐标广播缓存**
        #   （把 self 的 xyz 抄进对象池），它们也跟着变，于是「跳变 + 贴身」
        #   两个条件被它们占满（实测 A=(7.59,-2.68,-2.68) B=(-7.71,-2.68,-2.68)，
        #   全部是 self 前后两个位置）。
        #
        #   真敌人与广播值的区别只有一个：**召唤之后它就不再跟着我走**。
        #   所以第三步必须「走开再拍一张」：
        #       A: 先拉开距离（敌人留在原处）
        #       B: 召唤 —— 敌人瞬移到身边
        #       C: 走开 3 s —— 敌人留在 B 的位置不动，广播值跟着我变
        #
        #   判据：|pB−selfB| ∈ (0.6, 2.0)（贴身但不重合）
        #         |pC−pB| < 0.35（不跟着走）
        #         |pC−selfC| > 2.5（确实被落下了）
        cur = PR.r3(self_a)
        d1 = 2 if cur[0] < 0 else 6      # 2=D(+x) / 6=A(-x)
        PR.move(act, d1, 4.0)
        time.sleep(0.4)
        A = snap(rd, lo, hi)
        sA = PR.r3(self_a)

        do_summon()
        B = snap(rd, lo, hi)
        sB = PR.r3(self_a)

        PR.move(act, 6 if d1 == 2 else 2, 4.0)   # 反向走开
        time.sleep(0.5)
        C = snap(rd, lo, hi)
        sC = PR.r3(self_a)

        store["A%d" % k] = A
        store["B%d" % k] = B
        store["C%d" % k] = C
        store["lo%d" % k] = np.array([lo], dtype=np.uint64)
        store["selfA%d" % k] = np.array(sA, dtype=np.float32)
        store["selfB%d" % k] = np.array(sB, dtype=np.float32)
        store["selfC%d" % k] = np.array(sC, dtype=np.float32)
        print("[en2]   self %s → %s → %s"
              % (tuple(round(v, 2) for v in sA),
                 tuple(round(v, 2) for v in sB),
                 tuple(round(v, 2) for v in sC)))
    store["n"] = np.array([len(segs)], dtype=np.int32)
    np.savez_compressed(path, **store)
    print("[en2] 落盘 %s (%.1f MB)" % (path, os.path.getsize(path) / 1048576))


# ------------------------------------------------------------------ 分析

def analyze(path, limit=15, dump_p0=False):
    z = np.load(path)
    n = int(z["n"][0])
    rows = []
    for k in range(n):
        lo = int(z["lo%d" % k][0])
        a = z["A%d" % k]
        b = z["B%d" % k]
        if "C%d" % k not in z.files:
            continue
        c = z["C%d" % k]
        sA = z["selfA%d" % k]
        sB = z["selfB%d" % k]
        sC = z["selfC%d" % k]
        m = min(a.size, b.size, c.size)
        a, b, c = a[:m], b[:m], c[:m]

        with np.errstate(invalid="ignore", over="ignore"):
            ax, ay, az = a[0:m - 2], a[1:m - 1], a[2:m]
            bx, by, bz = b[0:m - 2], b[1:m - 1], b[2:m]
            cx, cy, cz = c[0:m - 2], c[1:m - 1], c[2:m]
            fin = (np.isfinite(ax) & np.isfinite(ay) & np.isfinite(az)
                   & np.isfinite(bx) & np.isfinite(by) & np.isfinite(bz)
                   & np.isfinite(cx) & np.isfinite(cy) & np.isfinite(cz))

            dAself = np.sqrt((ax - sA[0]) ** 2 + (ay - sA[1]) ** 2 + (az - sA[2]) ** 2)
            dBself = np.sqrt((bx - sB[0]) ** 2 + (by - sB[1]) ** 2 + (bz - sB[2]) ** 2)
            dBC = np.sqrt((cx - bx) ** 2 + (cy - by) ** 2 + (cz - bz) ** 2)
            dCself = np.sqrt((cx - sC[0]) ** 2 + (cy - sC[1]) ** 2 + (cz - sC[2]) ** 2)

            ok = fin
            # ★ A 态必须远离我方：collect 里先走了 4 s 拉开，
            #   真敌人这时被落在原地；A=B=C 的静态锚点过不了这条。
            ok &= np.isfinite(dAself) & (dAself > 3.0)
            ok &= np.isfinite(dBself) & (dBself > 0.6) & (dBself < NEAR)
            ok &= np.isfinite(dBC) & (dBC < STAY_TOL)          # 不跟着走
            ok &= np.isfinite(dCself) & (dCself > 2.5)         # 确实被落下了
            ok &= (np.abs(bx) < BOX_X) & (np.abs(by) < BOX_Y) & (np.abs(bz) < BOX_Z)
            ok &= (np.abs(cx) < BOX_X) & (np.abs(cy) < BOX_Y) & (np.abs(cz) < BOX_Z)

        idx = np.nonzero(ok)[0]
        for i in idx:
            i = int(i)
            rows.append((lo + i * 4, float(dBC[i]), float(dBself[i]),
                         a[i:i + 3].copy(), b[i:i + 3].copy(), c[i:i + 3].copy()))

    print("[en2] 通过三态门 %d 个" % len(rows))
    rows.sort(key=lambda r: r[1])
    for addr, dBC, dBs, pA, pB, pC in rows[:limit]:
        print("  0x%012x  留 %5.3f  距我 %5.2f   A=%s  B=%s  C=%s"
              % (addr, dBC, dBs,
                 tuple(round(float(v), 2) for v in pA),
                 tuple(round(float(v), 2) for v in pB),
                 tuple(round(float(v), 2) for v in pC)))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self", dest="self_a", default="")
    ap.add_argument("--dump", action="store_true", help="采集并落盘")
    ap.add_argument("--analyze", action="store_true", help="只做本地分析")
    ap.add_argument("--min-mb", type=int, default=40, help="只扫 >= 这个大小的段")
    ap.add_argument("--limit", type=int, default=15)
    a = ap.parse_args()

    if a.dump:
        pid = R.pid()
        print("[en2] pid=%s" % pid)
        if not pid:
            return 1
        self_a = int(a.self_a, 16) if a.self_a else int(
            json.load(open(CACHE, encoding="utf-8"))["self_cur"], 16)
        print("[en2] self=0x%x" % self_a)
        segs = [(lo, hi) for lo, hi in PQ.big_segs(min_bytes=a.min_mb * 1024 * 1024, limit=60)
                if hi - lo >= a.min_mb * 1024 * 1024]
        segs.sort(key=lambda r: -(r[1] - r[0]))
        print("[en2] 扫 %d 段" % len(segs))
        collect(self_a, segs, NPZ)

    if a.analyze or not a.dump:
        if not os.path.exists(NPZ):
            print("[en2] 没有 %s，先跑 --dump" % NPZ)
            return 1
        analyze(NPZ, limit=a.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
