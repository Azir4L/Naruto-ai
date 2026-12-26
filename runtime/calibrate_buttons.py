#!/usr/bin/env python
"""
calibrate_buttons.py —— 给每个技能按钮学一条「就绪 → 冷却」的判别阈值

之前的 buttons() 用的是写死的 grey>0.35 / yellow>0.03，实测 skill1 冷却时
grey 只有 0.30，根本没到阈值 —— 于是技能明明在 CD，状态却显示「可用」，
策略层就会对着 CD 中的键猛按，看起来像「很多技能没放出来」。

每个按钮的视觉差异很大（有的圆是角色头像、常驻灰雾 0.20；有的是纯色雷遁
圆、灰雾只有 0.06），一条全局阈值不可能同时适用。所以这里对每个按钮实测
一次「按下去之前」和「按下去之后」的特征分布，挑一条真正能分开的判据。

判据优先级：
  1. yellow  —— 冷却倒计时数字，一旦出现是最硬的信号（任何按钮都适用）
  2. sat_drop —— 饱和度的相对跌幅（相对该按钮自己的就绪基线）

  py calibrate_buttons.py                 # 标定 4 个按钮
  py calibrate_buttons.py --btn 1         # 只标定一技能
  py calibrate_buttons.py --out ../models/btn_calib.json
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from nrtnet import ActClient, CapClient
from nrt_obs import BTN, BTN_NAMES, StateExtractor

READY_WAIT = 16.0


def patch_feats(fr, ext, i, k_scale=46):
    """返回该按钮圆内的 (sat_mean, grey_ratio, yellow_ratio)"""
    cx, cy = BTN[i]
    x, y = cx * ext.sx, cy * ext.sy
    r = int(k_scale * min(ext.sx, ext.sy))
    x0, x1 = max(0, int(x - r)), min(fr.shape[1], int(x + r))
    y0, y1 = max(0, int(y - r)), min(fr.shape[0], int(y + r))
    Q = fr[y0:y1, x0:x1].astype(np.float32)
    if Q.size == 0:
        return 0.0, 0.0, 0.0
    qs = Q.max(axis=2) - Q.min(axis=2)
    ql = Q.mean(axis=2)
    r_, g_, b_ = Q[:, :, 0], Q[:, :, 1], Q[:, :, 2]
    return (float(qs.mean()),
            float(((qs < 45) & (ql > 55) & (ql < 150)).mean()),
            float(((r_ > 170) & (g_ > 140) & (b_ < 120)).mean()))


def grab(cap, ext, n):
    out = []
    for _ in range(n):
        try:
            ts, fr = cap.next_frame()
        except Exception:
            break
        out.append(patch_feats(fr, ext, 0) if False else fr)
    return out


def stats(vals):
    a = np.asarray(vals, dtype=np.float32)
    if a.size == 0:
        return {}
    return dict(mean=round(float(a.mean()), 4), min=round(float(a.min()), 4),
                max=round(float(a.max()), 4),
                p10=round(float(np.percentile(a, 10)), 4),
                p90=round(float(np.percentile(a, 90)), 4))


def calibrate_one(cap, ext, act, idx, hold_ms, pre_n=8, post_n=26):
    name = BTN_NAMES[idx]
    # 1) 等到该按钮就绪（用宽松判据：yellow 低且 grey 低）
    t0 = time.time()
    ready_frames = 0
    while time.time() - t0 < READY_WAIT:
        try:
            ts, fr = cap.next_frame()
        except Exception:
            break
        sat, grey, yel = patch_feats(fr, ext, idx)
        if yel < 0.02 and grey < 0.32:
            ready_frames += 1
            if ready_frames >= 4:
                break
        else:
            ready_frames = 0
    else:
        return None

    pre = []
    for _ in range(pre_n):
        try:
            ts, fr = cap.next_frame()
        except Exception:
            break
        pre.append(patch_feats(fr, ext, idx))

    t_send = time.time()
    act.send("combo %d %d" % (idx, hold_ms))
    send_ms = (time.time() - t_send) * 1000

    post = []
    for _ in range(post_n):
        try:
            ts, fr = cap.next_frame()
        except Exception:
            break
        post.append(patch_feats(fr, ext, idx))

    if not pre or not post:
        return None

    pre_sat = [p[0] for p in pre]
    pre_grey = [p[1] for p in pre]
    post_sat = [p[0] for p in post]
    post_grey = [p[1] for p in post]
    post_yel = [p[2] for p in post]

    sat_base = float(np.median(pre_sat))
    grey_base = float(np.median(pre_grey))
    sat_min = float(np.min(post_sat))
    grey_max = float(np.max(post_grey))
    yel_max = float(np.max(post_yel))

    ratio = round(sat_min / max(1e-6, sat_base), 3)
    # 判据：CD 时饱和度跌到就绪基线的多少比例以下
    sat_thresh = round(min(0.85, (ratio + 0.95) / 2.0), 3) if ratio < 0.95 else 0.72
    grey_thresh = round(max(grey_base + 0.05, min(0.42, grey_max * 0.75)), 3)

    row = dict(
        idx=idx, name=name, hold_ms=hold_ms, send_ms=round(send_ms, 1),
        sat_base=round(sat_base, 2), sat_min=round(sat_min, 2),
        sat_ratio=ratio, sat_thresh=sat_thresh,
        grey_base=round(grey_base, 3), grey_max=round(grey_max, 3),
        grey_thresh=grey_thresh,
        yellow_max=round(yel_max, 4),
        detected=bool(ratio < 0.85 or grey_max > grey_base + 0.06 or yel_max > 0.03),
        pre_sat=stats(pre_sat), post_sat=stats(post_sat),
        post_grey=stats(post_grey), post_yellow=stats(post_yel),
    )
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--btn", type=int, default=0, help="0=全部，1..4=指定按钮")
    ap.add_argument("--hold", type=int, default=60)
    ap.add_argument("--out", default=os.path.join(HERE, "..", "models", "btn_calib.json"))
    ap.add_argument("--act-port", type=int, default=9701)
    ap.add_argument("--cap-port", type=int, default=9702)
    args = ap.parse_args()

    act = ActClient(port=args.act_port)
    cap = CapClient(port=args.cap_port)
    w, h, _ = cap.read_header()
    ext = StateExtractor(w, h)
    print(f"stream {w}x{h}  scale=({ext.sx},{ext.sy})  hold={args.hold}ms")

    idxs = [1, 2, 3, 4] if args.btn == 0 else [args.btn]
    results = []
    for idx in idxs:
        r = calibrate_one(cap, ext, act, idx, args.hold)
        if r is None:
            print(f"  {BTN_NAMES[idx]:10s} 标定失败（等不到就绪）")
            continue
        results.append(r)
        print(f"  {r['name']:10s} sat {r['sat_base']:6.1f}→{r['sat_min']:6.1f} "
              f"(ratio {r['sat_ratio']:.3f}, thresh {r['sat_thresh']})  "
              f"grey {r['grey_base']:.3f}→{r['grey_max']:.3f} (thresh {r['grey_thresh']})  "
              f"yellow_max={r['yellow_max']:.3f}  "
              f"{'✓可判别' if r['detected'] else '✗不可判别'}")
        time.sleep(1.0)

    act.send("act1 8")
    act.close()
    cap.close()

    if results:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"stream": [w, h], "hold_ms": args.hold,
                       "buttons": {r["name"]: r for r in results}},
                      f, ensure_ascii=False, indent=2)
        print(f"\n写入 {args.out}")


if __name__ == "__main__":
    main()
