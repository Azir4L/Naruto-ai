"""
human_rec.py —— 采集真人示范（用户自己打，我们只记录）

用户的话（2026-11-02）：
    要不这样，你看我打两把，直接学习我的战斗数据，能不能让你更快训练?

能，而且是当前最值得做的事。原因很直接：现有示范全是我写的规则在打
（bot_rule / hunt），再像也只有规则的表达力；真人示范里有试探、骗替身、
抓后摇、资源取舍这些规则写不出来的东西，而这正是「策略博弈」的部分。

-------------------------------------------------------------------------------
关键难点：动作从哪来
-------------------------------------------------------------------------------
之前所有动作都是「我下发 act1 N」，所以动作标签是免费的。现在动作由用户的
手打出来，只能去观测。三条路都试过：

  1. adb shell input tap    → 走 InputManager 注入，不落 /dev/input（getevent 零行）
  2. 直接点 MuMu 窗口       → guest 里 event4/event8 都零行，但游戏画面确实变了
  3. 读自己造的 uinput 设备 → 只能读到自己注入的东西，读不到玩家的手

所以只能在**宿主侧抓鼠标**。MuMu 把窗口内点击转成触摸送进 guest，那么
「窗口坐标 → 游戏逻辑坐标」必然是一条线性映射，反着用就能还原用户点在哪。
实测已验证这条映射（含上下黑边补偿，见 mumu_win.content_rect）。

-------------------------------------------------------------------------------
2026-12-07 补上的缺口：光采鼠标等于什么都没采到
-------------------------------------------------------------------------------
实测用户「打两分钟」时鼠标只按下 1 次，画面里却有几十次技能命中 —— 手在
**键盘**上，模拟器的按键映射把按键翻成 guest 里的触摸。所以 main() 现在同时起
KeyTracker（轮询 GetAsyncKeyState），把 (t, vk) 事件经 keys_to_actions()
变成 (t, action_idx)，再和鼠标 clicks 合并后一起交给 to_actions()。

keymap 是 {vk_name: action_index}（vk_name 用 mumu_win.vk_name()），优先级：
    --keymap 参数  >  models/pain_keymap.json  >  自动解析雷电 .kmp
解析器在本文件（parse_kmp / resolve_keymap），读 keyboardMappings：
description 里的「普通攻击/技能1/技能2/技能3/替身/通灵/密卷」是主判据，
没描述的空曲线用「描述锚点拟合出的仿射」投到游戏坐标再 classify_click 反查，
ClassKeyboardDisc 是 WASD 摇杆，四个方向键落到 8 向里的 N/E/S/W。
注意 .kmp 的 x,y **不是** 2560x1440（实测普攻落在 8940,8205，画布约 10000
见方），所以必须先描述匹配 / 仿射投影，不能直接当游戏坐标用。

-------------------------------------------------------------------------------
采集流程
-------------------------------------------------------------------------------
  1. 高频轮询鼠标（默认 250Hz）记录按下/抬起时刻与位置
  2. 同时用 nrtvideo.VideoStream 抓画面（~80fps）
  3. 按时间戳把点击对齐到最近的一帧
  4. 点击位置 → 动作索引：
       落在某按钮半径内  → 该按钮的单键动作
       落在摇杆圈内      → 按偏移方向判 8 向（拖动则持续记录）
       两个按钮间隔<150ms → 合并成一个连招动作（这就是游戏里的「划」）
  5. 输出与 train_bc 完全兼容的 npz

-------------------------------------------------------------------------------
用法（用户在 MuMu 窗口里正常打，不要碰其他窗口）
-------------------------------------------------------------------------------
    py human_rec.py --seconds 120 --out ../train/data/demos/human01.npz
    py human_rec.py --seconds 60 --dry-run     # 只打印识别到的动作，不存盘

打完之后：
    py remap_actions.py --src data/demos --dst data/demos_v4   # 若混入旧 20 维数据
    py train_bc.py --data data/demos_v4 --epochs 60 --out ckpt/bc_human.pt
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import subprocess
import sys
import threading
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mumu_win as MW
try:
    from . import nrt_actions as A
    from .nrt_obs import StateExtractor, numeric32
except ImportError:
    import nrt_actions as A
    from nrt_obs import StateExtractor, numeric32
# 注意：nrtvideo 故意不在这里 import —— 它在 import 时就把 ADB / SERIAL
# 固化成模块常量（默认写死 MuMu 的 127.0.0.1:16416），必须先探测设备号、
# 把 NRT_ADB / NRT_SERIAL 写进环境变量，再 import 它。见 _setup_video_env()

# ---- 按钮几何（与 device/nrtact.c 的 nrt_btn_pos 保持同一份数据）----
BTN_GAME = {
    "attack":    (2340, 1200),
    "skill1":    (2115, 1285),
    "skill2":    (2013, 1070),
    "skill3":    (2285,  900),
    "substitute":(1682, 1255),
    "summon":    (2400,  344),
    "scroll":    (2407,  600),
}
BTN_ACTION = {
    "attack": A.ATTACK, "skill1": A.SKILL1, "skill2": A.SKILL2,
    "skill3": A.SKILL3, "substitute": A.SUB,
    "summon": A.SUMMON, "scroll": A.SCROLL,
}
# 命中半径：按钮直径 70~160px，取半径的 0.75 倍做容差，超出就算误触
BTN_RADIUS = {
    "attack": 120, "skill1": 105, "skill2": 95, "skill3": 100,
    "substitute": 70, "summon": 85, "scroll": 85,
}

STICK_C = (400, 1120)
STICK_R = 150

# 「划」的合并窗口：两个按钮按下间隔小于这个值就算一次派生技
# （实测可行窗口 90~160ms，取 150 作为判定上限）
COMBO_WINDOW = 0.150

# 动作在时间轴上占多长（2026-12-07 加）。
# 原先的对齐是「每帧取上一个动作」，一个按键会一直挂到下一个按键为止 ——
# 实测 14 次按键里 1 次 E 被标成 154 帧（5 秒），标签被稀释成假持续动作。
# 现在每条动作只覆盖 [t, t+时长]：
#   * 键盘动作有真实 down→up 时长（keys_to_actions 第 4 位）
#   * 鼠标点击拿不到时长，用 ACT_HOLD；连招整体略长一点
# 上限 ACT_HOLD_MAX 防住「按住方向键 5 秒」把一整段全标成移动。
ACT_HOLD = 0.30
ACT_HOLD_MAX = 1.20        # 出招类（普攻/技能/替身/通灵/密卷）
ACT_HOLD_MAX_MOVE = 4.00   # 走位类（0..7）：按住方向键就该持续走，不能 1.2s 就断
# 一次点按至少占这么久。实测 20 fps（14 秒 288 帧）下，0.05 s 的按键
# 有大约一半概率整帧落在两帧之间 → 动作被吞掉（实测 14 次按键里 skill1/
# skill2 直接 0 帧）。真人按一下也在 80~150 ms，所以下限给 0.10 s。
ACT_HOLD_MIN_TAP = 0.10

COMBO_OF = {}
for _i, (_a, _b) in enumerate(A.COMBO_PAIRS):
    COMBO_OF[(_a, _b)] = A.FIRST_COMBO + _i


def log(msg):
    print(msg, flush=True)


def _adb_devices(adb):
    """adb devices → 在线设备号列表（失败返回 []）。"""
    try:
        out = subprocess.run([adb, "devices"], capture_output=True,
                             text=True, timeout=8)
    except Exception:
        return []
    devs = []
    for line in (out.stdout or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devs.append(parts[0])
    return devs


def _setup_video_env():
    """
    import nrtvideo 之前把 ADB / SERIAL 补进环境变量。

    为什么必须做：nrtvideo.py 在**模块级**读 os.environ["NRT_SERIAL"]，
    默认 127.0.0.1:16416（MuMu）。2026-12-07 宿主换成雷电 14，设备号是
    emulator-5554，不改环境变量 next_frame() 会永远返回 (None, None)，
    主循环第一帧就崩在 ext.state(None) 上。
    """
    if not os.environ.get("NRT_ADB"):
        for cand in (r"D:/MuMu Player 12/nx_main/adb.exe",
                     r"D:/MuMu Player 12/shell/adb.exe"):
            if os.path.exists(cand):
                os.environ["NRT_ADB"] = cand
                break
    adb = os.environ.get("NRT_ADB") or "adb"
    if not os.environ.get("NRT_SERIAL"):
        devs = _adb_devices(adb)
        if devs:
            os.environ["NRT_SERIAL"] = devs[0]
    log("视频通道：adb=%s  serial=%s" % (os.environ.get("NRT_ADB", "adb"),
                                        os.environ.get("NRT_SERIAL",
                                                       "(nrtvideo 默认)")))


def _video_stream_cls():
    """延迟 import VideoStream（必须在 _setup_video_env() 之后）。"""
    try:
        from .nrtvideo import VideoStream
    except ImportError:
        from nrtvideo import VideoStream
    return VideoStream


def classify_click(lx, ly):
    """
    游戏逻辑坐标 → ("btn", name) 或 ("stick", dir) 或 (None, None)。

    摇杆判定优先：摇杆圈在左下，和技能按钮不重叠；但摇杆的**拖动**会被
    当作持续输入而不是点击，所以这里只判「按下的位置」。
    """
    dx = lx - STICK_C[0]
    dy = ly - STICK_C[1]
    if dx * dx + dy * dy <= (STICK_R * 1.35) ** 2:
        if abs(dx) < 45 and abs(dy) < 45:
            return "still", A.STILL
        ang = np.degrees(np.arctan2(-dy, dx))
        idx = int(round((90 - ang) / 45)) % 8
        return "stick", idx

    best, best_d = None, 1e9
    for name, (bx, by) in BTN_GAME.items():
        d = ((lx - bx) ** 2 + (ly - by) ** 2) ** 0.5
        if d < best_d:
            best, best_d = name, d
    if best is not None and best_d <= BTN_RADIUS[best]:
        return "btn", best
    return None, None


class MouseTracker(threading.Thread):
    """
    后台线程高频采样鼠标。只在设备窗口是前台时记录，避免用户在别的窗口
    点东西也被算成游戏操作。
    """

    def __init__(self, hwnd, hz=250):
        super().__init__(daemon=True)
        self.hwnd = hwnd
        self.dt = 1.0 / hz
        self.stop_flag = False
        self.clicks = []          # [(t, kind, value, gx, gy)]
        self.down = False
        self.down_pos = None
        self.down_t = None
        self.moves = []           # 摇杆拖动轨迹 [(t, gx, gy)]
        self.samples = 0
        self.in_window = 0
        self.t0 = None            # 线程启动的 epoch 秒（对齐视频帧做相对时间用）

    def run(self):
        self.t0 = time.time()
        while not self.stop_flag:
            t = time.time()
            try:
                hx, hy = MW.cursor_pos()
                gx, gy = MW.host_to_game(self.hwnd, hx, hy)
                pressed = MW.button_down(MW.VK_LBUTTON)
                inside = MW.is_foreground(self.hwnd)
                self.samples += 1
                if inside:
                    self.in_window += 1

                if pressed and not self.down:
                    self.down = True
                    self.down_pos = (gx, gy)
                    self.down_t = t
                    if inside:
                        self.clicks.append([t, "down", None, gx, gy])
                elif pressed and self.down:
                    # 按住时记录轨迹（摇杆）
                    if inside and self.down_pos:
                        if abs(gx - self.down_pos[0]) + abs(gy - self.down_pos[1]) > 12:
                            self.moves.append([t, gx, gy])
                elif (not pressed) and self.down:
                    self.down = False
                    if inside and self.down_pos:
                        self.clicks.append([t, "up", None, self.down_pos[0], self.down_pos[1]])
                        dur = t - self.down_t
                        self.clicks[-1].append(dur)
            except Exception:
                pass
            time.sleep(self.dt)

    def stop(self):
        self.stop_flag = True


class KeyTracker(threading.Thread):
    """
    后台线程高频轮询键盘。

    为什么必须有它：实测用户「打两把」那 120 秒里，鼠标只按下过 1 次，
    却是几十次技能命中 —— 说明手在键盘上（MuMu 的按键映射把键翻成触摸）。
    只采鼠标等于什么都没采到。

    GetAsyncKeyState 能读到真实按键：用 keybd_event 注入 J/K 后轮询正常
    捕获到 0x4A/0x4B 的 down/up。注意 PowerShell 的 SendKeys **不会**产生
    可被 GetAsyncKeyState 观察到的状态，别用它做自测。

    只在设备窗口是前台时记录，避免用户在别的窗口打字被算成游戏操作。
    """

    def __init__(self, hwnd, hz=250, codes=None):
        super().__init__(daemon=True)
        self.hwnd = hwnd
        self.dt = 1.0 / hz
        self.codes = codes
        self.stop_flag = False
        self.events = []      # [[t, "down"|"up", vk, name]]
        self.current = set()
        self.samples = 0
        self.inside_samples = 0
        self.t0 = None            # 线程启动的 epoch 秒（对齐视频帧做相对时间用）

    def run(self):
        self.t0 = time.time()
        prev = set()
        while not self.stop_flag:
            t = time.time()
            try:
                inside = MW.is_foreground(self.hwnd)
                cur = MW.scan_keys(self.codes) if inside else set()
                self.samples += 1
                if inside:
                    self.inside_samples += 1
                for c in cur - prev:
                    self.events.append([t, "down", c, MW.vk_name(c)])
                for c in prev - cur:
                    self.events.append([t, "up", c, MW.vk_name(c)])
                prev = cur
                self.current = cur
            except Exception:
                pass
            time.sleep(self.dt)

    def stop(self):
        self.stop_flag = True


def keys_to_actions(events, keymap, min_gap=0.045):
    """
    键盘事件 → [(t, action, note)]。

    keymap: {vk_name: action_index}。没映射的键忽略（比如 Esc/回车）。

    min_gap 用来去抖：按住不放时 Windows 会自动重复（autorepeat），
    这里只用「第一次 down」，直到 up 之后才允许下一次触发 —— 这样
    「按住 J 不放」只算一次攻击，符合游戏里长按不会连打的直觉。
    """
    out = []
    held = {}          # vk -> (down_t, action, name)
    for t, kind, vk, name in events:
        if kind == "down":
            if vk in held:
                continue
            a = keymap.get(name)
            held[vk] = (t, a, name)
            if a is not None:
                out.append([t, a, "key:" + name, None])   # 第 4 位=按住时长，up 时补
        else:
            got = held.pop(vk, None)
            if got is not None and got[1] is not None:
                dur = max(0.02, t - got[0])
                # 回溯补上时长（同一个动作在这一轮里只出现一次）
                for s in reversed(out):
                    if s[1] == got[1] and s[0] == got[0]:
                        s[3] = dur
                        break
    return [tuple(s) for s in out]


# ===================== 键位表解析（2026-12-07） =====================
#
# 输出格式统一为 {vk_name: action_index}，vk_name 用 mumu_win.vk_name()，
# 与 keys_to_actions() 的签名一致。优先级：
#     --keymap <path>  >  models/pain_keymap.json  >  自动解析雷电 .kmp
#
# 为什么不能直接拿 .kmp 的 x,y 当游戏坐标：实测 (1).kmp 里「普通攻击」落在
# (8940,8205)、「暂停」落在 (9751,333)，而游戏逻辑坐标只有 2560x1440 ——
# kmp 用的是 LDPlayer 自己的画布（约 10000 见方），不是 2560x1440。所以解析
# 顺序是：
#   1. description 里的中文名（"普通攻击"/"技能1"/"替身"…）—— 主判据，最可靠
#   2. 没描述的空曲线：用「有描述锚点拟合出的仿射」投到游戏坐标，再走
#      classify_click() 反查按钮 / 摇杆 8 向
#   3. ClassKeyboardDisc 是 WASD 摇杆，四个方向键落到 8 向里的 N/E/S/W
HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(os.path.dirname(HERE), "models")
PAIN_KEYMAP = os.path.join(MODELS, "pain_keymap.json")

# 雷电 14 的自定义键位目录（.kmp 就是 JSON，按包名 + 分辨率命名）
KMP_DIRS = [r"D:\leidian\LDPlayer14\vms\customizeConfigs"]
KMP_GLOBS = ["com.tencent.KiHan*.kmp"]

# 描述关键词 → 动作。顺序有意义：先匹配「技能N」，再匹配「普攻」
KMP_DESC_RULES = [
    ("技能1", A.SKILL1), ("技能2", A.SKILL2), ("技能3", A.SKILL3),
    ("普通攻击", A.ATTACK), ("普攻", A.ATTACK),
    ("替身", A.SUB), ("通灵", A.SUMMON),
    ("密卷", A.SCROLL), ("秘卷", A.SCROLL),
]
# 这些描述不是战斗动作（子技能/暂停/表情/划动/地图穴/形态切换），直接丢
KMP_SKIP = ("子技能", "暂停", "表情", "划动", "穴", "切换", "模式", "变")

BTN_OF_ACTION = {v: k for k, v in BTN_ACTION.items()}


def desc_to_action(desc):
    """kmp 的 description → 动作索引；不认识返回 None。"""
    d = (desc or "").strip()
    if not d:
        return None
    for skip in KMP_SKIP:
        if skip in d:
            return None
    for kw, a in KMP_DESC_RULES:
        if kw in d:
            return a
    return None


def kmp_entry_center(m):
    """一条 keyboardMappings 的落点（kmp 画布坐标）。curve 取所有点的中心。"""
    d = m.get("data") or {}
    cv = d.get("curve")
    if isinstance(cv, list) and cv:
        xs = [p.get("x", 0) for p in cv if isinstance(p, dict)]
        ys = [p.get("y", 0) for p in cv if isinstance(p, dict)]
        if xs and ys:
            return float(sum(xs)) / len(xs), float(sum(ys)) / len(ys)
    for k in ("origin", "point"):
        p = d.get(k)
        if isinstance(p, dict) and "x" in p and "y" in p:
            return float(p["x"]), float(p["y"])
    return None


def load_kmp(path):
    with open(path, encoding="utf-8-sig") as f:
        doc = json.load(f)
    return doc.get("keyboardMappings") or []


def fit_kmp_affine(pairs):
    """
    [(kmp_xy, game_xy), ...] → (ax, bx, ay, by)，即
        x_game = ax * x_kmp + bx ,  y_game = ay * y_kmp + by
    锚点不足 2 个时退化成等比缩放（按 10000 画布估）。
    """
    def _fit(kv, gv, default_a):
        if len(kv) >= 2 and max(kv) > min(kv):
            a, b = np.polyfit(np.array(kv, dtype=float),
                              np.array(gv, dtype=float), 1)
            return float(a), float(b)
        if kv:
            return default_a, float(gv[0]) - default_a * float(kv[0])
        return default_a, 0.0

    kx = [p[0][0] for p in pairs]
    gx = [p[1][0] for p in pairs]
    ky = [p[0][1] for p in pairs]
    gy = [p[1][1] for p in pairs]
    ax, bx = _fit(kx, gx, MW.GAME_W / 10000.0)
    ay, by = _fit(ky, gy, MW.GAME_H / 10000.0)
    return ax, bx, ay, by


def kmp_to_game(pt, aff):
    ax, bx, ay, by = aff
    return ax * pt[0] + bx, ay * pt[1] + by


def coords_to_action(gx, gy):
    """游戏逻辑坐标 → 动作索引（按钮单键 / 摇杆 8 向），认不出返回 None。"""
    kind, val = classify_click(gx, gy)
    if kind == "btn":
        return BTN_ACTION[val]
    if kind == "stick":
        return int(val)
    return None


def parse_kmp(path):
    """
    .kmp → ({vk_name: action}, stats)。

    stats = {file, entries, by_desc, by_geom, wasd, miss}
    """
    maps = load_kmp(path)
    st = {"file": path, "entries": len(maps), "by_desc": 0,
          "by_geom": 0, "wasd": 0, "miss": 0}
    named, others, discs = [], [], []
    for m in maps:
        d = m.get("data") or {}
        cls = m.get("class") or ""
        if cls == "ClassKeyboardDisc":
            discs.append(d)
            continue
        vk = d.get("key")
        if not isinstance(vk, int) or isinstance(vk, bool):
            continue
        pt = kmp_entry_center(m)
        a = desc_to_action(d.get("description"))
        if a is not None:
            named.append((vk, a, pt, d.get("description") or ""))
        else:
            others.append((vk, pt, d.get("description") or "", cls))

    # 用「有名字的按钮」当锚点拟合 kmp 画布 → 游戏坐标
    anchors = [(pt, BTN_GAME[BTN_OF_ACTION[a]])
               for _, a, pt, _ in named
               if a in BTN_OF_ACTION and pt is not None]
    aff = fit_kmp_affine(anchors) if anchors else None

    keymap = {}
    for vk, a, pt, desc in named:
        keymap[MW.vk_name(vk)] = a
        st["by_desc"] += 1
    for vk, pt, desc, cls in others:
        a = None
        # 宏（ClassKeyboardMacros）的 origin 只是图标在画布上的位置，按下去
        # 是一串 touch 序列而不是某个按钮 —— 只有带描述的宏（通灵/密卷）才认，
        # 没描述的一律丢，否则数字键 1~5 这种「1+普攻」宏会被误记成技能1
        if cls != "ClassKeyboardMacros" and pt is not None and aff is not None:
            a = coords_to_action(*kmp_to_game(pt, aff))
        if a is None:
            st["miss"] += 1
            continue
        keymap[MW.vk_name(vk)] = a
        st["by_geom"] += 1
    # WASD 摇杆：上/右/下/左 → N/E/S/W（8 向索引 0/2/4/6）
    for d in discs:
        for field, a in (("upKey", 0), ("rightKey", 2),
                         ("downKey", 4), ("leftKey", 6)):
            vk = d.get(field)
            if isinstance(vk, int) and not isinstance(vk, bool) and vk:
                keymap[MW.vk_name(vk)] = a
                st["wasd"] += 1
    return keymap, st


def pain_json_keymap(path=PAIN_KEYMAP):
    """
    models/pain_keymap.json → {vk_name: action}，或 None。

    2026-12-07 的实盘版本只有 {"dev": [[x,y]×8], "wheel": {…}} —— **不含键码**，
    所以它只能当「坐标→按钮」的权威表，vk 那一半还得靠 .kmp。
    哪天它被写成 {"J": 10, "K": 9} 这种直接映射，这里就优先用它。
    """
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8-sig") as f:
            doc = json.load(f)
    except Exception:
        return None
    if not isinstance(doc, dict) or not doc:
        return None
    flat = {k: v for k, v in doc.items()
            if isinstance(v, int) and not isinstance(v, bool)
            and 0 <= v < A.NUM_ACTIONS}
    if flat and len(flat) == len(doc):
        return {str(k): int(v) for k, v in flat.items()}
    return None


def find_kmp():
    """在雷电自定义键位目录里找最新的火影 .kmp；找不到返回 None。"""
    hits = []
    for d in KMP_DIRS:
        for pat in KMP_GLOBS:
            hits += glob.glob(os.path.join(d, pat))
    if not hits:
        return None
    return max(set(hits), key=os.path.getmtime)


def resolve_keymap(path=None):
    """
    → (keymap, source, stats)，source ∈ {"pain_keymap.json", "kmp", "none"}。

    优先级：显式 --keymap  >  models/pain_keymap.json  >  自动 .kmp
    """
    if path:
        p = os.path.abspath(path)
        if not os.path.exists(p):
            log("!! --keymap 指向的文件不存在，退回自动探测：%s" % p)
        elif p.lower().endswith(".kmp"):
            km, st = parse_kmp(p)
            return km, ("kmp" if km else "none"), st
        else:
            direct = pain_json_keymap(p)
            if direct:
                return direct, "pain_keymap.json", {"file": p,
                                                    "entries": len(direct)}
            km, st = parse_kmp(p)
            return km, ("kmp" if km else "none"), st

    direct = pain_json_keymap()
    if direct:
        return direct, "pain_keymap.json", {"file": PAIN_KEYMAP,
                                           "entries": len(direct)}
    kp = find_kmp()
    if kp:
        km, st = parse_kmp(kp)
        return km, ("kmp" if km else "none"), st
    return {}, "none", {}


def to_actions(clicks, moves, keyseq=None):
    """
    按下/抬起序列 → 动作索引序列（带时间戳）。

    处理四件事：
      1. 单击 → 按位置分类（按钮 / 摇杆方向）
      2. 摇杆拖动 → 按终点方向判 8 向（不用按下点，因为玩家会先按中心再拖）
      3. 两个不同按钮间隔 < COMBO_WINDOW → 合并成连招，**前一个动作被吃掉**
      4. keyseq（键映射产出的 (t, action, note)）按时间并进来，并做 60ms 内
         同动作去重 —— 按键映射在 guest 里就是一次触摸，宿主侧偶尔会同时看到
         鼠标 down，不去重会把一次操作记成两次
    """
    downs = [(c[0], c[3], c[4], c[5] if len(c) > 5 else 0.0)
             for c in clicks if c[1] == "up"]
    out = []          # [(t, action, note)]
    i = 0
    while i < len(downs):
        t, gx, gy, dur = downs[i]
        kind, val = classify_click(gx, gy)
        if kind is None:
            out.append((t, None, "miss(%d,%d)" % (gx, gy)))
            i += 1
            continue

        if kind == "stick":
            # 拖动过就用拖动终点重算方向（按下点常常是摇杆中心）
            near = [m for m in moves if t - 0.35 <= m[0] <= t + 0.05]
            if near:
                _, mx, my = near[-1]
                dx, dy = mx - STICK_C[0], my - STICK_C[1]
                if abs(dx) + abs(dy) > 25:
                    ang = np.degrees(np.arctan2(-dy, dx))
                    val = int(round((90 - ang) / 45)) % 8
                    out.append((t, val, "stick-drag"))
                    i += 1
                    continue
            out.append((t, val, "stick"))
            i += 1
            continue

        # kind == "btn"
        # 看看下一个是不是另一个按钮且间隔很短 → 连招
        if i + 1 < len(downs):
            t2, gx2, gy2, _ = downs[i + 1]
            if t2 - t <= COMBO_WINDOW:
                k2, v2 = classify_click(gx2, gy2)
                if k2 == "btn":
                    a1, a2 = BTN_ACTION.get(val), BTN_ACTION.get(v2)
                    combo = COMBO_OF.get((a1, a2))
                    if combo is not None:
                        out.append((t, combo, "combo %s->%s" % (val, v2)))
                        i += 2
                        continue
        out.append((t, BTN_ACTION.get(val), val))
        i += 1

    if keyseq:
        merged = list(out) + [tuple(s) for s in keyseq]
        merged.sort(key=lambda s: s[0])
        ded = []
        for s in merged:
            if (ded and s[1] is not None and s[1] == ded[-1][1]
                    and s[0] - ded[-1][0] < 0.06):
                continue
            ded.append(s)
        out = ded
    return out


def resize90x160(fr):
    try:
        from PIL import Image
        return np.asarray(Image.fromarray(fr).resize((160, 90), Image.BILINEAR),
                          dtype=np.uint8)
    except Exception:
        h, w = fr.shape[:2]
        ys = (np.arange(90) * h // 90).astype(np.int32)
        xs = (np.arange(160) * w // 160).astype(np.int32)
        return np.ascontiguousarray(fr[ys][:, xs], dtype=np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=120.0)
    ap.add_argument("--out", default="../train/data/demos/human01.npz")
    ap.add_argument("--video-size", default="1280x720")
    ap.add_argument("--video-fps", type=int, default=15)
    ap.add_argument("--hz", type=int, default=250, help="鼠标/键盘采样频率")
    ap.add_argument("--keys", dest="keys", action="store_true", default=True,
                    help="采集键盘（默认开；手在键盘上时唯一有效的数据源）")
    ap.add_argument("--no-keys", dest="keys", action="store_false",
                    help="关闭键盘采集，只采鼠标")
    ap.add_argument("--keymap", default=None,
                    help="键位表 .json/.kmp 路径（默认先 models/pain_keymap.json，"
                         "再自动解析雷电 customizeConfigs 里的 .kmp）")
    ap.add_argument("--key-gap", type=float, default=0.045,
                    help="按键去抖间隔（秒），传给 keys_to_actions")
    ap.add_argument("--dry-run", action="store_true", help="只在终端打印，不存盘")
    args = ap.parse_args()

    hwnd = MW.find_device_window()
    if not hwnd:
        log("找不到模拟器窗口（雷电: class=LDPlayerMainFrame/title=雷电模拟器；"
            "MuMu: MuMuNxDevice/MuMu安卓设备-1）。请先启动模拟器。")
        return 1
    MW.focus(hwnd)
    left, top, cw, ch = MW.content_rect(hwnd)
    log("窗口 %s  class=%s  title=%s" % (hwnd, MW.window_class(hwnd),
                                        MW.window_title(hwnd)))
    log("内容区 (%d,%d) %dx%d" % (left, top, cw, ch))
    log("提示：请在模拟器窗口里正常对战。切到别的窗口期间的点击/按键不会被记录。")

    keymap, kmap_src, kmap_st = ({}, "none", {})
    if args.keys:
        keymap, kmap_src, kmap_st = resolve_keymap(args.keymap)
        log("键位表：来源=%s，解析到 %d 个键" % (kmap_src, len(keymap)))
        if kmap_st.get("file"):
            log("  来源文件：%s" % kmap_st["file"])
        if "by_desc" in kmap_st:
            log("  kmp 命中：desc %d / geom %d / wasd %d / 丢弃 %d（共 %d 条）"
                % (kmap_st.get("by_desc", 0), kmap_st.get("by_geom", 0),
                   kmap_st.get("wasd", 0), kmap_st.get("miss", 0),
                   kmap_st.get("entries", 0)))
        if keymap:
            items = list(keymap.items())[:14]
            log("  " + "  ".join("%s→%s" % (k, A.name_of(v))
                                 for k, v in items)
                + (" …" if len(keymap) > 14 else ""))
        else:
            log("  !! 键位表为空，键盘动作会被全部忽略（鼠标仍可用）")
    log("准备 3 秒…")
    time.sleep(3)

    w, h = (int(x) for x in args.video_size.lower().split("x"))
    _setup_video_env()
    VideoStream = _video_stream_cls()
    ext = StateExtractor(w, h)
    cap = VideoStream(w=w, h=h, fps=args.video_fps,
                      time_limit=int(args.seconds) + 30).start()
    track = MouseTracker(hwnd, hz=args.hz)
    track.start()
    ktrack = KeyTracker(hwnd, hz=args.hz) if args.keys else None
    if ktrack:
        ktrack.start()

    frames, actions, numeric, stamps = [], [], [], []
    t0 = time.time()
    null_frames = 0
    log("● 开始录制（%.0f 秒）" % args.seconds)
    try:
        while time.time() - t0 < args.seconds:
            ts, fr = cap.next_frame()
            if fr is None or ts is None:
                # screenrecord/ffmpeg 没出帧：serial 不对、被别的进程占用、
                # 或者模拟器渲染管线卡住。别让一个空帧把整次采集炸掉。
                null_frames += 1
                if not frames and null_frames >= 30:
                    log("!! 视频流 30 次拿不到帧，停止录制"
                        "（检查 NRT_SERIAL / screenrecord 占用）")
                    break
                time.sleep(0.01)
                continue
            st = ext.state(fr)
            frames.append(resize90x160(fr))
            numeric.append(numeric32(st))
            stamps.append(ts / 1e6)
    except KeyboardInterrupt:
        log("手动停止")
    finally:
        track.stop()
        if ktrack:
            ktrack.stop()
        cap.close()

    log("画面 %d 帧 / %.1f 秒（空帧 %d）"
        % (len(frames), time.time() - t0, null_frames))
    log("鼠标采样 %d 次，其中窗口内 %d 次（%.0f%%）"
        % (track.samples, track.in_window,
           100.0 * track.in_window / max(1, track.samples)))

    key_events, keyseq = 0, []
    if ktrack:
        key_events = len(ktrack.events)
        keyseq = keys_to_actions(ktrack.events, keymap, min_gap=args.key_gap)
        log("键采样 %d 次，其中窗口内 %d 次；按键 down/up 事件 %d 条 → 动作 %d 个"
            % (ktrack.samples, ktrack.inside_samples, key_events, len(keyseq)))
        log("KeyTracker 线程采样数 %d（>0 即证明它真的在跑）" % ktrack.samples)

    seq = to_actions(track.clicks, track.moves, keyseq=keyseq)
    log("识别到 %d 个动作（鼠标 %d + 键盘 %d，合并去重后）"
        % (len(seq), len(track.clicks), len(keyseq)))

    # 把动作对齐到帧：每帧取「该帧时刻之前最近的一个动作」
    #
    # ★ 2026-12-07 修根因（lead 实测）：鼠标/键盘事件的时间戳是 time.time()
    #   的**绝对 epoch 秒**（1.79e9 量级），而 stamps 是 nrtvideo 相对
    #   VideoStream.t0 的秒数（0..seconds）。两边不同基准，while 条件
    #   seq_t[ti] <= st_tm 永远不成立 → ti 恒为 0 → 整局动作全被写成
    #   A.STILL。表现就是「识别到 14 个动作」但「动作分布 {'still': 281}」，
    #   采出来的 npz 全是 still，训出来等于没动作标签。
    #   修法：用视频流的 t0 把事件时间统一换成相对秒。
    # ★ 2026-12-07 第二处修：原来用「取上一个动作」= 一个按键会一直挂到下一个
    #   按键为止。实测 14 次按键里有 1 次 E，结果 E 被标了 154 帧（5 秒）——
    #   标签被稀释成假的持续动作。改成**动作窗口**：每条动作只覆盖
    #   [t, t+时长]，窗口外的帧一律 STILL。
    #   时长来源：键盘动作有真实 down→up 时长（keys_to_actions 第 4 位）；
    #   鼠标点击给 ACT_HOLD 默认值；两者都夹到 [0.05, ACT_HOLD_MAX]。
    acts = [A.STILL] * len(frames)
    epochs = [x for x in (track.t0, getattr(ktrack, "t0", None),
                          getattr(cap, "t0", None)) if x]
    t_base = min(epochs) if epochs else 0.0
    wins = []                    # [(t0, t1, action)]
    for s in seq:
        if s[1] is None:
            continue
        ai = int(s[1])
        cap_dur = ACT_HOLD_MAX_MOVE if ai < 8 else ACT_HOLD_MAX
        dur = s[3] if len(s) > 3 and s[3] else ACT_HOLD
        dur = max(ACT_HOLD_MIN_TAP, min(float(dur), cap_dur))
        t0 = s[0] - t_base
        wins.append((t0, t0 + dur, ai))
    wins.sort()
    wi = 0
    for i, st_tm in enumerate(stamps):
        while wi < len(wins) and wins[wi][1] <= st_tm:
            wi += 1
        j = wi
        while j < len(wins) and wins[j][0] <= st_tm:
            if wins[j][0] <= st_tm <= wins[j][1]:
                acts[i] = wins[j][2]
                break
            j += 1

    cnt = collections.Counter(A.name_of(a) for a in acts)
    log("动作分布: %s" % dict(sorted(cnt.items(), key=lambda kv: -kv[1])))
    misses = [s for s in seq if s[1] is None]
    if misses:
        log("未命中（点在空白处）%d 次，例：%s" % (len(misses), misses[:3]))

    if args.dry_run:
        return 0

    if not frames:
        log("没有采到画面，未保存")
        return 1
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    np.savez_compressed(
        args.out,
        frames=np.stack(frames).astype(np.uint8),
        actions=np.array(acts, dtype=np.int64),
        numeric=np.stack(numeric).astype(np.float32),
        meta=json.dumps({
            "source": "human",
            "window": [left, top, cw, ch],
            "clicks": len(seq),
            "hit_rate": 1.0 - len(misses) / max(1, len(seq)),
            # 键盘侧统计（T3）：events=原始 down/up 事件条数，
            # actions=经 keys_to_actions 产出的动作数（已并入上面的 seq），
            # keymap_hits=键位表里解析成功的键数，source=键位表来源
            "keys": {"events": key_events,
                     "actions": len(keyseq),
                     "keymap_hits": len(keymap),
                     "source": kmap_src},
        }, ensure_ascii=False),
    )
    log("已保存 %s（%d 帧）" % (args.out, len(frames)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
