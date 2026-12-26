# -*- coding: utf-8 -*-
"""ui_cd.py —— 技能 CD 的 **UI 子精灵层真值**（灰置 / 倒计时数字 / 充能点）

老板口径（2026-11-15）：
    灰置代表 cd 中，数字代表冷却时间，充能点 = 另类的技能 CD 机制。

对应 il2cpp 结构（KiHan_dump.cs）：
    灰置    UISprite.mIsGray@0x160 / UIWidget.mColor@0x84
            SpellCooldown.cooldownSprite@0x28（CD 遮罩）
    数字    UILabel.mText@0x168 / SpellCooldown.cooldownLabel@0x30
    充能点  SpellCooldown.spellPointsSprite@0x38 / spellPointsGraySprite@0x40
            SkillEpComponent m_maxCount@0x40 / m_currCount@0x44 / m_showCooldown@0x48
    槽容器  BattleUISkillComponent ss1..ss10@0x38~0x80
            PASBattleUISkillComponent ss1..ss6@0x38~0x60（练习场，字段偏移不同）

★ 为什么走视觉层：本轮实机证明
  · il2cpp klass 全部定位成功（SpellCooldown/SpellSlot/UISprite/UILabel/SkillEpComponent）
  · 但 5GB 堆扫 obj+0==klass 实例数 = 0（MonoBehaviour 托管壳不在常规 GC 堆）
  · 锚点反查（ItemSkill/PlayerModel/actor）427 处命中里无 UI 组件对象
  → 内存侧读不到，改从 UI 呈现层直接取游戏显示给玩家的那一份真值。

坐标：device/nrtact.c 2026-11-03 重标定（2560x1440 基准），
      旧 tools/nrt_state.py 的 BTN 是 11-01 值，偏 64~104px 且缺通灵/秘卷。

用法：
    py -3.15 runtime/_ui_cd_read.py                 # adb 抓一帧 → 打印 JSON
    from ui_cd import read_ui_cd; d = read_ui_cd(img)
"""
import numpy as np

REF_W, REF_H = 2560, 1440

# slot -> (逻辑 x, 逻辑 y, 半径)。7 槽，含通灵/秘卷（旧表只有 5 槽）
BTN = {
    "attack":  (2289, 1182, 96),
    "skill1":  (2002, 1280, 92),
    "skill2":  (2035,  993, 92),
    "skill3":  (2303,  869, 92),
    "sub":     (1734, 1288, 86),
    "summon":  (2303,  345, 78),
    "scroll":  (2303,  587, 78),
}
SLOT_ORDER = ("skill1", "skill2", "skill3", "sub", "summon", "scroll", "attack")

# ui 槽名 -> panel_stats.CD_ORDER 槽名
UI_TO_CD = {"attack": "attack", "skill1": "skill1", "skill2": "skill2",
            "skill3": "skill3", "sub": "sub", "summon": "summon",
            "scroll": "scroll"}


def _geom(img, slot):
    h, w = img.shape[:2]
    sx, sy = w / REF_W, h / REF_H
    k = min(sx, sy)
    x, y, r = BTN[slot]
    return int(x * sx), int(y * sy), int(r * k), k


def _crop(img, cx, cy, r):
    return img[max(0, cy - r):cy + r, max(0, cx - r):cx + r]


def features(img, slot):
    """(中心饱和度, 灰雾占比, 黄字占比, 黄字连通域字符框列表)

    灰雾 = 低饱和 + 中等亮度（游戏画「不可用」的罩）
    黄字 = CD 倒计时数字（R>170 G>140 B<120）
    """
    cx, cy, r, k = _geom(img, slot)
    Q = _crop(img, cx, cy, r).astype(np.int16)
    if Q.size == 0:
        return 0.0, 0.0, 0.0, []
    rc = int(0.45 * r)
    P = _crop(img, cx, cy, rc).astype(np.int16)
    sat = float((P.max(axis=2) - P.min(axis=2)).mean()) if P.size else 0.0
    qs = Q.max(axis=2) - Q.min(axis=2)
    ql = Q.mean(axis=2)
    grey = float(((qs < 45) & (ql > 55) & (ql < 150)).mean())
    R, G, B = Q[:, :, 0], Q[:, :, 1], Q[:, :, 2]
    ymask = ((R > 170) & (G > 140) & (B < 120))
    yellow = float(ymask.mean())
    chars = []
    try:
        import cv2
        n, lab, stats, cent = cv2.connectedComponentsWithStats(
            ymask.astype(np.uint8) * 255, 8)
        for s in stats[1:]:
            x0, y0, bw, bh, area = int(s[0]), int(s[1]), int(s[2]), int(s[3]), int(s[4])
            # CD 数字：字符高 12~40px、宽 5~30px、面积 >= 12
            if area >= 12 and 8 <= bh <= 44 and 3 <= bw <= 34 and bh >= bw * 0.8:
                chars.append({"x": x0, "y": y0, "w": bw, "h": bh, "px": area})
    except Exception:
        pass
    chars.sort(key=lambda c: c["x"])
    return round(sat, 2), round(grey, 4), round(yellow, 4), chars


