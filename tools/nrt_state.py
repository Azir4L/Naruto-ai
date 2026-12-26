#!/usr/bin/env python
"""
nrt_state.py — 从游戏截图提取战斗状态（纯 numpy/PIL，不依赖模型）

基准分辨率 2560x1440（MuMu 1440x2560 面板，游戏横屏）。其他分辨率按比例缩放。

坐标常量全部来自实测（tools/ 下的标定脚本 + docs/01-hud-anchors.md）：
  - 血条：y=110..127 的斜平行四边形，红色填充 (255,82,~30)
  - 左（自己）容器 x=236..700，右（对手）容器 x=1777..2237
  - 能量格：血条下方紫色条带 y=140..165
  - 技能按钮中心与 nrtact 的 BTN 布局一致

  py nrt_state.py shot.png
  py nrt_state.py shot.png --json
  py nrt_state.py --dir ../.cap --glob "*.png"     # 批量
"""
import glob as globmod
import json
import os
import sys

import numpy as np
from PIL import Image

REF_W, REF_H = 2560, 1440

# ---------- 血条 ----------
HP_ROW = 118                      # 取中间行（避开上下边框）
HP_BAR = {
    # 容器左右边界（实测：填充 100% 时的极值，留 2px 余量）
    "self": dict(x0=234, x1=702,  sign=+1),   # 自己：从左往右填充
    "opp":  dict(x0=1775, x1=2239, sign=-1),  # 对手：镜像，从左往右也成立
}

# ---------- 能量 ----------
# 自己：紫色连续条（不是格子），统计填充比例
CHAKRA_BAR = dict(x0=236, x1=702, y0=148, y1=164)
# 对手：4 枚橙色菱形，逐个判亮/暗
CHAKRA_PIPS = [
    (2108, 177), (2148, 179), (2192, 178), (2232, 177),
]

# ---------- 技能按钮（与 device/nrtact.c 的 btn 一致）----------
# 实测标定（2026-11-01，全部经 tap 验证有游戏内效果）
BTN = [(2340, 1200), (2285, 900), (2013, 1070), (2115, 1285), (1682, 1255)]
BTN_NAMES = ["attack", "skill1", "skill2", "skill3", "substitute"]

# ---------- 场地（角色脚底活动区）----------
FIELD = dict(x0=150, x1=2400, y0=380, y1=1360)


def sx(w):
    return w / REF_W


def sy(h):
    return h / REF_H


def hp_ratio(img, key):
    """红色填充占容器宽度的比例 0..1"""
    h, w = img.shape[:2]
    box = HP_BAR[key]
    y = int(HP_ROW * sy(h))
    x0, x1 = int(box["x0"] * sx(w)), int(box["x1"] * sx(w))
    row = img[y, x0:x1].astype(np.int16)
    r, g, b = row[:, 0], row[:, 1], row[:, 2]
    red = (r > 150) & (r - g > 90) & (r - b > 90)
    return float(red.sum()) / max(1, (x1 - x0))


def chakra_self(img):
    """自己能量：紫色条的填充比例 0..1"""
    h, w = img.shape[:2]
    y0, y1 = int(CHAKRA_BAR["y0"] * sy(h)), int(CHAKRA_BAR["y1"] * sy(h))
    x0, x1 = int(CHAKRA_BAR["x0"] * sx(w)), int(CHAKRA_BAR["x1"] * sx(w))
    sub = img[y0:y1, x0:x1].astype(np.int16)
    r, g, b = sub[:, :, 0], sub[:, :, 1], sub[:, :, 2]
    purple = (b > 100) & (b - g > 40) & (r > 40)
    return round(float(purple.mean()), 4)


def chakra_opp(img):
    """对手能量：4 枚橙色菱形中有几枚亮起（0..4）"""
    h, w = img.shape[:2]
    n = 0
    for (cx, cy) in CHAKRA_PIPS:
        px, py = int(cx * sx(w)), int(cy * sy(h))
        k = int(9 * min(sx(w), sy(h)))
        patch = img[max(0, py - k):py + k, max(0, px - k):px + k].astype(np.int16)
        if patch.size == 0:
            continue
        r, g, b = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        orange = (r > 170) & (g > 55) & (g < 185) & (b < 110)
        if orange.mean() > 0.18:
            n += 1
    return n


def _btn_features(img, i):
    """取按钮中心区特征：(中心饱和, 灰雾占比, 黄色数字占比)"""
    h, w = img.shape[:2]
    cx, cy = BTN[i]
    cx, cy = int(cx * sx(w)), int(cy * sy(h))
    k = min(sx(w), sy(h))
    rc = int(30 * k)          # 中心区（看图标本体）
    rr_ = int(46 * k)         # 整个按钮（看灰雾）
    P = img[max(0, cy - rc):cy + rc, max(0, cx - rc):cx + rc].astype(np.int16)
    Q = img[max(0, cy - rr_):cy + rr_, max(0, cx - rr_):cx + rr_].astype(np.int16)
    if P.size == 0 or Q.size == 0:
        return (0.0, 0.0, 0.0)
    sat = float((P.max(axis=2) - P.min(axis=2)).mean())
    qsat = Q.max(axis=2) - Q.min(axis=2)
    qlum = Q.mean(axis=2)
    grey = float(((qsat < 45) & (qlum > 55) & (qlum < 150)).mean())
    r_, g_, b_ = Q[:, :, 0], Q[:, :, 1], Q[:, :, 2]
    yellow = float(((r_ > 170) & (g_ > 140) & (b_ < 120)).mean())
    return (sat, grey, yellow)


