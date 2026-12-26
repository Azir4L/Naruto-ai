"""nrt_ring.py —— 用脚下的光环定位双方角色（视觉定位最终版）

## 为什么是光环而不是身体
角色本体被特效/尘土/武器遮挡严重（`probe_aim.py` 六次全 miss 就是拿身体当目标）。
但**脚下光环是引擎为了可读性专门画的**：颜色恒定、面积大、永远在脚底。

实测（`rst.png` / `live_b.png`，双方都在画面内均稳定检出）：
  - 我方（画面跟随的那位）脚下 = **青色/蓝绿色**环
  - 对手脚下            = **橙红色**环
注意：早期把两者写反了（注释说「我方=橙红、对手=青蓝」），是错的，已按实测纠正。

## 关键坑（都踩过）
1. **不能只看颜色**：奥义键是紫色剑、技能键是蓝雷，都会被误判。所以
   - 限制在战场区域 `BAND`（排除底部 UI 条 y>1310 与右侧按钮列 x>2100）；
   - 用**连通域**取最大的一块（环是连续大片，武器碎片是细长小片）；
   - 要求 `min_px`（默认 3000）才认为检出。
2. **取最下方一带的质心**（`ys > ys.max()-55`）：环的上半被腿/身体压住。
3. 旧 `nrt_obs.positions()` 的 `FIELD.x1=2400` 把右侧技能按钮框进去了，
   于是把按钮当对手、`dist` 恒为 0.63 —— 这才是「模型一直往前走」的根因。

## 输出
    locate(img) -> dict(self_px, opp_px, self_pos, opp_pos, dist, facing)
坐标归一化到 [0,1]。`dist` 是**屏幕**上的归一化欧氏距离，
不是真实游戏距离 —— 想要真实距离走 `nrt_mem.py`（内存 60Hz 世界坐标）。
对手出画时 `opp_px=None`，这正是要的信号：看不见就别浪费时间瞄准。
"""

from __future__ import annotations

import math

import numpy as np

BASE_W, BASE_H = 2560, 1440

# 战场 ROI（按 2560x1440 基准写的像素值，内部按比例缩放）
# y0 原为 0.72（=1037px）。实测：我方蓝环中心 y≈994、对手红环 y≈1199，
# 原下界把**我方**整块裁掉了 —— 这是 self 恒为 None 的根因。
BAND = dict(y0=0.35, y1=1300 / 1440.0, x0=60, x1=2100)

# 颜色（2026-11-02 实时帧 fr0.png 实证）：
#   self = 青蓝色椭圆光环（脚下，b/g 明显高于 r）—— 相机跟随自己，画面里可见的那位就是自己
#   opp  = 橙红色光环       （脚下，r 明显高于 g/b）
SELF_CYAN   = dict(b=140, g=120, dr=40, dg=20)
OPP_ORANGE  = dict(r=150, gmin=50, gmax=215, bmax=140, rg=40, gb=15)

RY_RATIO = 0.34   # 地面光环的纵横比（实测 406x137）
MIN_PX = 3000   # 这是在 2560x1440 下标定的像素数，其它分辨率按面积比缩放


def _band_mask(h, w):
    m = np.zeros((h, w), bool)
    sx, sy = w / BASE_W, h / BASE_H
    m[int(h * BAND["y0"]):int(BAND["y1"] * h),
      int(BAND["x0"] * sx):int(BAND["x1"] * sx)] = True
    return m


def _color_mask(a, band, kind):
    r = a[:, :, 0].astype(np.int16)
    g = a[:, :, 1].astype(np.int16)
    b = a[:, :, 2].astype(np.int16)
    if kind == "self":
        # 青蓝：b/g 高、r 低
        c = SELF_CYAN
        m = (b > c["b"]) & (g > c["g"]) & (b > r + c["dr"]) & (g > r + c["dg"])
    else:
        # 橙红：r 高、g 中等、b 低
        o = OPP_ORANGE
        m = ((r > o["r"]) & (g > o["gmin"]) & (g < o["gmax"]) & (b < o["bmax"]) &
             (r > g + o["rg"]) & (g > b + o["gb"]))
    return m & band


