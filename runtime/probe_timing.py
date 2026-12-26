#!/usr/bin/env python
"""
probe_timing.py —— 扫描技能点按的**时机窗口**

用户指出：「很多技能没放出来，其实是点按的时机不对」。所以这里不看
坐标，只看时序：同一个按钮，用不同的按住时长（hold）去点，观察

  ① 技能图标是否进入 CD（黄色倒计时出现）—— 最硬的「被游戏接受」信号
  ② 对手血条是否下降 —— 真的打到了

判定用**流式帧**（CapClient，6fps）而不是 adb 截图：截图一张要 1.5s，
会把前摇那一两百毫秒完全错过，而这恰恰是要测的东西。

  py probe_timing.py --btn 1                       # 只测一技能
  py probe_timing.py --holds 30,55,90,150,220      # 自定义按住时长
  py probe_timing.py --gap-scan 1                  # 改测「划」的间隔窗口
"""
import argparse
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from nrtnet import ActClient, CapClient
from nrt_obs import StateExtractor

BTN_NAMES = {1: "skill1", 2: "skill2", 3: "skill3"}


def read_frames(cap, ext, n, out, tag):
    """读 n 帧，记录按钮状态与血量"""
    for _ in range(n):
        try:
            ts, fr = cap.next_frame()
        except Exception:
            break
        st = ext.buttons(fr)
        hs, ho = ext.hp(fr)
        out.append(dict(tag=tag, ts=ts, btn=dict(st), hp_opp=ho, hp_self=hs))


def wait_ready(cap, ext, name, max_s=14.0):
    """等到该技能图标不再显示 CD"""
    t0 = time.time()
    while time.time() - t0 < max_s:
        try:
            ts, fr = cap.next_frame()
        except Exception:
            return False
        if ext.buttons(fr).get(name) == 0:
            return True
    return False


def run_hold_scan(cap, ext, act, btn, holds, frames_after=14):
    name = BTN_NAMES[btn]
    rows = []
    for hold in holds:
        if not wait_ready(cap, ext, name):
            print(f"  hold={hold:4d}ms  等待 CD 超时，跳过")
            continue
        # 记录点击前基准
        pre = []
        read_frames(cap, ext, 3, pre, "pre")
        hp0 = pre[-1]["hp_opp"] if pre else None

        t_send = time.time()
        act.send("combo %d %d" % (btn, hold))
        send_ms = (time.time() - t_send) * 1000

        post = []
        read_frames(cap, ext, frames_after, post, "post")

        cd_frames = sum(1 for f in post if f["btn"].get(name) == 1)
        cd_first = next((i for i, f in enumerate(post) if f["btn"].get(name) == 1), None)
        hps = [f["hp_opp"] for f in post if f["hp_opp"] is not None]
        dmg = None
        if hp0 is not None and hps:
            dmg = round(hp0 - min(hps), 4)
        rows.append(dict(hold=hold, send_ms=round(send_ms, 1), cd_frames=cd_frames,
                         cd_first=cd_first, dmg=dmg, n=len(post)))
        ok = cd_frames > 0
        print(f"  hold={hold:4d}ms  send={send_ms:5.1f}ms  "
              f"CD帧={cd_frames:2d}/{len(post)}  首次CD={cd_first}  dmg={dmg}  "
              f"{'✓被接受' if ok else '✗没反应'}")
        time.sleep(0.6)
    return rows


def run_gap_scan(cap, ext, act, a_name, b_name, a_idx, b_idx, gaps):
    """扫「划」的间隔：点 a → 等 gap → 点 b，看 b 是否进 CD"""
    rows = []
    for gap in gaps:
        # 等 a 和 b 都就绪
        if not wait_ready(cap, ext, a_name):
            print(f"  gap={gap}ms 等 {a_name} 超时")
            continue
        if not wait_ready(cap, ext, b_name):
            print(f"  gap={gap}ms 等 {b_name} 超时")
            continue
        pre = []
        read_frames(cap, ext, 3, pre, "pre")
        hp0 = pre[-1]["hp_opp"] if pre else None

        t_send = time.time()
        act.send("pair %d %d %d" % (a_idx, b_idx, gap))
        send_ms = (time.time() - t_send) * 1000

        post = []
        read_frames(cap, ext, 16, post, "post")
        a_cd = sum(1 for f in post if f["btn"].get(a_name) == 1)
        b_cd = sum(1 for f in post if f["btn"].get(b_name) == 1)
        hps = [f["hp_opp"] for f in post if f["hp_opp"] is not None]
        dmg = round(hp0 - min(hps), 4) if (hp0 is not None and hps) else None
        ok = a_cd > 0 and b_cd > 0
        print(f"  gap={gap:4d}ms  send={send_ms:5.1f}ms  "
              f"{a_name}CD={a_cd:2d} {b_name}CD={b_cd:2d}  dmg={dmg}  "
              f"{'✓两个都被接受' if ok else ('△只吃了起手' if a_cd else '✗没反应')}")
        rows.append(dict(gap=gap, a_cd=a_cd, b_cd=b_cd, dmg=dmg))
        time.sleep(0.8)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--btn", type=int, default=1, help="1/2/3 对应一/二/三技能")
    ap.add_argument("--holds", default="30,55,90,150,220")
    ap.add_argument("--gap-scan", type=int, default=0,
                    help="非0 时改测 pair 间隔，值是第二个按钮的索引")
    ap.add_argument("--gaps", default="60,90,120,160,210")
    ap.add_argument("--cap-port", type=int, default=9702)
    ap.add_argument("--act-port", type=int, default=9701)
    args = ap.parse_args()

    act = ActClient(port=args.act_port)
    cap = CapClient(port=args.cap_port)
    w, h, _ = cap.read_header()
    ext = StateExtractor(w, h)
    print(f"stream {w}x{h}")

    if args.gap_scan:
        b_idx = args.gap_scan
        a_name, b_name = BTN_NAMES[args.btn], BTN_NAMES[b_idx]
        gaps = [int(x) for x in args.gaps.split(",")]
        print(f"\n=== 间隔扫描 {a_name}({args.btn}) → {b_name}({b_idx}) ===")
        run_gap_scan(cap, ext, act, a_name, b_name, args.btn, b_idx, gaps)
    else:
        holds = [int(x) for x in args.holds.split(",")]
        print(f"\n=== 按住时长扫描 {BTN_NAMES[args.btn]}({args.btn}) ===")
        run_hold_scan(cap, ext, act, args.btn, holds)

    act.send("act1 8")
    act.close()
    cap.close()


if __name__ == "__main__":
    main()
