"""敌方坐标第六版：**先证明召唤成功，再取快照**，并且只用「我方坐标附近 ±N MB」的小窗口。

## 为什么前五版全灭

四次踩同一个坑：**没法证明召唤真的生效了**。
按钮偶发不响应（实测「try1 no change / try2 moved 16.67」），
而验证时又拿候选地址自己的变化当判据 —— 循环论证。
于是「候选没动」既可能是「它是假地址」也可能是「召唤根本没发生」。

## 本版的两个硬改进

1. **召唤是否成功，用敌人血量判**。
   召唤成功 = 敌人被拉到我身边 = `act1 10`（skill1）能打中 = 敌方血量下降。
   血量走 `htable.read_pair()`（已多次验证：`3105960 → 2753208`）。
   召唤后血量没降就重试，最多 3 次，3 次都失败就报错退出，不往数据库里塞脏快照。

2. **只用我方坐标 ±REGION_MB 的小窗口**，并且加上**记录结构签名**。
   我方记录实测布局（stride 0x18）：
       +0  f0  = 任意小标量
       +4  f1  == 0.0
       +8  x   ← 位置三元组起点
       +12 y
       +16 z
       +20 f5  == 0.0
   所以对位置起点索引 i 要求 `f[i-1] == 0.0` 且 `f[i+3] == 0.0`（精确相等）。
   这条能一次性干掉绝大多数基向量 / 四元数分量 / 累积位移缓冲。

## 判据

两态（顶 +x 墙召唤 / 顶 -x 墙召唤），候选必须同时满足：
- 两态都在场地内：`|x| < 9`、`|y| < 6.5`、`|z| < 6.5`
- 两态地面距离都 `< NEAR`
- 两态之间**跳变** `> JUMP`
- 记录结构签名通过
- 高度（迪达拉浮空）可选：`HEIGHT` 命中时额外加分，不强制

用法：
    py pos_opp6.py --dump
    py pos_opp6.py --analyze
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
import pos_rebuild as PR  # noqa: E402
import relaunch as R      # noqa: E402

MAXB = 256 * 1024
NPZ = os.path.join(HERE, "..", "models", "opp_pos6_raw.npz")
CACHE = os.path.join(HERE, "..", "models", "pos_field.json")

REGION_MB = 8
ARENA_X = 9.0
BOX_Y = 6.5
BOX_Z = 6.5
NEAR = 2.6
JUMP = 1.0
SQ2 = 1.41421356


def self_p(rd, s):
    return np.array(rd.read_f32([s, s + 4, s + 8]), dtype=np.float32)


def gd(a, b):
    return float(np.sqrt((a[0] - b[0]) ** 2 + ((a[1] + a[2] - b[1] - b[2]) / SQ2) ** 2))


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
    buf = b"".join(parts)
    if len(buf) % 4:
        buf = buf[:-(len(buf) % 4)]
    return np.frombuffer(buf, dtype="<f4").copy()


def hp_pair():
    import htable
    s, o, raw = htable.read_pair()
    return float(s), float(o), raw


def summon_ok(act, tries=4):
    """召唤 → 用 skill1 打中判定是否生效。返回 (ok, hp_before, hp_after)。

    为什么用血量判而不是坐标判：坐标判是循环论证 —— 候选没动既可能是假地址，
    也可能召唤压根没发生。血量掉了一定说明敌人确实被拉到我身边了。
    """
    import panel as P
    for k in range(tries):
        R.tap(*P.OPEN, wait=0.9)
        R.tap(*P.BTN_MOVE_ENEMY, wait=1.3)
        R.tap(*P.CLOSE, wait=0.8)
        time.sleep(0.4)
        hs0, ho0, _ = hp_pair()
        act.send("act1 10")
        time.sleep(1.15)
        hs1, ho1, _ = hp_pair()
        hit = ho1 < ho0 - 0.002
        print("[opp6] 召唤 try%d  hp_opp %.4f -> %.4f  %s" % (k + 1, ho0, ho1, "OK" if hit else "miss"))
        if hit:
            return True, ho0, ho1
    return False, 0.0, 0.0


def walk_to_wall(act, rd, s, side):
    d = 2 if side > 0 else 6
    last = None
    for _ in range(8):
        PR.move(act, d, 2.0)
        time.sleep(0.3)
        cur = self_p(rd, s)
        if last is not None and abs(cur[0] - last[0]) < 0.15:
            break
        last = cur
    return self_p(rd, s)


def collect(path):
    cache = json.load(open(CACHE, encoding="utf-8"))
    s = int(cache["self_cur"], 16)
    rd = nrtread.open_reader()
    act = PR.act_client()
    print("[opp6] self=0x%x  当前 %s" % (s, tuple(np.round(self_p(rd, s), 3))))

    def region():
        lo = (s & ~0xFFFFF) - REGION_MB * 1024 * 1024
        hi = (s & ~0xFFFFF) + REGION_MB * 1024 * 1024
        return max(lo, 0x1000), hi

    store = {}
    for tag, side in (("S0", +1), ("S1", -1)):
        sp = walk_to_wall(act, rd, s, side)
        print("[opp6] %s 到墙 self=%s" % (tag, tuple(np.round(sp, 2))))
        ok, h0, h1 = summon_ok(act)
        if not ok:
            print("[opp6] %s 三次召唤都没命中，放弃这一轮（不落脏数据）" % tag)
            return 1
        time.sleep(0.4)
        sp = self_p(rd, s)
        lo, hi = region()
        buf = snap(rd, lo, hi)
        store["%s" % tag] = buf
        store["%s_self" % tag] = sp
        print("[opp6] %s 快照 self=%s  %d floats  (%.0f MB)" % (tag, tuple(np.round(sp, 2)), buf.size, buf.nbytes / 1048576))
    store["lo"] = np.array([lo], dtype=np.uint64)
    store["hi"] = np.array([hi], dtype=np.uint64)
    np.savez_compressed(path, **store)
    print("[opp6] 落盘 %s (%.1f MB)" % (path, os.path.getsize(path) / 1048576))
    analyze(path)
    return 0


def analyze(path, limit=30):
    z = np.load(path)
    lo = int(z["lo"][0])
    A, B = z["S0"], z["S1"]
    sa, sb = z["S0_self"], z["S1_self"]
    n = min(A.size, B.size)
    i = np.arange(1, n - 3)
    with np.errstate(invalid="ignore", over="ignore"):
        p0 = np.stack([A[i], A[i + 1], A[i + 2]], 1)
        p1 = np.stack([B[i], B[i + 1], B[i + 2]], 1)
        fin = np.isfinite(p0).all(1) & np.isfinite(p1).all(1)
        struct = (A[i - 1] == 0.0) & (A[i + 3] == 0.0) & (B[i - 1] == 0.0) & (B[i + 3] == 0.0)
        inbox = ((np.abs(p0[:, 0]) < ARENA_X) & (np.abs(p0[:, 1]) < BOX_Y) & (np.abs(p0[:, 2]) < BOX_Z)
                 & (np.abs(p1[:, 0]) < ARENA_X) & (np.abs(p1[:, 1]) < BOX_Y) & (np.abs(p1[:, 2]) < BOX_Z))
        d0 = np.sqrt((p0[:, 0] - sa[0]) ** 2 + ((p0[:, 1] + p0[:, 2] - sa[1] - sa[2]) / SQ2) ** 2)
        d1 = np.sqrt((p1[:, 0] - sb[0]) ** 2 + ((p1[:, 1] + p1[:, 2] - sb[1] - sb[2]) / SQ2) ** 2)
        jump = np.sqrt(((p0 - p1) ** 2).sum(1))
        h0 = (p0[:, 1] - p0[:, 2]) / SQ2
        ok = fin & struct & inbox & (d0 < NEAR) & (d1 < NEAR) & (jump > JUMP)
    idx = np.nonzero(ok)[0]
    print("[opp6] 结构签名 %d / 窗内 %d；通过全部门 %d 个   (selfA=%s selfB=%s)"
          % (int(struct.sum()), int(n), idx.size, tuple(np.round(sa, 2)), tuple(np.round(sb, 2))))
    rows = []
    for k in idx:
        k = int(k)
        rows.append((lo + int(i[k]) * 4, float(jump[k]), float(d0[k]), float(d1[k]), float(h0[k]),
                     p0[k].copy(), p1[k].copy()))
    rows.sort(key=lambda r: (abs(r[4] - 1.3), -r[1]))
    for addr, jm, d0, d1, h, p0, p1 in rows[:limit]:
        print("  0x%012x 跳%5.2f 距我 %.2f/%.2f 高%+.2f  A=%s B=%s"
              % (addr, jm, d0, d1, h, tuple(np.round(p0, 2)), tuple(np.round(p1, 2))))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--analyze", action="store_true")
    ap.add_argument("--limit", type=int, default=30)
    a = ap.parse_args()
    if a.dump:
        return collect(NPZ)
    if os.path.exists(NPZ):
        analyze(NPZ, a.limit)
    else:
        print("[opp6] 没有 %s，先 --dump" % NPZ)
    return 0


if __name__ == "__main__":
    sys.exit(main())