def _feet_center(mask, min_px=MIN_PX, ylo_frac=0.80):
    """脚底环中心：只在画面下方（默认 y>0.80H）找，行密度峰值法。

    为什么单独给我方用：我方角色站得离镜头近，光环常被身体压住一半，
    而画面中上部还有技能特效/队友光效同样是蓝色，全局找峰值会跳到特效上
    （实测 v1.png 全局峰值 y=983，但那是一技能特效，真环在 y≈1271）。
    """
    ys, xs = np.nonzero(mask)
    if len(xs) < min_px:
        return None
    h = mask.shape[0]
    ylo = int(h * ylo_frac)
    sel = ys >= ylo
    if sel.sum() < max(60, min_px // 5):
        # 没进脚下带就退回全局峰值（对手可能在画面上方）
        return None
    return float(xs[sel].mean()), float(ys[sel].mean()), int(sel.sum())


def _ring_center(mask, min_px=MIN_PX):
    """
    找环中心：先按行做密度直方图，取最密的那一段，再在该段内求质心。

    为什么不是连通域、也不是「最下方一带」：
      - union-find 会把被腿压断的环拆成两半，反而丢掉最大块；
      - 「最下方一带」会被画面底部的蓝色 UI 装饰带偏（n14.png 就是这样失效的：
        ys.max()=1309 来自底部 UI 噪点，真正的环在 y≈1197）。
    行密度峰值法两者都能绕开，实测在 rst / live_a / live_b / n14 / chk1 上稳定。

    返回 (cx, cy, area) 或 None。
    """
    ys, xs = np.nonzero(mask)
    if len(xs) < min_px:
        return None

    h = mask.shape[0]
    win = max(30, h // 24)                       # 峰窗口约 60px @1440
    hist = np.bincount(ys, minlength=h).astype(np.float64)
    kern = np.ones(win, np.float64)
    dens = np.convolve(hist, kern, mode="same")
    cy = int(np.argmax(dens))
    band = np.abs(ys - cy) <= win
    if band.sum() < max(40, min_px // 6):
        return None
    return float(xs[band].mean()), float(ys[band].mean()), int(len(xs))


def _ring_score(mask, cx, cy, rmin=20, rmax=None):
    """
    椭圆环打分。

    为什么不用正圆：地面光圈是被透视压扁的椭圆，实测我方光环
    bbox 406x137（≈3:1），按正圆采样在 r=172 处命中率只有 0.015。
    这里固定长宽比 RY_RATIO，扫一圈角度统计「环带上有像素」的比例。

    返回 (score, r_best)。score ∈ [0,1]，1 表示整圈都有像素。
    """
    h, w = mask.shape
    # 环半径随分辨率线性缩放：720p 实测我方环 rr≈62（旧写死 90 会直接从环外起扫，
    # score 掉到 0.21 → 永远判不出）。这里以 720p 为基准给下限。
    if rmax is None:
        rmax = max(rmin + 8, int(min(w, h) * 0.30))
    best, best_r = 0.0, 0
    nang = 72
    ts = np.linspace(0.0, 2.0 * np.pi, nang, endpoint=False)
    ct, st = np.cos(ts), np.sin(ts)
    for rr in range(int(rmin), int(rmax) + 1, 6):
        ry = max(6.0, rr * RY_RATIO)
        xs = np.clip((cx + rr * ct).astype(int), 0, w - 1)
        ys = np.clip((cy + ry * st).astype(int), 0, h - 1)
        hit = mask[ys, xs]
        # 允许 ±2px 的径向抖动（光环是半透明细线，采样偏差几像素就掉一半）
        tot = hit.mean()
        for dx in (-2, 0, 2):
            xs2 = np.clip((cx + (rr + dx) * ct).astype(int), 0, w - 1)
            tot = max(tot, mask[ys, xs2].mean())
        if tot > best:
            best, best_r = float(tot), rr
    return best, best_r


def _is_ring(mask, cx, cy, r_best, core_max=0.45):
    """
    真光环的判据：环带的命中率要够高，而且**中心必须是空的**。
    `aim2.png` 的误检（左下角橙色光球、角色身上的紫色特效）
    就是只靠「最大色块质心」时把实心亮点当成了环 —— 这里补上这一步。
    """
    if r_best <= 0:
        return False
    h, w = mask.shape
    r = max(3, int(r_best * 0.35))
    x0, x1 = max(0, int(cx) - r), min(w, int(cx) + r + 1)
    y0, y1 = max(0, int(cy) - r), min(h, int(cy) + r + 1)
    if x1 <= x0 or y1 <= y0:
        return False
    core = mask[y0:y1, x0:x1]
    return float(core.mean()) < core_max


def locate(img, min_px=None):
    """
    img: HxWx3 uint8，任意分辨率（ROI 按 2560x1440 比例映射）。

    min_px 默认按分辨率面积比自动缩放：640x360 下 3000px 相当于 187px，
    不缩放的话小分辨率永远检不出（agent 用 --video 640x360 时踩过这个坑）。
    """
    a = np.asarray(img)
    if a.dtype != np.uint8:
        a = a.astype(np.uint8)
    h, w = a.shape[:2]
    if min_px is None:
        min_px = max(60, int(MIN_PX * (w * h) / float(BASE_W * BASE_H)))
    band = _band_mask(h, w)

    out = dict(self_px=None, opp_px=None, self_pos=None, opp_pos=None,
               dist=None, facing=None)

    for kind, kpx, kpos in (("self", "self_px", "self_pos"),
                            ("opp", "opp_px", "opp_pos")):
        m = _color_mask(a, band, kind)
        c = None
        if kind == "self":
            # 我方必在画面下方；先找脚下带，找不到再退回全局峰值
            c = _feet_center(m, max(40, min_px // 4))
        if c is None:
            c = _ring_center(m, max(40, min_px // 4))
        if c is None:
            continue
        cx, cy, _area = c
        score, r_best = _ring_score(m, cx, cy)
        # 我方角色本体站在自己光环里，中心必然不空（实测 core=0.49）；
        # 对手是远处小角色，中心基本是地面（core=0.13）。所以分档。
        core_max = 0.62 if kind == "self" else 0.75
        # 我方环常被身体压住一半（实测 v1.png 只有 0.18），不能和对手用同一个门槛。
        # 脚下带已经给了强先验（y>0.80H + 足量蓝色像素），这里只需挡住纯碎光噪。
        min_score = 0.12 if kind == "self" else 0.42
        if score < min_score or not _is_ring(m, cx, cy, r_best, core_max):
            continue
        out[kpx] = (round(cx, 1), round(cy, 1))
        out[kpos] = [round(cx / w, 4), round(cy / h, 4)]

    if out["self_pos"] and out["opp_pos"]:
        dx = out["opp_pos"][0] - out["self_pos"][0]
        dy = out["opp_pos"][1] - out["self_pos"][1]
        out["dist"] = round((dx * dx + dy * dy) ** 0.5, 4)
        out["facing"] = 1 if dx >= 0 else 0

    return out


def aim_dir(loc):
    """
    对手相对我方的 8 向索引（与 nrt_actions.MOVE_NAMES 一致）：
    0=N 1=NE 2=E 3=SE 4=S 5=SW 6=W 7=NW
    屏幕 y 向下为正，所以「向上走」= 对手 y 更小 = N。
    """
    if not loc or not loc.get("self_pos") or not loc.get("opp_pos"):
        return None
    dx = loc["opp_pos"][0] - loc["self_pos"][0]
    dy = loc["opp_pos"][1] - loc["self_pos"][1]
    if abs(dx) < 0.02 and abs(dy) < 0.02:
        return None
    ang = math.degrees(math.atan2(-dy, dx))     # 屏幕 y 反向 → 数学坐标
    return int(round((90.0 - ang) / 45.0)) % 8


approach_dir = aim_dir


if __name__ == "__main__":
    import sys

    from PIL import Image

    for p in sys.argv[1:]:
        im = Image.open(p).convert("RGB")
        loc = locate(np.asarray(im))
        print(p, loc, "aim=", aim_dir(loc))
