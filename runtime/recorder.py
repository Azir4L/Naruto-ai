#!/usr/bin/env python
"""
recorder.py —— 录制示范数据（画面 + 动作 + 状态）

用法（PC 侧，连 MuMu）：
  py recorder.py --out data/demos/demo01.npz --fps 4
  # 然后在模拟器里手动打一场；按 Ctrl+C 结束

每帧只抓一次屏，同时产出：
  frame    160x90x3  下采样画面（训练输入，与 nrtcap 同规格）
  numeric  32         nrt_state 提取的数值特征
  action   0..14     该帧的动作

键盘操作（需要 msvcrt，Windows）：
  W E D C S Z A Q  摇杆 8 向     空格 静止
  J 普攻  K 技能1  L 技能2  I 技能3  U 替身  O 备用
"""
import argparse
import io
import json
import os
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))

ADB = os.environ.get("NRT_ADB", r"D:/MuMu Player 12/shell/adb.exe")
DEV = os.environ.get("NRT_DEV", "127.0.0.1:16416")

KEYMAP = {
    "w": 0, "e": 1, "d": 2, "c": 3, "s": 4, "z": 5, "a": 6, "q": 7,
    " ": 8,
    "j": 9, "k": 10, "l": 11, "i": 12, "u": 13, "o": 14,
}


def adb(*args, timeout=15):
    return subprocess.run([ADB, "-s", DEV] + list(args),
                          capture_output=True, timeout=timeout)


def send(cmd):
    adb("shell", "su -c '/data/local/tmp/nrtctl \"%s\"'" % cmd)


def grab_full():
    """抓一张原始 PNG，返回 PIL.Image 或 None"""
    from PIL import Image
    r = adb("exec-out", "screencap -p", timeout=15)
    if r.returncode != 0 or len(r.stdout) < 1000:
        return None
    try:
        return Image.open(io.BytesIO(r.stdout)).convert("RGB")
    except Exception:
        return None


def numeric_of(img_full, tmp_path):
    """从原图提取 32 维数值特征"""
    from nrt_state import extract
    try:
        img_full.save(tmp_path)
        d = extract(tmp_path)
    except Exception:
        return np.zeros(32, np.float32)

    v = [
        d.get("hp_self") or 0.0,
        d.get("hp_opp") or 0.0,
        d.get("chakra_self") or 0.0,
        (d.get("chakra_opp") or 0) / 4.0,
    ]
    v += [1.0 if d["btn_cd"].get(k) == 0 else 0.0
          for k in ("attack", "skill1", "skill2", "skill3", "substitute")]
    sp = d.get("self_pos") or [0.5, 0.9]
    op_ = d.get("opp_pos") or [0.5, 0.9]
    v += [sp[0], sp[1], op_[0], op_[1],
          d.get("dist") or 0.0,
          (d.get("facing") or 0) * 0.5 + 0.5]
    v += [0.0] * (32 - len(v))
    return np.array(v[:32], dtype=np.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/demos/demo01.npz")
    ap.add_argument("--fps", type=float, default=4.0)
    ap.add_argument("--keyboard", action="store_true", help="用键盘实时操作")
    args = ap.parse_args()

    outdir = os.path.dirname(args.out) or "."
    os.makedirs(outdir, exist_ok=True)
    tmp_png = os.path.join(outdir, "_rec_tmp.png")

    frames, actions, numerics = [], [], []
    cur = 8
    hop = 1.0 / args.fps

    print("录制中…  Ctrl+C 结束")
    print("WASD 8向 / 空格静止 / J普攻 K技1 L技2 I技3 U替身 O备用")
    t0 = time.time()

    try:
        while True:
            tick = time.time()

            if args.keyboard:
                import msvcrt
                while msvcrt.kbhit():
                    ch = msvcrt.getwch().lower()
                    if ch in KEYMAP:
                        cur = KEYMAP[ch]
                        send("act1 %d" % cur)
                        print(f"  → 动作 {cur}")

            im = grab_full()
            if im is None:
                time.sleep(0.05)
                continue

            small = np.array(im.resize((160, 90), __import__("PIL").Image.BILINEAR),
                             dtype=np.uint8)
            num = numeric_of(im, tmp_png)

            frames.append(small)
            actions.append(cur)
            numerics.append(num)

            if len(frames) % 25 == 0:
                el = time.time() - t0
                print(f"  {len(frames)} 帧  {len(frames)/el:.2f} fps  "
                      f"hp_opp={num[1]:.3f}  chakra={num[2]:.2f}")

            dt = hop - (time.time() - tick)
            if dt > 0:
                time.sleep(dt)
    except KeyboardInterrupt:
        pass

    if not frames:
        print("没录到帧")
        return

    np.savez_compressed(
        args.out,
        frames=np.stack(frames),
        actions=np.array(actions, np.int16),
        numeric=np.stack(numerics),
        meta=json.dumps({"fps": args.fps, "n": len(frames)}),
    )
    if os.path.exists(tmp_png):
        os.remove(tmp_png)
    print(f"saved {args.out}  frames={len(frames)}")
    cnt = np.bincount(np.array(actions), minlength=15)
    print("动作分布:", {i: int(c) for i, c in enumerate(cnt) if c})


if __name__ == "__main__":
    main()
