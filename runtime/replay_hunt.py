"""决定性实验：回放播放中，游戏里到底有没有活的 Fighter 对象？

不猜、不靠旧地址。判据用的是训练场里反复复现过的 **HealthBar 结构指纹**：
    base+0x0F8 = 124238
    base+0x100 = 256
    base+0x198 = 1
以及 hp 合法性：cur/max 都是 [1e5, 4e6] 的整数，且 0 < cur <= max。

流程（单进程、独占 nrtread）：
  1) 导航到「精彩战报」并点第 N 条「观看」
  2) 轮询屏幕 motion 直到 > 5（真正开始播放），最多等 60 s
  3) 立即扫全内存找指纹，再读 hp 验证
  4) 打印结论

用法：
  py -u replay_hunt.py --row 2            # 自动导航
  py -u replay_hunt.py --go               # 已在播放，直接扫
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# 2560×1440 实测坐标（缩略图 960×540 × 2.667）
TAB_BATTLE = (227, 853)
TAB_HILITE = (280, 867)
WATCH_X = 2200
ROW_Y = [395, 632, 867, 1099]

FP = ((0x0F8, 124238), (0x100, 256), (0x198, 1))


def screen(R, np):
    a = R.grab()
    time.sleep(0.25)
    b = R.grab()
    return (round(float(np.abs(a.astype(np.float32) - b.astype(np.float32)).mean()), 2),
            round(float(a[864:1080, 896:1664].std()), 1))


def wait_play(R, np, timeout=60.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        m, s = screen(R, np)
        print("   [wait] motion=%-6s std=%-5s %s" % (m, s, "PLAY" if (m > 5 or s > 55) else "idle"))
        if m > 5:
            return True, m, s
        time.sleep(1.5)
    return False, 0, 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--row", type=int, default=-1)
    ap.add_argument("--go", action="store_true")
    ap.add_argument("--mb", type=float, default=8.0)
    ap.add_argument("--chunk", type=int, default=256 * 1024)
    a = ap.parse_args()

    import numpy as np
    import relaunch as R
    import nrtread as NR
    import proto_find as PD

    if a.row >= 0:
        print("[nav] 战报 → 精彩战报 → 第 %d 条观看" % a.row)
        R.tap(*TAB_BATTLE)
        time.sleep(2.5)
        R.tap(*TAB_HILITE)
        time.sleep(2.5)
        R.tap(WATCH_X, ROW_Y[a.row])
        time.sleep(4.0)
        ok, m, s = wait_play(R, np)
        print("[nav] 播放中 = %s（motion=%s std=%s）" % (ok, m, s))
        if not ok:
            print("[nav] 没进入播放，扫描无意义，退出")
            return

    NR.reset_reader()
    rd = NR.Reader()
    pid = rd.pid()
    segs = PD.segs(min_mb=a.mb)
    total = sum(hi - lo for lo, hi in segs) / 1048576.0
    print("[hunt] pid=%s  段 %d 个 / %.1f MB" % (pid, len(segs), total))

    hits = []
    t0 = time.time()
    for lo, hi in segs:
        buf = bytearray()
        p = lo
        while p < hi:
            n = min(a.chunk, hi - p)
            try:
                buf += rd.block_bin(p, n)
            except Exception:
                break
            p += n
        if len(buf) < 0x400:
            continue
        # 找 int32 等于 124238 的位置，再验证另外两个指纹
        needle = (124238).to_bytes(4, "little")
        i = 0
        while True:
            j = buf.find(needle, i)
            if j < 0:
                break
            base = j - 0x0F8
            if 0 <= base and base + 0x1A0 < len(buf):
                if (int.from_bytes(buf[base + 0x100:base + 0x104], "little") == 256
                        and int.from_bytes(buf[base + 0x198:base + 0x19C], "little") == 1):
                    hits.append(lo + base)
            i = j + 1
    print("[hunt] 扫描 %.1fs，指纹命中 %d 个" % (time.time() - t0, len(hits)))

    good = []
    for base in hits[:40]:
        try:
            cur, mx = rd.read_i32([base + 0x18, base + 0x20])
        except Exception:
            continue
        okr = (100000 <= mx <= 4000000) and (0 < cur <= mx)
        print("   0x%-14x cur=%-9d max=%-9d %s" % (base, cur, mx, "★活" if okr else ""))
        if okr:
            good.append((base, cur, mx))

    print("\n[hunt] 结论：%s"
          % ("★ 回放里有 %d 个活 Fighter 对象" % len(good) if good
             else "回放里没有活 Fighter 对象（指纹命中 %d 个，hp 全部不合法）" % len(hits)))
    if not good:
        print("       → 录像路线必须靠离线解 f1，不能靠回放时读内存。")


if __name__ == "__main__":
    main()