def skill_ready(img, i, baseline=None):
    """
    0 = 可用，1 = 冷却。

    判据（实测标定，三种信号取或）：
      1. 按钮中央出现**黄色倒计时数字** → yellow > 3%
      2. 整圆被灰色遮罩覆盖 → grey > 45%
      3. 图标本体饱和度相对「就绪基线」下降超过 35% → sat < baseline*0.65
    基线 baseline 由 first-frame 学习（见 Calibrator），没有基线时退回绝对阈值。
    """
    # 普攻键没有 CD（水墨大圆常亮），单独放行
    if BTN_NAMES[i] == "attack":
        return 0
    sat, grey, yellow = _btn_features(img, i)
    # 判据 1：冷却时中央叠黄色倒计时数字
    if yellow > 0.03:
        return 1
    # 判据 2：冷却时整圆被灰雾遮罩压暗（实测 ready 5~28% vs cd 32~53%）
    if grey > 0.35:
        return 1
    # 判据 3（可选）：有基线时看图标饱和度相对跌落
    if baseline is not None and baseline > 1 and sat < baseline * 0.60:
        return 1
    return 0


class Calibrator:
    """
    首帧学习每个按钮「全部技能就绪」时的图标饱和度基线。
    角色不同按钮美术也不同，所以基线必须按实际画面学，不能写死。
    """

    def __init__(self):
        self.base = {}

    def observe(self, img, names):
        for i, nm in enumerate(names):
            sat, grey, yellow = _btn_features(img, i)
            # 只在看起来「就绪」的帧上采样（无黄字、无灰雾）
            if yellow < 0.02 and grey < 0.40:
                prev = self.base.get(i, 0.0)
                self.base[i] = sat if prev == 0 else max(prev, sat)

    def get(self, i):
        return self.base.get(i)


def find_characters(img):
    """用列投影找两个角色团块 → 归一化脚底坐标"""
    h, w = img.shape[:2]
    x0, x1 = int(FIELD["x0"] * sx(w)), int(FIELD["x1"] * sx(w))
    y0, y1 = int(FIELD["y0"] * sy(h)), int(FIELD["y1"] * sy(h))
    sub = img[y0:y1, x0:x1].astype(np.int16)
    mx, mn = sub.max(axis=2), sub.min(axis=2)
    lum = sub.mean(axis=2)
    # 角色：高饱和色块（衣服/特效）或极暗（黑衣/轮廓）
    mask = ((mx - mn > 55) & (lum > 55)) | (lum < 55)
    # 只看下半部分（躯干以下），避免被顶部血条/特效干扰
    mask[: int(mask.shape[0] * 0.35)] = False

    colsum = mask.sum(axis=0)
    if colsum.max() < 15:
        return None, None
    thr = colsum.max() * 0.28
    runs, start = [], None
    for i, v in enumerate(colsum > thr):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start > w // 50:
                runs.append((start, i, int(colsum[start:i].sum())))
            start = None
    if start is not None:
        runs.append((start, len(colsum), int(colsum[start:].sum())))
    if not runs:
        return None, None
    runs.sort(key=lambda r: -r[2])
    picked = sorted(runs[:2], key=lambda r: r[0])

    out = []
    for (a, b, _) in picked:
        rows = np.nonzero(mask[:, a:b].any(axis=1))[0]
        cx = (a + b) / 2.0 + x0
        cy = (float(rows.max()) if len(rows) else 0) + y0
        out.append([round(cx / w, 4), round(cy / h, 4)])
    while len(out) < 2:
        out.append(None)
    return out[0], out[1]


def extract(path, calib=None):
    im = Image.open(path).convert("RGB")
    w, h = im.size
    img = np.array(im, dtype=np.uint8)

    st = {
        "size": [w, h],
        "hp_self": round(hp_ratio(img, "self"), 4),
        "hp_opp": round(hp_ratio(img, "opp"), 4),
        "chakra_self": chakra_self(img),
        "chakra_opp": chakra_opp(img),
        "btn_cd": {BTN_NAMES[i]: skill_ready(img, i, calib.get(i) if calib else None)
                   for i in range(len(BTN))},
    }
    sp, op = find_characters(img)
    st["self_pos"] = sp
    st["opp_pos"] = op
    if sp and op:
        st["dist"] = round(abs(op[0] - sp[0]), 4)
        st["facing"] = 1 if op[0] >= sp[0] else -1
        st["approach"] = round(op[0] - sp[0], 4)     # >0 意味着要往右追
    else:
        st["dist"] = st["facing"] = st["approach"] = None
    return st


def main():
    args = sys.argv[1:]
    as_json = "--json" in args

    files = []
    if "--dir" in args:
        d = args[args.index("--dir") + 1]
        pat = args[args.index("--glob") + 1] if "--glob" in args else "*.png"
        files = sorted(globmod.glob(os.path.join(d, pat)))
    else:
        files = [a for a in args if not a.startswith("--")]

    for f in files:
        st = extract(f)
        if as_json:
            print(json.dumps({"file": os.path.basename(f), **st}, ensure_ascii=False))
        else:
            print(f"=== {os.path.basename(f)} ===")
            for k, v in st.items():
                print(f"  {k:12s} {v}")


if __name__ == "__main__":
    main()
