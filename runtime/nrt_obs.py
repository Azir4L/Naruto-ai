#!/usr/bin/env python
"""
nrt_obs.py —— 观测提取（训练与推理共用同一份实现）

为什么单独成文件：训练时 bot_rule.py 生成 32 维 numeric 特征，
推理时 agent.py 必须**逐位一致**地生成同样的向量，否则模型看到的
是另一套分布，学到的策略立刻失效。把提取逻辑抽出来，两边 import
同一个函数，从根上消灭这类漂移。

坐标基准是游戏 landscape 逻辑分辨率 2560x1440，
所有常量都是这一分辨率下实测标定出来的（见 docs/README.md）。
传入更小的帧（640x360 / 160x90）时按比例缩放复用同一套常量。
"""
import json
import os

import numpy as np

try:
    from . import nrt_ring
except ImportError:
    import nrt_ring

BASE_W, BASE_H = 2560, 1440

# 顶栏血条（y=119 那一行；2026-11-02 逐列红像素重新标定）
HP_ROW = 119
HP_SELF_X = (242, 694)     # 我方 x=[242..693]，宽 451
HP_OPP_X = (1780, 2232)    # 对手红填充实际到 2231

# 我方奥义点：替身按钮下方 4 颗橙色小点（用户 m09941 确认：这就是奥义点数）
SELF_ORB_DOTS = [(1733, 1374), (1761, 1365), (1791, 1352), (1814, 1334)]
SELF_ORB_HALF = 10

# 对手奥义点：右上 4 枚橙金菱形
CHAKRA_PIPS = [(2110, 150), (2147, 150), (2184, 150), (2221, 150)]

# 技能按钮（landscape 逻辑坐标）
# 编号规则（用户确认）：从最底下那个图标开始，顺时针依次是一二三技能。
#   一技能 = 最下方紫色漩涡 (2115,1285)
#   二技能 = 左侧红环头像   (2013,1070)
#   三技能 = 上方蓝色雷遁   (2285, 900)
# 这个顺序必须和 nrtact.c 的 nrt_btn_pos、动作索引 9..13 完全一致。
BTN = [(2340, 1200), (2115, 1285), (2013, 1070), (2285, 900), (1682, 1255)]
BTN_NAMES = ["attack", "skill1", "skill2", "skill3", "substitute"]

# 右侧竖排的两个道具位（2026-11-02 新增）
#
# 用户：「实战中通灵密卷可以选择，图标不是固定的，但是坐标是固定的」——
# 所以这里只用坐标，绝不匹配图标外观。图标每次对局都可能换（不同通灵兽/
# 不同密卷），但格子位置不变，这正好让状态机可以稳定地按坐标取特征。
#
# 实测（2560x1440，掐秒比对前后帧）：
#   通灵 (2400,344) → 自来也出场（圆心由 z1.png 白环 bbox [2320..2521]x[267..419] 反算）
#   密卷 (2407,600) → "移动速度提升10%"（圆心由蓝螺旋 bbox 反算）
#
# 注意：早期写成 (2260,354) 是估的，实测打偏——那一带是技能按钮，
# 点下去游戏弹「技能正在冷却中」。道具位比想象中更靠右。
SUMMON_POS = (2400, 344)
SCROLL_POS = (2407, 600)
ITEM_NAMES = ["summon", "scroll"]

# 角色检测区域
FIELD = dict(x0=150, x1=2400, y0=380, y1=1360)

NUMERIC_DIM = 32

# 按钮冷却阈值标定表（calibrate_buttons.py 产出）
CALIB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "models", "btn_calib.json")


def _load_calib(path=CALIB_PATH):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f).get("buttons", {})
    except Exception:
        return {}


