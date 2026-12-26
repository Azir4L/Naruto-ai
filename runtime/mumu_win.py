"""
mumu_win.py —— 在 Windows 宿主侧操作/观测模拟器设备窗口（雷电 / MuMu）

2026-12-07 起宿主同时支持**雷电 14** 与 **MuMu 12**：
    * 雷电 14：进程 dnplayer，主窗口 class=LDPlayerMainFrame、title=雷电模拟器
    * MuMu 12：MuMuNxDevice.exe，窗口 title=MuMu安卓设备-1 / class=MuMuNxDevice
识别顺序是「窗口类名白名单优先、标题子串退化」（见 DEVICE_CLASSES /
DEVICE_TITLES）。三层坐标系（client_rect / content_rect / host_to_norm）
两者语义完全一致 —— 都是「客户区里等比缩放 + 上下黑边」，所以不需要分支，
只要拿到正确的 hwnd，后面所有换算代码一行都不用改。

为什么需要它
------------
想「看用户打两把，直接学他的操作」，就得拿到用户真实按了哪里。试过的路都不通：

  * `adb shell input tap` —— 走 InputManager 注入，不经过 /dev/input，
    `getevent` 抓不到（实测：注入后 getevent 零行）。
  * MuMu 窗口里的鼠标点击 —— 被 MuMuNxDevice.exe 用私有协议送进 guest，
    同样不落 /dev/input（实测：event4 / event8 都零行，但游戏画面确实变了，
    帧差 35.27）。
  * 自己造 uinput 设备（nrtact 的 event8）—— 那是**我们注入**用的通道，
    读它只能读到自己发的东西，读不到玩家的手。

所以唯一稳的路是**在宿主侧抓鼠标**：MuMu 把窗口里的点击转成触摸，那么
「窗口像素坐标 → 游戏逻辑坐标」就一定是一条线性映射，我们可以反过来用。

坐标系三层
----------
  1. 屏幕坐标（host）    GetCursorPos 给的就是这个
  2. 客户区坐标（client） 减去客户区左上角，除以客户区尺寸 → 归一化 (u,v) ∈ [0,1]
  3. 游戏逻辑坐标（logic） u*2560, v*1440（游戏以 2560x1440 横屏渲染）

中间那层是关键：**必须用 GetClientRect + ClientToScreen，不能用 GetWindowRect**。
GetWindowRect 含标题栏和边框，直接用它算会整体偏移几十像素 —— 按钮直径才
70~160px，偏移 40px 就点空。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time

user32 = ctypes.windll.user32

# 设备窗口标题（MuMu Player 12 的渲染窗口；另一个 "MuMu模拟器" 是启动器）
# 2026-12-07 追加雷电 14 的主窗口标题；用子串匹配，所以写全名更安全
DEVICE_TITLES = ["MuMu安卓设备-1", "MuMuNxDevice", "雷电模拟器"]

# 窗口类名白名单：比标题可靠（标题会被皮肤/语言包改掉，类名是程序注册死的）
#   LDPlayerMainFrame —— 雷电 14 主窗口（2026-12-07 实测 hwnd=0x670e02）
#   MuMuNxDevice / MuMuPlayer —— MuMu 12 的渲染窗口
DEVICE_CLASSES = ["LDPlayerMainFrame", "MuMuNxDevice", "MuMuPlayer"]

GAME_W, GAME_H = 2560, 1440


def window_class(h):
    """窗口类名（LDPlayerMainFrame / MuMuNxDevice …）"""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(h, buf, 256)
    return buf.value


def window_title(h):
    """窗口标题（雷电模拟器 / MuMu安卓设备-1 …）"""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(h, buf, 256)
    return buf.value


def _window_area(h):
    r = wt.RECT()
    user32.GetWindowRect(h, ctypes.byref(r))
    return max(0, r.right - r.left) * max(0, r.bottom - r.top)


def find_device_window():
    """
    返回设备渲染窗口句柄；找不到返回 None。

    识别顺序：
      1. 精确标题快路径（FindWindowW，命中就返回）
      2. 枚举可见顶层窗口打分：class ∈ DEVICE_CLASSES 记 2 分，
         标题含 DEVICE_TITLES 任一子串记 1 分；分数高优先，同分取面积最大者

    这样雷电（LDPlayerMainFrame / 雷电模拟器）和 MuMu（MuMuNxDevice /
    MuMu安卓设备-1）都能命中，而 MuMu 的启动器窗口因为标题里是
    "MuMu模拟器"（不含 "MuMu安卓设备"）会被排除。

    2026-12-07 修掉两个问题：
      * 原来只在标题里找 "MuMu"，雷电下必然返回 None，human_rec 直接退出
      * 原来的回调写的是 best_local（在后面才定义，闭包捕获的是局部变量），
        一旦走进退化分支、标题全不匹配就抛 NameError
    """
    for title in DEVICE_TITLES:
        h = user32.FindWindowW(None, title)
        if h:
            return h

    best = [None, -1, 0]          # [hwnd, score, area]

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, l):
        if not user32.IsWindowVisible(h):
            return True
        cls = window_class(h)
        t = window_title(h)
        if cls in DEVICE_CLASSES:
            score = 2
        elif any(s in t for s in DEVICE_TITLES):
            score = 1
        else:
            return True
        area = _window_area(h)
        if score > best[1] or (score == best[1] and area > best[2]):
            best[0], best[1], best[2] = h, score, area
        return True

    user32.EnumWindows(cb, 0)
    return best[0]


def client_rect(hwnd):
    """
    返回客户区的屏幕坐标 (left, top, width, height)。

    用 GetClientRect（客户区，不含边框）+ ClientToScreen（转到屏幕坐标），
    这是唯一正确的组合。GetWindowRect 会把标题栏算进去。
    """
    r = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, w, h


def cursor_pos():
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def content_rect(hwnd):
    """
    客户区里**真正显示游戏画面**的那块（去掉黑边）。

    为什么必须算这个：客户区 1704x1000，游戏 2560x1440，比例不同
    （1.7040 vs 1.7778），所以 MuMu 会等比缩放后**上下留黑边**
    （实测：缩放 0.66563，内容 1704x958.5，上下各 20.8px 黑边）。

    如果直接按客户区归一化，垂直方向会整体偏 20.8px —— 按钮直径
    70~160px，这个偏差直接导致点空（实测「技能正在冷却中」就是这么来的）。

    返回 (left, top, w, h) 为屏幕坐标下的内容区。
    """
    left, top, cw, ch = client_rect(hwnd)
    if cw <= 0 or ch <= 0:
        return left, top, cw, ch
    s = min(cw / float(GAME_W), ch / float(GAME_H))
    gw, gh = GAME_W * s, GAME_H * s
    ox = (cw - gw) * 0.5
    oy = (ch - gh) * 0.5
    return int(left + ox), int(top + oy), int(gw), int(gh)


def host_to_norm(hwnd, hx, hy):
    """屏幕坐标 → 归一化 (u,v)（相对**内容区**，不是客户区）。越界夹到 [0,1]。"""
    left, top, w, h = content_rect(hwnd)
    if w <= 0 or h <= 0:
        return 0.0, 0.0
    u = (hx - left) / float(w)
    v = (hy - top) / float(h)
    return max(0.0, min(1.0, u)), max(0.0, min(1.0, v))


def norm_to_game(u, v):
    """归一化 → 游戏逻辑坐标（2560x1440）"""
    return u * GAME_W, v * GAME_H


def host_to_game(hwnd, hx, hy):
    u, v = host_to_norm(hwnd, hx, hy)
    return norm_to_game(u, v)


def game_to_host(hwnd, lx, ly):
    """游戏逻辑坐标 → 屏幕坐标（用于自动点击验证）"""
    left, top, w, h = content_rect(hwnd)
    u = lx / float(GAME_W)
    v = ly / float(GAME_H)
    return int(left + u * w), int(top + v * h)


VK_LBUTTON = 0x01
VK_RBUTTON = 0x02


def button_down(vk=VK_LBUTTON):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def click_host(hx, hy, hold_ms=60):
    """在屏幕坐标处点一下（用 mouse_event，直接给绝对坐标更稳）"""
    # MOUSEEVENTF_ABSOLUTE=0x8000, MOVE=0x0001
    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)
    ax = int(hx * 65535 / max(1, sw - 1))
    ay = int(hy * 65535 / max(1, sh - 1))
    user32.mouse_event(0x0001 | 0x8000, ax, ay, 0, 0)
    time.sleep(0.02)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(hold_ms / 1000.0)
    user32.mouse_event(0x0004, 0, 0, 0, 0)


def click_game(hwnd, lx, ly, hold_ms=60):
    """在游戏逻辑坐标处点一下"""
    hx, hy = game_to_host(hwnd, lx, ly)
    click_host(hx, hy, hold_ms)
    return hx, hy


# ===================== 键盘采集 =====================
#
# 为什么必须抓键盘：MuMu 默认走「按键映射」——用户按 WASD/JKL 这些键，
# MuMuNxDevice 把它们翻成 guest 里的触摸事件。实测过：用户打了两分钟、
# 画面里伤害数字不断（31/57/25/119），但鼠标采样 26799 次只录到 1 次点击。
# 也就是说**手在键盘上，不在鼠标上**。
#
# 用 GetAsyncKeyState 轮询全键位（0x08..0xFE）最省事：不需要钩子、
# 不需要管理员权限、不会被其他程序抢焦点。250Hz 轮询 247 个键完全够用。

VK_NAMES = {
    0x08: "BACK", 0x09: "TAB", 0x0D: "ENTER", 0x10: "SHIFT", 0x11: "CTRL",
    0x12: "ALT", 0x1B: "ESC", 0x20: "SPACE",
    0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN",
    0x30: "0", 0x31: "1", 0x32: "2", 0x33: "3", 0x34: "4",
    0x35: "5", 0x36: "6", 0x37: "7", 0x38: "8", 0x39: "9",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
    0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
}
for _c in range(0x41, 0x5B):
    VK_NAMES[_c] = chr(_c)
for _c in range(0x60, 0x6A):
    VK_NAMES[_c] = "NUM%d" % (_c - 0x60)
for _c in range(0x70, 0x88):
    VK_NAMES[_c] = "F%d" % (_c - 0x6F)


def vk_name(code):
    return VK_NAMES.get(code, "VK_%02X" % code)


def scan_keys(codes=None):
    """
    返回当前按下的虚拟键码集合。

    只扫 0x08..0xFE，并且跳过鼠标键（0x01/0x02/0x04）——
    鼠标有单独的按下判定，混在一起会让「点击」被当成两次动作。

    注意：GetAsyncKeyState 返回的 bit15 是「当前按下」，bit0 是「上次轮询后
    被按过」。这里只用 bit15（0x8000），语义最直白，不会因为漏轮询而丢事件。
    """
    out = set()
    rng = codes if codes is not None else range(0x08, 0xFF)
    for c in rng:
        if c in (0x01, 0x02, 0x04):
            continue
        if user32.GetAsyncKeyState(c) & 0x8000:
            out.add(c)
    return out


def keyboard_text_modifier_down():
    """Shift/Ctrl/Alt 是否按住（按住时扫描全键位，用来捕获组合键）"""
    return bool(user32.GetAsyncKeyState(0x10) & 0x8000
                or user32.GetAsyncKeyState(0x11) & 0x8000
                or user32.GetAsyncKeyState(0x12) & 0x8000)


def is_foreground(hwnd):
    """设备窗口当前是不是前台窗口。用于排除用户在别的窗口里的点击。"""
    try:
        return user32.GetForegroundWindow() == hwnd
    except Exception:
        return False


def focus(hwnd):
    user32.ShowWindow(hwnd, 9)      # SW_RESTORE
    user32.SetForegroundWindow(hwnd)


if __name__ == "__main__":
    h = find_device_window()
    print("hwnd      =", h)
    if h:
        print("class     =", window_class(h))
        print("title     =", window_title(h))
        print("client    =", client_rect(h))
        print("content   =", content_rect(h))
        print("cursor    =", cursor_pos())
        print("attack(h) =", game_to_host(h, 2340, 1200))
        print("skill1(h) =", game_to_host(h, 2115, 1285))
        print("summon(h) =", game_to_host(h, 2400, 344))
        print("scroll(h) =", game_to_host(h, 2407, 600))
        print("stick(h)  =", game_to_host(h, 400, 1120))
