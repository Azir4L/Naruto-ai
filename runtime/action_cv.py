"""
action_cv.py —— 从画面直接识别「用户刚才按了哪个按钮」

为什么走这条路
--------------
想把用户真实对战的示范拿来训练，就得知道他每一帧在做什么。抓输入的三条路
全部实测失败：

  1. `adb shell input tap`        → 不落 /dev/input（getevent 零行）
  2. 点 MuMu 窗口                 → event4/event8 都零行
  3. 键盘（MuMu 按键映射）        → `keybd_event` 注入后 event4 仍然零行，
                                    说明映射直接调 InputManager，不经过内核输入层

结论：输入侧是黑的。但**输出侧是亮的** —— 用户按下按钮时，游戏必然要画出
按下反馈（按钮变暗/缩放/描边高亮）。这不是我加的探针，是游戏自身 UI。

所以正确做法是：不问他按了什么，看他让游戏做了什么。这样也顺带解决了
「键位方案因人而异」「换设备就失效」的问题。

------------------------------------------------------------------------------
识别原理
------------------------------------------------------------------------------
每个技能按钮在「就绪」和「按下/冷却」两种状态下，圆心区域的饱和度和亮度
差异很大（实测 skill1 饱和 49.9 → 34.8，灰雾 0.056 → 0.260）。所以：

  press_score(btn) = (sat_base - sat_now) / sat_base + grey_now

取上升沿（超过阈值且不是上一帧已按）作为一个动作事件。阈值来自
`models/btn_calib.json`（由 `calibrate_buttons.py` 标定）。

摇杆单独处理：摇杆圈里有高亮小球，球心相对圈心的偏移方向就是 8 向输入。

------------------------------------------------------------------------------
局限（必须知道）
------------------------------------------------------------------------------
* 只能识别**有 UI 反馈**的动作。连续两次相同的技能，如果冷却中按钮没变化，
  第二次会被漏掉 —— 但冷却中本来也放不出来，影响不大。
* 普攻和连招在按钮看不出来（连招是两个按钮的时序），所以本模块给出的是
  「按钮序列」，连招合并交给 human_rec.to_actions 按 150ms 窗口做。
* 静止/走位靠摇杆小球；如果玩家用点击地面移动（不是摇杆），识别不到 —— 这款
  游戏是摇杆操作，不担心。
"""
from __future__ import annotations

import json
import os

import numpy as np

BASE_W, BASE_H = 2560, 1440

# 按钮几何（游戏逻辑坐标）：圆心 + 采样半径
BTN_GAME = {
    "attack":     (2340, 1200, 118),
    "skill1":     (2115, 1285, 104),
    "skill2":     (2013, 1070,  94),
    "skill3":     (2285,  900,  98),
    "substitute": (1682, 1255,  70),
    "summon":     (2400,  344,  84),
    "scroll":     (2407,  600,  84),
}
BTN_ORDER = ["attack", "skill1", "skill2", "skill3", "substitute", "summon", "scroll"]

STICK_C = (400, 1120)
STICK_R = 150

CALIB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "models", "btn_calib.json")

# 默认阈值：来自 calibrate_buttons.py 的实测中位数（skill1/2/3），
# 其余按钮用保守值。没标定过也能跑，只是灵敏度差一点。
DEFAULT_TH = {
    "attack":     {"sat_drop": 0.18, "grey": 0.30},
    "skill1":     {"sat_drop": 0.20, "grey": 0.28},
    "skill2":     {"sat_drop": 0.25, "grey": 0.35},
    "skill3":     {"sat_drop": 0.25, "grey": 0.35},
    "substitute": {"sat_drop": 0.15, "grey": 0.25},
    "summon":     {"sat_drop": 0.20, "grey": 0.30},
    "scroll":     {"sat_drop": 0.20, "grey": 0.30},
}


def _load_calib(path=None):
    p = path or CALIB_PATH
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


