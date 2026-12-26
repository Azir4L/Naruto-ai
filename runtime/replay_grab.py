"""批量抓取精彩战报（.pvp 文件），全程不看图。

流程（每条）：
  1. 确认在精彩战报列表页（用 CacheRecord 目录的 mtime 变化做验证，不靠截图）
  2. tap 第 i 行「观看」
  3. 轮询 CacheRecord 目录，直到出现新 .pvp（最长 --wait 秒）
  4. base64 -w0 拉回本地 .cap/replays/
  5. tap 屏幕中央返回 → 等 2 s → 回到战报页
  6. 列表到底了就往下滚，滚不动就停

用法：
  py -u replay_grab.py --rows 4 --wait 25
  py -u replay_grab.py --rows 4 --wait 25 --start 0
"""
import argparse
import base64
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import relaunch as R                       # noqa: E402

CACHE = "/sdcard/Android/data/com.tencent.KiHan/files/CacheRecord"
OUT = os.path.join(HERE, "..", ".cap", "replays")
WATCH_X = 2221                              # 「观看」按钮 x（2560 基）
ROW_Y = [355, 511, 667, 823]                # 4 行
BACK_TAP = (1280, 700)                      # 回放中点一下屏幕


def sh(cmd):
    o = R.su(cmd)
    return (o.stdout or "").strip()


def list_pvp():
    txt = sh("ls -1 '%s' 2>/dev/null" % CACHE)
    return [x for x in txt.split() if x.endswith(".pvp")]


def pull(name):
    src = "%s/%s" % (CACHE, name)
    o = R.su("base64 -w0 '%s'" % src)
    raw = (o.stdout or "").strip()
    if not raw:
        return None
    try:
        d = base64.b64decode(raw)
    except Exception:
        return None
    os.makedirs(OUT, exist_ok=True)
    # 文件名太长，取末尾的日期+对局ID
    parts = name.split("_")
    short = "_".join(parts[-4:]) if len(parts) >= 4 else name
    dst = os.path.join(OUT, short)
    with open(dst, "wb") as f:
        f.write(d)
    return dst, len(d)


def watch_row(i, wait):
    """点第 i 行观看，等新 pvp 落盘，拉回。返回本地路径或 None。"""
    before = set(list_pvp())
    y = ROW_Y[i]
    R.tap(WATCH_X, y)
    print("  tap 观看 (2221,%d)" % y)

    t0 = time.time()
    while time.time() - t0 < wait:
        time.sleep(2.0)
        now = set(list_pvp())
        new = now - before
        if new:
            nm = sorted(new)[0]
            print("  ★ 新文件 %s（%.0fs）" % (nm, time.time() - t0))
            r = pull(nm)
            if r:
                print("  已存 %s  %d B" % (r[0], r[1]))
                return r[0]
            print("  拉取失败")
            return None
    print("  超时 %.0fs 未出现新 pvp" % wait)
    return None


def back_to_list():
    """回放中点一下屏幕 → 应该回到段位赛/战报页。"""
    R.tap(*BACK_TAP)
    time.sleep(2.0)
    R.tap(*BACK_TAP)
    time.sleep(1.5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=4)
    ap.add_argument("--wait", type=float, default=30.0)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--gap", type=float, default=3.0)
    a = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    have = list_pvp()
    print("[grab] 设备上已有 %d 个 pvp" % len(have))

    got = []
    for i in range(a.start, min(a.rows, len(ROW_Y))):
        print("\n[grab] 第 %d 行（y=%d）" % (i, ROW_Y[i]))
        p = watch_row(i, a.wait)
        if p:
            got.append(p)
        back_to_list()
        time.sleep(a.gap)

    print("\n[grab] 本轮拿到 %d 个:" % len(got))
    for p in got:
        print("   ", p)


if __name__ == "__main__":
    main()