class StateExtractor:
    """把任意分辨率的 RGB 帧转成状态 dict"""

    def __init__(self, w, h, calib=None):
        self.w, self.h = int(w), int(h)
        self.sx = self.w / float(BASE_W)
        self.sy = self.h / float(BASE_H)
        self.calib = _load_calib() if calib is None else calib

    def _crop(self, img, x0, x1, y0, y1):
        return img[int(y0 * self.sy):int(y1 * self.sy),
                   int(x0 * self.sx):int(x1 * self.sx)]

    def hp(self, img):
        out = {}
        for name, (x0, x1) in (("self", HP_SELF_X), ("opp", HP_OPP_X)):
            band = self._crop(img, x0, x1, HP_ROW - 4, HP_ROW + 5)
            if band.size == 0:
                out[name] = None
                continue
            r = band[:, :, 0].astype(np.int16)
            g = band[:, :, 1].astype(np.int16)
            b = band[:, :, 2].astype(np.int16)
            red = (r > 150) & (r - g > 90) & (r - b > 90)
            cols = red.any(axis=0)
            if cols.size == 0:
                out[name] = None
                continue
            n = int(cols.sum())
            out[name] = round(n / cols.size, 4) if n > 0 else 0.0
        return out["self"], out["opp"]

    def chakra_self(self, img):
        """我方奥义点（0..4）—— 替身按钮下方 4 颗橙色小点

        用户 m09941 明确：「替身下面的橙色小点表示目前奥义点数」。
        老实现读的是血条下方那条紫条（CHAKRA_BAR），已废弃 —— 那条不是奥义点。
        标定（2026-11-02，复位→4 点 / 替身→3 点）：亮 ≈ 0.54，灭 = 0.00。
        """
        n = 0
        for (px, py) in SELF_ORB_DOTS:
            half = int(SELF_ORB_HALF * min(self.sx, self.sy))
            cx, cy = int(px * self.sx), int(py * self.sy)
            P = img[max(0, cy - half):cy + half + 1, max(0, cx - half):cx + half + 1]
            if P.size == 0:
                continue
            r = P[:, :, 0].astype(np.int16)
            g = P[:, :, 1].astype(np.int16)
            b = P[:, :, 2].astype(np.int16)
            orange = (r > 200) & (g > 60) & (g < 190) & (b < 90)
            if float(orange.mean()) > 0.30:
                n += 1
        return n

    def chakra_opp(self, img):
        """对手奥义点（0..4）—— 右上 4 枚橙金菱形，按平均亮度判亮灭

        标定（2026-11-02）：灭 ≈ 64~75，亮 ≈ 131~173 → 阈值 105。
        旧的「橙色占比 > 0.18」判据在菱形偏暗时会漏判（实测敌方满 4 点却读到 3）。
        """
        n = 0
        half = int(14 * min(self.sx, self.sy))
        for (px, py) in CHAKRA_PIPS:
            cx, cy = int(px * self.sx), int(py * self.sy)
            P = img[max(0, cy - half):cy + half, max(0, cx - half):cx + half]
            if P.size == 0:
                continue
            L = (P[:, :, 0].astype(np.float32) * 0.299
                 + P[:, :, 1].astype(np.float32) * 0.587
                 + P[:, :, 2].astype(np.float32) * 0.114)
            if float(L.mean()) > 105.0:
                n += 1
        return n

    def btn_features(self, img, name):
        """
        单个按钮的原始特征 (sat, grey, yellow)。

        中心区 30px 的饱和度均值 / 整圆 46px 的灰雾占比 / 黄色倒计时像素占比。
        区域越界时返回 (None, None, None)。
        """
        i = BTN_NAMES.index(name)
        k = min(self.sx, self.sy)
        rc = max(4, int(30 * k))
        rr = max(6, int(46 * k))
        cx, cy = BTN[i]
        px, py = int(cx * self.sx), int(cy * self.sy)
        Q = img[max(0, py - rr):py + rr, max(0, px - rc):px + rc]
        if Q.size == 0:
            return None, None, None
        qs = Q.max(axis=2).astype(np.int16) - Q.min(axis=2).astype(np.int16)
        ql = Q.mean(axis=2)
        sat = float(qs.mean())
        grey = float(((qs < 45) & (ql > 55) & (ql < 150)).mean())
        r_, g_, b_ = Q[:, :, 0], Q[:, :, 1], Q[:, :, 2]
        yellow = float(((r_ > 170) & (g_ > 140) & (b_ < 120)).mean())
        return sat, grey, yellow

    def _item_cd(self, img, pos):
        """
        道具位是否在冷却。返回 0=可用 / 1=冷却。

        判据只看**圆盘内圈的亮度**（半径 0..0.55R 的圆），不看方框：
        方框四角吃进背景，会把不同分辨率/不同场景的读数搅在一起。
        用圆是因为道具图标本身就是圆的，圆心采样天然对齐。

        用中位数而不是均值：图标边缘有描边和高光，均值被极值拉偏。

        阈值 75 来自实测（2560x1440 与 1280x720 读数一致，说明按比例缩放是对的）：
            通灵可用 med = 15.0（深色底）→ 这个是「可用」的低亮情形，
                所以单看亮度会误判，必须配合饱和度一起判。
        见 _item_ready 的组合判据。
        """
        k = min(self.sx, self.sy)
        R = max(10, int(52 * k))
        cx, cy = int(pos[0] * self.sx), int(pos[1] * self.sy)
        y, x = np.ogrid[-R:R, -R:R]
        disk = (x * x + y * y) <= (R * 0.62) ** 2
        y0, y1 = max(0, cy - R), cy + R
        x0, x1 = max(0, cx - R), cx + R
        Q = img[y0:y1, x0:x1]
        if Q.size == 0:
            return 1
        # 裁剪后 disk 需要同步裁
        dy0, dx0 = y0 - (cy - R), x0 - (cx - R)
        d = disk[dy0:dy0 + Q.shape[0], dx0:dx0 + Q.shape[1]]
        if d.sum() < 20:
            return 1
        px = Q[d]
        lum = float(np.median(px.mean(axis=1)))
        sat = float(np.median(px.max(axis=1).astype(np.int16)
                              - px.min(axis=1).astype(np.int16)))
        # 可用 = 亮 或 有颜色（图标本体）；冷却 = 暗且发灰（统一的冷却罩）
        ready = (lum >= 75.0) or (sat >= 45.0)
        return 0 if ready else 1

    def items(self, img):
        """{"summon": 0|1, "scroll": 0|1} —— 0=可用，与 buttons() 同语义。"""
        return {
            "summon": self._item_cd(img, SUMMON_POS),
            "scroll": self._item_cd(img, SCROLL_POS),
        }

    def buttons(self, img):
        """
        {name: 0=可用 1=冷却}

        阈值全部来自 calibrate_buttons.py 的实测标定（models/btn_calib.json）。
        写死的 grey>0.35 曾经让 skill1 永远「可用」（它 CD 时 grey 只有 0.26），
        策略据此对着冷却中的键猛按，看起来就像「技能放不出来」。

        每个按钮的判据不同，所以按名字查表，而不是共用一条阈值。
        """
        out = {}
        for i, name in enumerate(BTN_NAMES):
            sat, grey, yellow = self.btn_features(img, name)
            if sat is None:
                out[name] = 1
                continue

            if name == "attack":
                out[name] = 0
                continue

            th = self.btn_cd_thresh(name)
            if yellow > th["yellow"]:
                out[name] = 1
                continue
            if grey > th["grey"]:
                out[name] = 1
                continue
            base = self.btn_sat_base(name)
            if base > 0 and sat < base * th["sat_ratio"]:
                out[name] = 1
                continue
            out[name] = 0
        return out

    def btn_cd_thresh(self, name):
        """取该按钮的冷却判别阈值（标定缺失时退回保守默认）"""
        c = self.calib.get(name) if isinstance(self.calib, dict) else None
        if c:
            return dict(yellow=c.get("yellow_thresh", 0.03),
                        grey=c.get("grey_thresh", 0.32),
                        sat_ratio=c.get("sat_thresh", 0.72))
        return dict(yellow=0.03, grey=0.32, sat_ratio=0.72)

    def btn_sat_base(self, name):
        """该按钮「就绪」时的饱和度基线"""
        c = self.calib.get(name) if isinstance(self.calib, dict) else None
        return float(c.get("sat_base", 0.0)) if c else 0.0

    def positions(self, img):
        """
        返回 (self_pos, opp_pos, dist)（归一化到图幅）。

        实现已换成「脚下光环」定位（`nrt_ring`）。旧的亮度和列投影方案为什么不能用：
        `FIELD.x1=2400` 把右侧技能按钮列框了进去，按钮的强饱和圆环被当成对手，
        于是 `dist` 恒为 0.63，策略一直往前冲（用户 m03193 指出「你都没瞄准」）。

        光环方案：我方=青色环、对手=橙红环，限制在战场 ROI 内，用行密度峰值找中心。
        对手出画时 opp_pos=None（这是要的信号，不是故障）。
        """
        loc = nrt_ring.locate(img)
        return loc.get("self_pos"), loc.get("opp_pos"), loc.get("dist")

    def locate(self, img):
        """完整的光环定位结果（含像素坐标与 aim 方向），供瞄准逻辑用。"""
        return nrt_ring.locate(img)

    def state(self, img):
        hs, ho = self.hp(img)
        sp, op, dist = self.positions(img)
        return {
            "hp_self": hs,
            "hp_opp": ho,
            "chakra_self": self.chakra_self(img),
            "chakra_opp": self.chakra_opp(img),
            "btn_cd": self.buttons(img),
            "item_cd": self.items(img),
            "self_pos": sp,
            "opp_pos": op,
            "dist": dist,
        }