def charge_pips(img, slot):
    """充能点：按钮外环/下方的小圆形亮点（亮=可用，灰=已用）。

    SkillEpComponent 的 lstEpGo / lstEpOnGo 对应这些子精灵；
    m_currCount / m_maxCount 是内存真值，这里是它的视觉等价。
    返回 (亮点数, 总点数, 候选框列表)。位置按环形搜索，便于按实际 UI 再标定。
    """
    cx, cy, r, k = _geom(img, slot)
    pad = int(1.9 * r)
    Q = _crop(img, cx, cy, pad).astype(np.int16)
    if Q.size == 0:
        return 0, 0, []
    # 只看按钮外圈（排除按钮本体）
    hh, ww = Q.shape[:2]
    yy, xx = np.ogrid[:hh, :ww]
    dcx, dcy = ww / 2.0, hh / 2.0
    ring = (((yy - dcy) ** 2 + (xx - dcx) ** 2) > (r * 1.05) ** 2) & \
           (((yy - dcy) ** 2 + (xx - dcx) ** 2) < (r * 1.85) ** 2)
    mx = Q.max(axis=2)
    mn = Q.min(axis=2)
    lum = Q.mean(axis=2)
    bright = (lum > 150) & ((mx - mn) > 40)          # 亮点：亮且有颜色
    dim = (lum > 60) & (lum < 150) & ((mx - mn) < 55)  # 灰点：中等亮度低饱和
    cand = []
    try:
        import cv2
        for tag, mask in (("on", bright & ring), ("off", dim & ring)):
            n, lab, stats, cent = cv2.connectedComponentsWithStats(
                mask.astype(np.uint8) * 255, 8)
            for s in stats[1:]:
                x0, y0, bw, bh, area = (int(v) for v in s[:5])
                # 小圆点：直径 6~26px、近圆、面积够
                if 20 <= area <= 500 and 5 <= bw <= 30 and 5 <= bh <= 30 \
                        and 0.55 <= bw / max(1, bh) <= 1.8:
                    cand.append({"tag": tag, "x": x0, "y": y0,
                                 "w": bw, "h": bh, "px": area})
    except Exception:
        pass
    cand.sort(key=lambda c: (c["y"], c["x"]))
    on = sum(1 for c in cand if c["tag"] == "on")
    return on, len(cand), cand


def read_ui_cd(img):
    """一帧画面 → 每槽 UI 真值。

    返回 {slot: {
        ready, grey, yellow, sat,
        n_digits, digit_boxes,      # 黄字数字字符数 + bbox（OCR 后端可选）
        charge_on, charge_total,    # 充能点（另类 CD 机制）
        cd,                         # 0=就绪 1=CD中/充能耗尽
    }}
    """
    out = {}
    for slot in SLOT_ORDER:
        sat, grey, yellow, chars = features(img, slot)
        on, tot, pips = charge_pips(img, slot)
        # 普攻键本身是黄色大圆，不算 CD
        if slot == "attack":
            cd = 0
        else:
            cd = 1 if (yellow > 0.03 or grey > 0.35) else 0
        # 充能型：有充能点机制时，点数耗尽也算不可用
        if tot >= 2 and on == 0:
            cd = 1
        out[slot] = {
            "ready": 1 - cd,
            "cd": cd,
            "sat": sat, "grey": grey, "yellow": yellow,
            "n_digits": len(chars), "digit_boxes": chars,
            "charge_on": on, "charge_total": tot, "charge_pips": pips,
        }
    return out


def to_cd_entries(ui):
    """转成 panel_stats.read_cd_v2 可覆盖的 {cd_slot: {...}} 骨架。

    remain 由调用方按「黄字出现→消失」的时长累加（见 ui_cd_tracker），
    这里只给 ready/total 的 UI 判据与 src 标记。
    """
    out = {}
    for s, e in ui.items():
        k = UI_TO_CD.get(s)
        if not k:
            continue
        out[k] = {
            "src": "ui", "ready": bool(e["ready"]),
            "grey": e["grey"], "yellow": e["yellow"],
            "n_digits": e["n_digits"],
            "charge_on": e["charge_on"], "charge_total": e["charge_total"],
        }
    return out