class ActionReader:
    """
    逐帧读按钮状态，返回本帧新触发的动作。

    用法：
        ar = ActionReader(w, h)
        for fr in frames:
            fired = ar.update(fr)      # [("attack", score), ...]
    """

    def __init__(self, w, h, calib_path=None, th=None, cooldown=0.10):
        self.w, self.h = w, h
        self.sx, self.sy = w / float(BASE_W), h / float(BASE_H)
        self.th = dict(DEFAULT_TH)
        if th:
            self.th.update(th)
        self.calib = _load_calib(calib_path)
        self.cooldown = cooldown
        self.last_fire = {}
        self.prev_on = {k: False for k in BTN_ORDER}
        self.base_sat = self._load_base_sat()

    def _load_base_sat(self):
        """从标定文件取每个按钮「就绪」时的饱和基线；没有就用经验值"""
        base = {k: None for k in BTN_ORDER}
        c = self.calib or {}
        for name in BTN_ORDER:
            entry = c.get(name) if isinstance(c, dict) else None
            if isinstance(entry, dict):
                v = entry.get("sat_base") or entry.get("sat_ready")
                if isinstance(v, (int, float)) and v > 5:
                    base[name] = float(v)
        defaults = {"attack": 110.0, "skill1": 100.0, "skill2": 100.0,
                    "skill3": 120.0, "substitute": 60.0,
                    "summon": 90.0, "scroll": 90.0}
        for name in BTN_ORDER:
            if base[name] is None:
                base[name] = defaults[name]
        return base

    def _disk(self, img, lx, ly, r, inner=0.72):
        """在按钮圆心取一个内切圆区域（不取方框，方框四角会吃背景）"""
        cx, cy = int(lx * self.sx), int(ly * self.sy)
        rr = max(4, int(r * min(self.sx, self.sy) * inner))
        x0, x1 = max(0, cx - rr), min(self.w, cx + rr)
        y0, y1 = max(0, cy - rr), min(self.h, cy + rr)
        if x1 - x0 < 4 or y1 - y0 < 4:
            return None
        patch = img[y0:y1, x0:x1]
        hh, ww = patch.shape[:2]
        yy, xx = np.ogrid[:hh, :ww]
        cyy, cxx = hh / 2.0, ww / 2.0
        m = ((yy - cyy) ** 2 + (xx - cxx) ** 2) <= (min(hh, ww) / 2.0) ** 2
        return patch[m]

    def _features(self, img, name):
        lx, ly, r = BTN_GAME[name]
        px = self._disk(img, lx, ly, r)
        if px is None or px.size < 12:
            return None
        p = px.astype(np.int16)
        mx = p.max(axis=1)
        mn = p.min(axis=1)
        sat = float(np.median(mx - mn))
        lum = float(np.median((p[:, 0] + p[:, 1] + p[:, 2]) / 3.0))
        # 灰雾：低饱和且中等亮度（游戏画「不可用」时的罩）
        grey = float(np.mean((mx - mn < 45) & (lum > 55) & (lum < 150)
                             if False else
                             ((p.max(axis=1) - p.min(axis=1)) < 45)
                             & ((p.mean(axis=1)) > 55) & ((p.mean(axis=1)) < 150)))
        return sat, lum, grey

    def stick_dir(self, img):
        """
        摇杆方向：找圈内最亮的块（摇杆头是浅色圆），返回 (dir, 强度)。

        没拖动摇杆头会回到中心，此时返回 (None, 0)。
        """
        cx, cy = int(STICK_C[0] * self.sx), int(STICK_C[1] * self.sy)
        rr = int(STICK_R * min(self.sx, self.sy) * 1.25)
        x0, x1 = max(0, cx - rr), min(self.w, cx + rr)
        y0, y1 = max(0, cy - rr), min(self.h, cy + rr)
        if x1 - x0 < 10 or y1 - y0 < 10:
            return None, 0.0
        patch = img[y0:y1, x0:x1].astype(np.int16)
        lum = patch.mean(axis=2)
        sat = patch.max(axis=2) - patch.min(axis=2)
        m = (lum > 150) & (sat < 70)
        if m.sum() < 20:
            return None, 0.0
        ys, xs = np.nonzero(m)
        dx = xs.mean() - (cx - x0)
        dy = ys.mean() - (cy - y0)
        mag = (dx * dx + dy * dy) ** 0.5
        if mag < rr * 0.18:
            return None, float(mag)
        ang = np.degrees(np.arctan2(-dy, dx))
        idx = int(round((90 - ang) / 45)) % 8
        return idx, float(mag)

    def update(self, img, now=None):
        """
        返回本帧「新按下」的按钮列表 [(name, score)]。

        判据同时看两件事，任一成立就算按下：
          * 饱和度相对基线明显下降（按钮变暗）
          * 灰色罩占比超过阈值（进入冷却遮罩）
        再加一个 120ms 的静默期，防止按下动画跨帧重复触发。
        """
        out = []
        for name in BTN_ORDER:
            f = self._features(img, name)
            if f is None:
                continue
            sat, lum, grey = f
            base = self.base_sat.get(name) or 1.0
            drop = max(0.0, (base - sat) / base)
            th = self.th[name]
            on = (drop >= th["sat_drop"]) or (grey >= th["grey"])
            was = self.prev_on[name]
            self.prev_on[name] = on
            if on and not was:
                if now is not None:
                    lt = self.last_fire.get(name, -1e9)
                    if now - lt < self.cooldown:
                        continue
                    self.last_fire[name] = now
                out.append((name, round(drop, 3)))
        return out