def numeric32(st):
    """
    状态 → 32 维 float32 向量。**这个布局是全项目唯一的契约**：
      [0]  hp_self        [1]  hp_opp        [2]  chakra_self
      [3]  chakra_opp/4   [4..8] 按钮就绪(1=可用)
      [9]  self_x         [10] self_y        [11] opp_x
      [12] opp_y          [13] dist          [14] facing(1=对手在右)
      [15] 通灵就绪       [16] 密卷就绪
      [17..31] 保留 0
    """
    v = np.zeros(NUMERIC_DIM, np.float32)
    v[0] = st.get("hp_self") or 0.0
    v[1] = st.get("hp_opp") or 0.0
    v[2] = st.get("chakra_self") or 0.0
    v[3] = (st.get("chakra_opp") or 0) / 4.0
    cd = st.get("btn_cd") or {}
    for i, k in enumerate(BTN_NAMES):
        v[4 + i] = 1.0 if cd.get(k) == 0 else 0.0
    sp = st.get("self_pos") or [0.5, 0.9]
    op = st.get("opp_pos") or [0.5, 0.9]
    v[9], v[10] = sp[0], sp[1]
    v[11], v[12] = op[0], op[1]
    v[13] = st.get("dist") or 0.0
    v[14] = 1.0 if op[0] > sp[0] else 0.0
    # [15][16] 用原本保留的位。放在这里而不是插进 [4..8]，是为了不破坏
    # 已录制的示范数据（旧数据这两维恒 0，等价于「当时没看到道具可用」，
    # 而旧数据里也确实从没用过通灵/密卷，语义一致）。
    it = st.get("item_cd") or {}
    v[15] = 1.0 if it.get("summon") == 0 else 0.0
    v[16] = 1.0 if it.get("scroll") == 0 else 0.0
    return v
