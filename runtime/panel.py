"""训练场控制面板的权威坐标（2560x1440，2026-11-02 用白色文字簇检测定出的真值）

    第一行 y=290  伤害统计(147) 敌人攻击(389) 无尽火力(629) 关闭暴击(871) 禁止回复(1167)
    第二行 y=390  普攻(175)     技能一(478)   技能二(783)    奥义(1087)
    第三行 y=490  通灵(174)     秘卷(478)     替身(781)      改变敌人位置(1085)

**踩过的坑**：早先记的 奥义=(882,395) 落在「奥义」框左侧空隙里，点了等于点空白 ——
这就是「放奥义什么都没变」的原因。上一版 805 也是错位。用这份坐标（白色文字簇实测）。

开关态判据（蓝描边）：取 `im[y-14:y+14, x-52:x+52]`，
`(b>170)&(g>110)&(r<150)` 的均值 > 0.05 即「开」。

**性能（2026-11-03 改）**：原来 `R.grab()` 走 PNG，一次 4.2 s，`set_switch` 要 12 s。
现在改走 `fastshot.grab_rows`（raw + tail/head，0.25 s），`set_switch` 降到 ~2 s。
"""
import time

import fastshot as FS
import relaunch as R

OPEN = (72, 504)
CLOSE = (1344, 392)

# ★ 2026-12-11 实测修正：旧值 290/390/490 全部偏上约 105 px。
#   实证（.tmp/_pnl.png 白色文字簇检测 + 目视裁剪）：
#     y≈299 「练习操作 / 记录操作」页签行 —— 点 y=290 只会切页签，碰不到任何开关
#     y≈395 开关行：伤害统计(147) 敌人攻击(389) 无尽火力(629) 关闭暴击(871) 禁止回复(1167)
#     y≈491 按钮行：普攻(175) 技能一(478) 技能二(783) 奥义(1087)
#     y≈597 按钮行：通灵(174) 秘卷(478) 替身(781) 改变敌人位置(1085)
#   x 坐标原来是对的（文字簇中心逐个核对），只有 y 错。
ROW1 = 395
ROW2 = 491
ROW3 = 597

SW_DMG_STAT = (147, ROW1)
SW_ENEMY_ATK = (389, ROW1)
SW_INF_FIRE = (629, ROW1)
SW_NO_CRIT = (871, ROW1)
SW_NO_REGEN = (1167, ROW1)

BTN_ATTACK = (175, ROW2)
BTN_SKILL1 = (478, ROW2)
BTN_SKILL2 = (783, ROW2)
BTN_ULT = (1087, ROW2)

BTN_SUMMON_SKILL = (174, ROW3)
BTN_SCROLL = (478, ROW3)
BTN_SUBSTITUTE = (781, ROW3)
BTN_MOVE_ENEMY = (1085, ROW3)

BUTTONS = {
    "普攻": BTN_ATTACK,
    "技能一": BTN_SKILL1,
    "技能二": BTN_SKILL2,
    "奥义": BTN_ULT,
    "通灵": BTN_SUMMON_SKILL,
    "秘卷": BTN_SCROLL,
    "替身": BTN_SUBSTITUTE,
    "改变敌人位置": BTN_MOVE_ENEMY,
    "召唤": BTN_MOVE_ENEMY,
}

# HUD 上的按钮（不在面板里）
HUD_RESET = (1024, 88)
HUD_ATTACK = (2224, 1168)
HUD_SKILL1 = (2064, 1264)
HUD_SKILL2 = (2024, 992)
HUD_SKILL3 = (2288, 904)
HUD_SUBSTITUTE = (1960, 1180)


def _row_band(y):
    return (y - 14, y + 14)


def blue(im, x, y, half=52, hh=14):
    """im 可以是整幅 ndarray（老用法），也可以是 fastshot 的窄带行块。"""
    if im.shape[0] <= 2 * hh + 1:
        return _blue_band(im, x, y, half, hh, y - hh)
    c = im[y - hh:y + hh, x - half:x + half, :3].astype(int)
    return float(((c[:, :, 0] > 170) & (c[:, :, 1] > 110) & (c[:, :, 2] < 150)).mean())


def _blue_band(band, x, y, half, hh, band_y0):
    r0 = max(0, y - hh - band_y0)
    r1 = min(band.shape[0], y + hh - band_y0)
    if r1 <= r0:
        return 0.0
    c = band[r0:r1, x - half:x + half, :3].astype(int)
    return float(((c[:, :, 0] > 170) & (c[:, :, 1] > 110) & (c[:, :, 2] < 150)).mean())


def switch_value(pos):
    """读一个开关的蓝色占比（0.25 s）。"""
    x, y = pos
    y0, y1 = _row_band(y)
    band = FS.grab_rows(y0, y1)
    return _blue_band(band, x, y, 52, 14, y0)


def is_on(pos):
    return switch_value(pos) > 0.05


def set_switch(pos, want, verbose=True):
    """幂等地把开关设成 want（开/关）。约 2 s（旧实现 12 s）。"""
    R.tap(*OPEN, wait=0.5)
    cur = is_on(pos)
    changed = cur != want
    if changed:
        R.tap(*pos, wait=0.5)
        cur = is_on(pos)
        if verbose:
            print("  开关 %s → %s（%.3f）" % (str(pos), "开" if cur else "关", switch_value(pos)))
    elif verbose:
        print("  开关 %s 已是 %s" % (str(pos), "开" if cur else "关"))
    R.tap(*CLOSE, wait=0.4)
    return changed


def cast(name, wait_after=0.9):
    """开面板 → 点按钮 → 关面板"""
    R.tap(*OPEN, wait=0.6)
    R.tap(*BUTTONS[name], wait=wait_after)
    R.tap(*CLOSE, wait=0.4)


def summon_enemy():
    """把对手传送到自机身边（保证技能能命中）"""
    R.tap(*OPEN, wait=0.5)
    R.tap(*BTN_MOVE_ENEMY, wait=0.6)
    R.tap(*CLOSE, wait=0.4)
