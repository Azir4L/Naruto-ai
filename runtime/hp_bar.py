# -*- coding: utf-8 -*-
"""hp_bar.py —— 从截图量出血条实际填充比例（作为内存搜索的"真值"）。

为什么需要它
------------
扫内存找血量时，唯一可靠的外部真值是**画面上血条的长度**。
如果内存里那个 float 真的驱动血条，那么它的值必须和这里量出的比例
一一对应（或者固定缩放关系）。

血条位置（2560x1440 基准）
--------------------------
我方（左，恒为我方） y≈110..124, 容器 x≈242..695  满血填充右端 x≈695
敌方（右）           y≈118,      容器 x≈1780..2231
侠佐那条紫色粗条在 y≈145..170 x≈236..677 rgb=(186,112,239)，**是能量条不是血条**
（口径由用户 2026-11-16 确认：侠佐平时也是红血条，只在被十尾带土打后才变紫）。

2026-11-16 修订（lead m00942 P0-4）
-----------------------------------
**这一版没有改 SELF_X 的数值，因为 lead 给的测绘结论经多帧复核不成立。**

lead 的测绘（.tmp/lead_barscan.py，单帧）说「左条满血只填到 x≈361，
SELF_X=(242,694) 分母偏大近 2 倍」。用 .cap 里 20+ 张 2560x1440 帧复核
（.tmp/v_hpbar_geom.py / .tmp/v_hpbar_probe.py，输出见 .cap/v_hpbar.log）：

    E1_f0.png / _acc.png / _env.png 等：y=118 红色连续段 = (243,695) / (242,695) / (243,694)
    这些帧用旧 SELF_X=(242,694) 量出 0.9978 ~ 1.0000（满血），填充像素 452~453

⇒ 我方血条容器宽就是 ~453，满血确实填到 x≈695。lead 那帧 x[248..338] /
x[236..361] 的短段是**当时血量本身只有 ~20~25%**（或 y=124 那一行被断口截断：
_env.png 的 y=124 是 (236,304) 与 (332,689) 两段），不是容器宽度。
把 SELF_X 收成 (236,366) 会让满血读成 0.27，反而制造新的系统性偏差 —— 不做。

**这一版真正修的是三条静默失效：**

1. **分辨率隐式假设**：旧版把 2560x1440 的坐标硬套任意尺寸的图。传入 1280x720
   的帧时量的是画面左上角一块背景，稳定返回 0.0；调用方无法与「空血」区分。
   现在按 img 宽度 / 2560 等比缩放取样窗口，缩放时打一行 WARN（每个比例一次）。
2. **形状/空图不报错**：img=None 或非 (H,W,>=3) 时旧版会在 numpy 里抛一个
   与业务无关的异常或返回 0.0。现在显式 raise，并带上可读原因。
3. **判据只有一个 mode，无法表达"我要排掉橙红"**：血条本身是 红→橙红 渐变
   （我方 y=112 x=300 是 (255,80,70)，x=660 已是 (254,82,22)；对手整条 (254,82,22)）。
   所以**颜色不能用来分敌我**。旧判据 (r>150)&((r-g)>90)&((r-b)>90) 同时接受两者，
   这是必需的。新增 MODE_RED（额外要求 b-g >= -40）只作为诊断开关：它能把橙红
   排掉（实测 我方 0.76 / 对手 0.00），用于「这块到底是不是纯红」的排查，
   默认不用它量血条，也不许拿它当敌我判据。

调用约定（向后兼容）
--------------------
    red_ratio(img, x0, x1, y=HP_ROW)                        # 旧签名，行为不变
    red_ratio(img, x0, x1, max_px=N)                        # 以「满格像素数」为分母
    bars(img)                                               # 一次算两侧 + 填充像素
读不到/形状不对 → raise（不返回 0.0 冒充"空血"）。

用法：
    py hp_bar.py shot.png            # 打印双方血量比例 + 填充像素
    py hp_bar.py shot.png --json
"""
import argparse
import json
import sys

import numpy as np

BASE_W, BASE_H = 2560, 1440
HP_ROW = 118
# 我方血条：容器实测 x 242..695（20+ 帧满血帧的红色连续段端点，见文件头）
SELF_X = (242, 694)
SELF_MAX_PX = None      # None = 用窗口宽做分母（旧行为）；容器实测与窗口一致，无需收窄
# 对手血条：容器实测 x 1770..2231，旧窗口 (1780,2232) 与之基本吻合
OPP_X = (1780, 2232)
OPP_MAX_PX = None
# 血条在 1440 高度上的实际半高，取样时上下各取几行取中位数，抗抗锯齿
ROW_HALF = 4

MODE_HP = "hp"      # 红 + 橙红（默认；血条本身就是红→橙红渐变）
MODE_RED = "red"    # 只要纯正红：额外要求 b-g >= -40，排掉 rgb=(254,82,22) 这类橙红

# 缩放告警只打一次（按缩放比例去重）
_SCALE_WARNED = set()


def _load(path):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    if im.size != (BASE_W, BASE_H):
        im = im.resize((BASE_W, BASE_H), Image.BILINEAR)
    return np.asarray(im, dtype=np.int16)


