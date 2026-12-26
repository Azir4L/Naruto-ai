"""
keymap_probe.py —— 自动推断 MuMu 的按键映射（哪个键 = 哪个按钮）

为什么需要它
------------
MuMu 把键盘按键翻成 guest 里的触摸事件，键位方案存在
`vms/MuMuPlayer-15.0-1/data/appData/keymapSchemes/` 下，但那只是「方案时间戳」
（`com.tencent.KiHan_scheme_times.json` 里只有 scheme 名字和 switched 时间），
真正的键位数据在 nemu-keymapmanager.dll 的私有格式里，guest 侧也 grep 不到。
硬啃那个格式不值得 —— 有更简单的办法：**按键会让对应按钮亮起来**。

原理
----
用户按一下键，MuMu 就在按钮位置生成一次触摸。游戏会对该按钮做按下动画
（变亮/缩放/描边），所以只要比较「按键前后」按钮区域的像素变化，变化最大的
那个按钮就是这个键的功能。

这比读取配置文件可靠得多，因为它测的是**实际效果**而不是理论配置；而且用户
改了键位也不需要重新配置。

用法
----
    py keymap_probe.py                 # 逐个提示，按一下键
    py keymap_probe.py --auto          # 不提示顺序，随便按，自动归类
    py keymap_probe.py --seconds 40    # 自动模式录多少秒

结果写到 `../models/keymap.json`：
    {"J": 9, "K": 10, ...}   名字 → 动作索引

注意
----
* 必须在**训练场或对战里**跑（按钮要处于可见状态）。主城/菜单里按钮不存在。
* 训练场左上角的设置面板必须**收起**，否则按键被面板层吃掉。
* 一次只按一个键，按住约 120ms 再松，别连按。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mumu_win as MW
import nrt_actions as A
try:
    from .nrtvideo import VideoStream
except ImportError:
    from nrtvideo import VideoStream

# 按钮区域（游戏逻辑坐标 2560x1440），半径取按钮外径的 1.15 倍做采样窗
BTN_GAME = {
    "attack":     (2340, 1200, 125),
    "skill1":     (2115, 1285, 110),
    "skill2":     (2013, 1070, 100),
    "skill3":     (2285,  900, 105),
    "substitute": (1682, 1255,  75),
    "summon":     (2400,  344,  90),
    "scroll":     (2407,  600,  90),
}
BTN_ACTION = {
    "attack": A.ATTACK, "skill1": A.SKILL1, "skill2": A.SKILL2,
    "skill3": A.SKILL3, "substitute": A.SUB,
    "summon": A.SUMMON, "scroll": A.SCROLL,
}
# 摇杆区域（拖动时角色方向变化，靠按下的位置判方向，不靠亮起）
STICK_C = (400, 1120)
STICK_R = 150


def log(m):
    print(m, flush=True)


def crop_norm(fr, lx, ly, r):
    """按游戏逻辑坐标裁一块（自动按帧分辨率缩放）"""
    h, w = fr.shape[:2]
    sx, sy = w / 2560.0, h / 1440.0
    cx, cy = int(lx * sx), int(ly * sy)
    rr = max(6, int(r * min(sx, sy)))
    x0, x1 = max(0, cx - rr), min(w, cx + rr)
    y0, y1 = max(0, cy - rr), min(h, cy + rr)
    if x1 <= x0 or y1 <= y0:
        return None
    return fr[y0:y1, x0:x1].astype(np.int16)


def btn_delta(a, b):
    """两帧里所有按钮区域的变化量 {name: mean_abs_diff}"""
    out = {}
    for name, (lx, ly, r) in BTN_GAME.items():
        ca = crop_norm(a, lx, ly, r)
        cb = crop_norm(b, lx, ly, r)
        if ca is None or cb is None or ca.shape != cb.shape:
            continue
        out[name] = float(np.abs(cb - ca).mean())
    return out


class Probe:
    def __init__(self, size="1280x720", fps=30):
        w, h = (int(x) for x in size.lower().split("x"))
        self.cap = VideoStream(w=w, h=h, fps=fps, time_limit=600).start()
        self.hwnd = MW.find_device_window()
        self.fps = fps

    def frame(self):
        return self.cap.next_frame()[1]

    def collect(self, keys, seconds, label=""):
        """
        监听 keys 里的任意键，按下时抓前后帧并算按钮变化。
        返回 {key_name: {btn: delta}}（同一键多次按取中位数，抗单次动画干扰）
        """
        codes = {c for c in range(0x08, 0xFF) if c not in (1, 2, 4)}
        prev = set()
        acc = {}
        t0 = time.time()
        if label:
            log(label)
        while time.time() - t0 < seconds:
            if not MW.is_foreground(self.hwnd):
                prev = set()
                time.sleep(0.01)
                continue
            cur = MW.scan_keys(codes)
            down = cur - prev
            prev = cur
            if not down:
                time.sleep(0.004)
                continue
            for vk in down:
                name = MW.vk_name(vk)
                if keys and name not in keys:
                    continue
                before = self.frame()
                time.sleep(0.09)          # 等游戏把按下动画画出来
                after = self.frame()
                d = btn_delta(before, after)
                acc.setdefault(name, []).append(d)
                top = sorted(d.items(), key=lambda kv: -kv[1])[:2]
                log("  按下 %-6s → %s" % (name, " | ".join("%s %.1f" % t for t in top)))
            time.sleep(0.03)
        return acc

    def close(self):
        self.cap.close()


def summarize(acc, min_delta=2.0):
    """把多次采样合成一张 {key: action} 表"""
    out, detail = {}, {}
    for key, runs in acc.items():
        names = set()
        for d in runs:
            for n in d:
                names.add(n)
        med = {}
        for n in names:
            vals = [d[n] for d in runs if n in d]
            if vals:
                med[n] = float(np.median(vals))
        if not med:
            continue
        top = max(med, key=med.get)
        detail[key] = med
        if med[top] >= min_delta:
            out[key] = BTN_ACTION[top]
            out[key + "@btn"] = top
    return out, detail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=40)
    ap.add_argument("--size", default="1280x720")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--out", default="../models/keymap.json")
    ap.add_argument("--keys", default="", help="只认这些键，逗号分隔，如 J,K,L")
    ap.add_argument("--min-delta", type=float, default=2.0)
    args = ap.parse_args()

    hwnd = MW.find_device_window()
    if not hwnd:
        log("找不到 MuMu 设备窗口")
        return 1
    MW.focus(hwnd)
    time.sleep(0.3)

    keys = set(k.strip() for k in args.keys.split(",") if k.strip())
    p = Probe(args.size, args.fps)
    log("请进到训练场/对战（按钮可见），收起左上设置面板。")
    log("现在开始按你的技能键，一次一个，每个键按 2~3 次。%.0f 秒后结束。" % args.seconds)
    log("（想中途结束就按 Ctrl+C）")
    try:
        acc = p.collect(keys, args.seconds)
    except KeyboardInterrupt:
        acc = getattr(p, "_acc", {})
    finally:
        p.close()

    table, detail = summarize(acc, args.min_delta)
    if not table:
        log("没测到有效按键。检查：① 是否在训练场 ② 面板是否收起 ③ 是否按了键")
        return 1

    log("\n=== 推断结果 ===")
    for k in sorted(k for k in table if not k.endswith("@btn")):
        log("  %-6s → %-12s (%s)" % (k, A.name_of(table[k]), table[k + "@btn"]))

    clean = {k: v for k, v in table.items() if not k.endswith("@btn")}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"keymap": clean, "detail": detail}, f,
                  ensure_ascii=False, indent=2)
    log("\n已写 %s" % args.out)
    log("接下来： py human_rec.py --seconds 180 --out ../train/data/demos/human01.npz")
    return 0


if __name__ == "__main__":
    sys.exit(main())