def hp_mask(band, mode=MODE_HP):
    """血条像素掩码。band: (h, w, >=3) 任意 dtype（内部转 int16）。

    MODE_HP : r>150 且 r-g>90 且 r-b>90
              → 接受 红(255,80,70) 与 橙红(254,82,22)；排掉 紫(186,112,239, r-g=74)、
                白、灰、蓝。
    MODE_RED: 在 MODE_HP 上再加 b-g >= -40
              → 橙红 b-g = 22-82 = -60 被排掉；红 b-g = 70-80 = -10 保留。
    这是「这块是不是纯红」的诊断器，不是敌我判据。
    """
    a = band[..., :3].astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    m = (r > 150) & ((r - g) > 90) & ((r - b) > 90)
    if mode == MODE_RED:
        m = m & ((b - g) >= -40)
    elif mode != MODE_HP:
        raise ValueError("hp_mask: 未知 mode=%r（只认 %r / %r）" % (mode, MODE_HP, MODE_RED))
    return m


def _check_img(img):
    if img is None:
        raise RuntimeError("hp_bar: 图像是 None（截图失败？）")
    if getattr(img, "ndim", 0) != 3 or img.shape[2] < 3:
        raise RuntimeError("hp_bar: 图像形状 %r 不是 (H,W,>=3) 的 RGB"
                           % (getattr(img, "shape", None),))
    return img


def _scale_of(img):
    """返回 (scale, sx, sy)。scale 只用于告警去重。"""
    sx = float(img.shape[1]) / float(BASE_W)
    sy = float(img.shape[0]) / float(BASE_H)
    if abs(sx - 1.0) > 1e-3 or abs(sy - 1.0) > 1e-3:
        key = (round(sx, 3), round(sy, 3))
        if key not in _SCALE_WARNED:
            _SCALE_WARNED.add(key)
            print("[hp_bar] ⚠ 截图为 %dx%d（基准 %dx%d），按 sx=%.3f sy=%.3f 缩放取样窗口"
                  " —— 若这张图的 HUD 布局不是等比缩放，量出的比例不可信"
                  % (img.shape[1], img.shape[0], BASE_W, BASE_H, sx, sy))
    return sx, sy


def red_ratio(img, x0, x1, y=HP_ROW, max_px=None, mode=MODE_HP):
    """血条里「血条色像素」占容器宽度的比例（0.0..1.0）。

    img      : (H,W,3) ndarray（relaunch.grab() / PIL 转来的都行）
    x0,x1,y  : 2560x1440 基准下的窗口（其它分辨率按 sx/sy 等比缩放）
    max_px   : 满格像素数（2560 基准口径）。给定时 ratio = 填充列数 / max_px，
               上限 1.0；不给时 ratio = 填充列数 / 窗口宽（旧行为）。
    mode     : MODE_HP（默认）或 MODE_RED
    读不到/形状不对/窗口非法 → raise（不返回 0.0 冒充「空血」）。
    """
    _check_img(img)
    sx, sy = _scale_of(img)
    yy = int(round(y * sy))
    xx0 = max(0, int(round(x0 * sx)))
    xx1 = min(img.shape[1], int(round(x1 * sx)))
    half = max(1, int(round(ROW_HALF * sy)))
    if xx1 <= xx0:
        raise ValueError("hp_bar: 取样窗口空 x0=%s x1=%s（缩放后 %d..%d，图像宽 %d）"
                         % (x0, x1, xx0, xx1, img.shape[1]))
    y0, y1 = max(0, yy - half), min(img.shape[0], yy + half)
    if y1 <= y0:
        raise ValueError("hp_bar: 取样行空 y=%s（图像高 %d）" % (y, img.shape[0]))
    band = img[y0:y1, xx0:xx1]
    m = hp_mask(band, mode)
    # 逐列判断：某一列里血条色像素 >= 一半，就算这一列被填充
    col = m.mean(axis=0) >= 0.5
    filled = float(col.sum())
    if max_px:
        denom = float(max_px) * sx        # max_px 是 2560 口径，随图缩放
    else:
        denom = float(xx1 - xx0)
    if denom <= 0:
        raise ValueError("hp_bar: 分母 %.1f 非法" % denom)
    return max(0.0, min(1.0, filled / denom))


def bars(img, mode=MODE_HP):
    """一次算两侧。返回 {self, opp, self_fill, opp_fill, scale, mode}。"""
    _check_img(img)
    sx, _sy = _scale_of(img)
    d = {
        "self": red_ratio(img, *SELF_X, max_px=SELF_MAX_PX, mode=mode),
        "opp": red_ratio(img, *OPP_X, max_px=OPP_MAX_PX, mode=mode),
    }
    d["self_fill"] = round(d["self"] * float(SELF_MAX_PX or (SELF_X[1] - SELF_X[0])) * sx, 1)
    d["opp_fill"] = round(d["opp"] * float(OPP_MAX_PX or (OPP_X[1] - OPP_X[0])) * sx, 1)
    d["scale"] = round(sx, 3)
    d["mode"] = mode
    return d


def measure(path):
    img = _load(path)
    b = bars(img)
    return {
        "hp_self": round(b["self"], 4),
        "hp_opp": round(b["opp"], 4),
        "self_fill_px": b["self_fill"],
        "opp_fill_px": b["opp_fill"],
        "scale": b["scale"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shot")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--mode", default=MODE_HP, choices=(MODE_HP, MODE_RED))
    args = ap.parse_args()
    img = _load(args.shot)
    b = bars(img, mode=args.mode)
    m = {"hp_self": round(b["self"], 4), "hp_opp": round(b["opp"], 4),
         "self_fill_px": b["self_fill"], "opp_fill_px": b["opp_fill"],
         "scale": b["scale"], "mode": b["mode"]}
    if args.json:
        print(json.dumps(m))
    else:
        print("hp_self=%.4f (%.0f px)  hp_opp=%.4f (%.0f px)  scale=%s mode=%s"
              % (m["hp_self"], m["self_fill_px"], m["hp_opp"], m["opp_fill_px"],
                 m["scale"], m["mode"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
