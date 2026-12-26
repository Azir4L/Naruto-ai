# -*- coding: utf-8 -*-
"""cd_hud.py —— 对手技能 CD 悬浮窗（透明置顶 + 点击穿透 + 可拖动/可缩放）

## 是什么
贴在雷电模拟器画面上的小面板，逐行显示**对手**的技能 / 秘卷 / 通灵 / 替身
还剩多少秒。数据来自 runtime/hud_read.py（尾部读采集器 .cap/live/*.jsonl），
不碰游戏内存、不抢 pid，采集器一停面板就变灰写「无数据」。

## 用法
    py runtime/cd_hud.py                 # 正常用（推荐走 scripts\对手CD面板.cmd）
    py runtime/cd_hud.py --dir .tmp/x    # 换数据目录（自测）
    py runtime/cd_hud.py --no-through    # 关点击穿透（调试用）
    py runtime/cd_hud.py --seconds 8     # 跑 8 秒自动退出（自测）
    py runtime/cd_hud.py --reset         # 忘掉存下来的位置/大小，回到默认

## 快捷键（F 键走全局轮询，因为窗口点击穿透后收不到键盘事件）
    F8   进入/退出「编辑模式」——编辑模式下可直接用鼠标拖动窗口、
         拖右下角小方块整体缩放；方向键微调 1px，+/- 调字号；F8 退出即保存
    F9   隐藏/显示
    F10  换预设停靠点：右中 → 右上 → 左上 → 左中 → 右下（循环）

位置和大小存在 .tmp/hud_geom.json，下次启动自动沿用；F10 会覆盖成预设点。

## 判读
    绿色 就绪   黄色 <5 s   橙红 >5 s   灰色 —  对手没有这个槽 / 无数据

## 本机踩过的坑（改之前先看 DEAD_ENDS AR 节）
* 绝不能手工加 WS_EX_LAYERED（会让整窗从桌面消失）；只加 TRANSPARENT+TOOLWINDOW。
* 必须在 tk.Tk() 之前声明 DPI 感知，否则所有窗口坐标都是缩放后的假值。
* 面板高度**不能随数据失活而收缩**（旧版会缩成只剩标题栏，看着像坏了）。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import hud_read as HR          # noqa: E402
import mumu_win as MW          # noqa: E402

user32 = ctypes.windll.user32


def _dpi():
    """必须在 tk.Tk() 之前调用，否则整块屏幕坐标被 DPI 虚拟化。

    本机实测（2026-12-13）：不声明 DPI 感知时 GetSystemMetrics 报 1707x1067，
    MW.content_rect() 报 (16,37,1653,929) —— 全是缩放后的假坐标。
    声明 PerMonitorV2 之后是 2560x1600，content=(24,56,2480,1395)。
    """
    try:
        # -4 = DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "PMv2"
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return "shcore2"
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
        return "sys"
    except Exception:
        return "none"


# cdo 活性实测（4 局 4430 拍，naruto-ai/.tmp/_cdo_live2.py）：
#   槽      读秒(下降)  真释放(回升)  totals
#   skill1     1352        20        240/270/315/330/360/420
#   skill2     1028        20        240/300/360/480
#   sub        1928        20        450
#   scroll      959         7        450/540/570/750/1050
#   summon      353         3        600
#   ult          74         1        300
#   attack / skill3 / sub2 = totals 恒 0（这几局双方忍者都没这两个槽）
# ⇒ 全 9 槽都登记；槽只要出现过一次 total>0 就进 shown，之后常驻（不随失活消失，
#   否则面板高度会跳动）。从没出现过的槽不占地方。
ROWS = [
    ("sub",     "替身"),
    ("skill1",  "一技能"),
    ("skill2",  "二技能"),
    ("scroll",  "秘卷"),
    ("summon",  "通灵"),
    ("ult",     "奥义"),
    ("skill3",  "三技能"),
    ("sub2",    "替身2"),
]

BG        = "#0d1117"
BG_STALE  = "#161b22"
FG        = "#e8f4ff"
FG_DIM    = "#5b6773"
C_READY   = "#3ddc84"
C_WARN    = "#ffb347"
C_LONG    = "#ff6b6b"
C_BAR_BG  = "#1f2833"
C_EDGE    = "#2f3d4c"
C_EDIT    = "#ffd56b"

# 默认就显示的 6 个槽（跨 4 局实测都有真数据）。三技能 / 替身2 只有换到对应忍者才出现，
# 出现后自动加入并常驻；没出现就不占地方。
DEFAULT_SLOTS = ("sub", "skill1", "skill2", "scroll", "summon", "ult")

STALE_SEC = 1.5
TICK_MS = 60

S_MIN, S_MAX = 0.55, 3.2
W_MIN, W_MAX = 110, 1400


class Panel(object):
    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080

    # 5 个预设停靠点（F10 循环）。名字 → (水平, 垂直)，相对游戏画面 content 的比例。
    ANCHORS = [
        ("右中", 1.0, 0.26),
        ("右上", 1.0, 0.10),
        ("左上", 0.0, 0.10),
        ("左中", 0.0, 0.26),
        ("右下", 1.0, 0.52),
    ]

    def __init__(self, args):
        import tkinter as tk
        self.tk = tk
        self.args = args
        self.root = tk.Tk()
        self.root.title("cd_hud")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.key = "#010203"
        self.root.configure(bg=self.key)
        try:
            self.root.attributes("-transparentcolor", self.key)
        except Exception:
            pass

        self.tail = HR.Tail(args.dir or None)
        self.row = None
        self.age = 999.0
        self.snap_t = 0.0
        self.visible = []
        self.items = {}
        self.hidden = False
        self.edit = False
        self._drag = None

        g = self._load_geom(args.reset)
        auto = self._fit_scale()
        self.scale = float(g.get("scale") or (args.scale or auto)) if g else (args.scale or auto)
        self.scale = max(S_MIN, min(S_MAX, self.scale))
        self.w = int(g.get("w") or args.width) if g else int(args.width)
        self.w = max(W_MIN, min(W_MAX, self.w))
        self.pad = int(10 * self.scale)
        self.row_h = int(38 * self.scale)
        self.head_h = int(30 * self.scale)
        self.h = 0

        self.cv = tk.Canvas(self.root, bg=self.key, highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)

        # 位置：优先用存下来的绝对坐标，其次 F10 停靠点
        if g and g.get("x") is not None and g.get("y") is not None:
            self.x, self.y = int(g["x"]), int(g["y"])
        else:
            self.x, self.y = self._anchor_xy(self._load_anchor())
        if args.x is not None:
            self.x = args.x
        if args.y is not None:
            self.y = args.y

        self.root.geometry("%dx%d+%d+%d" % (self.w, 72, self.x, self.y))
        self.root.update()
        self.hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        if not args.no_through:
            self._click_through(True)

        self.cv.bind("<Button-1>", self._on_press)
        self.cv.bind("<B1-Motion>", self._on_move)
        self.cv.bind("<ButtonRelease-1>", self._on_release)
        self.root.bind("<MouseWheel>", self._on_wheel)
        for k, dx, dy in (("<Left>", -1, 0), ("<Right>", 1, 0),
                          ("<Up>", 0, -1), ("<Down>", 0, 1)):
            self.root.bind(k, lambda e, a=dx, b=dy: self._nudge(a, b))
        self.root.bind("<plus>", lambda e: self._set_scale(self.scale * 1.08))
        self.root.bind("<equal>", lambda e: self._set_scale(self.scale * 1.08))
        self.root.bind("<minus>", lambda e: self._set_scale(self.scale / 1.08))

        self.f8_down = False
        self.f9_down = False
        self.f10_down = False

        self._build()
        self.root.after(TICK_MS, self.tick)
        if args.seconds:
            self.root.after(int(args.seconds * 1000), self.root.destroy)

    # ---------- 配置 ----------
    def _fit_scale(self):
        h = MW.find_device_window()
        if not h:
            return 1.0
        _l, _t, w, _hh = MW.content_rect(h)
        if w <= 0:
            return 1.0
        # DPI 感知后 content 宽度是设备像素（本机 2480），1.0 即「按 2560 的原始设计尺寸」。
        return max(0.75, min(1.15, w / 2560.0))

    def _cfg_dir(self):
        d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".tmp")
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass
        return d

    def _geom_path(self):
        return os.path.join(self._cfg_dir(), "hud_geom.json")

    def _anchor_path(self):
        return os.path.join(self._cfg_dir(), "hud_pos.txt")

    def _load_geom(self, reset=False):
        p = self._geom_path()
        if reset:
            try:
                os.remove(p)
            except OSError:
                pass
            return {}
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _save_geom(self):
        try:
            with open(self._geom_path(), "w", encoding="utf-8") as f:
                json.dump({"x": int(self.x), "y": int(self.y),
                           "w": int(self.w), "scale": round(float(self.scale), 3),
                           "h": int(self.h)}, f)
        except Exception:
            pass

    def _load_anchor(self):
        try:
            with open(self._anchor_path(), "r", encoding="utf-8") as f:
                v = int(f.read().strip())
            if 0 <= v < len(self.ANCHORS):
                return v
        except Exception:
            pass
        return 0

    def _save_anchor(self, idx):
        try:
            with open(self._anchor_path(), "w", encoding="utf-8") as f:
                f.write(str(idx))
        except OSError:
            pass

    def _anchor_xy(self, idx):
        h = MW.find_device_window()
        if not h:
            return 60, 60
        left, top, w, hh = MW.content_rect(h)
        fx, fy = self.ANCHORS[idx][1], self.ANCHORS[idx][2]
        gap = int(16 * self.scale)
        x = left + gap if fx <= 0.0 else left + w - self.w - gap
        y = top + int(hh * fy)
        return x, y

    # ---------- 窗口样式 ----------
    def _click_through(self, on):
        """点击穿透。**绝不能带 WS_EX_LAYERED**（2026-12-13 实测）。

        tkinter 的 -transparentcolor 内部已经把窗口变成分层窗并设好了 color key；
        再手工 OR 一个 WS_EX_LAYERED，Windows 会把它当成「调用方自己负责合成」，
        于是桌面合成器不画它 —— IsWindowVisible=1、GetWindowRect 正常、
        PrintWindow 能截到内容，但肉眼和 BitBlt 全屏都看不到（DEAD_ENDS AR1）。
        """
        try:
            cur = user32.GetWindowLongW(self.hwnd, self.GWL_EXSTYLE)
            nv = (cur | self.WS_EX_TOOLWINDOW) & ~self.WS_EX_LAYERED
            if on:
                nv |= self.WS_EX_TRANSPARENT
            else:
                nv &= ~self.WS_EX_TRANSPARENT
            user32.SetWindowLongW(self.hwnd, self.GWL_EXSTYLE, nv)
        except Exception:
            pass

    # ---------- 布局 ----------
    def _metrics(self):
        self.pad = int(10 * self.scale)
        self.row_h = int(38 * self.scale)
        self.head_h = int(30 * self.scale)

    def _build(self):
        """整块重画（scale / shown 变化时调用）。所有 canvas item 都重建。"""
        self._metrics()
        cv = self.cv
        cv.delete("all")
        self.items = {}
        n = max(1, len(self.visible) if self.visible else len(ROWS))
        self.hint_h = int(42 * self.scale) if self.edit else 0
        self.h = self.head_h + self.pad * 2 + n * self.row_h + self.hint_h

        self.bg_id = cv.create_rectangle(1, 1, self.w - 1, self.h - 1,
                                         fill=(BG_STALE if self._stale() else BG),
                                         outline=(C_EDIT if self.edit else C_EDGE), width=2)
        fs_t = max(8, int(13 * self.scale))
        fs_a = max(7, int(10 * self.scale))
        self.title_id = cv.create_text(self.pad + 4, self.head_h * 0.6, text="对手CD",
                                       anchor="w", fill=FG,
                                       font=("Microsoft YaHei", fs_t, "bold"))
        self.age_id = cv.create_text(self.w - self.pad - 4, self.head_h * 0.6, text="",
                                     anchor="e", fill=FG_DIM,
                                     font=("Consolas", fs_a))
        fs_h = max(7, int(9 * self.scale))
        self.hint_ids = [
            cv.create_text(self.w // 2, self.h - self.hint_h + int(4 * self.scale),
                           text="拖动移动 · 右下角缩放", anchor="n", fill=C_EDIT,
                           font=("Microsoft YaHei", fs_h),
                           state=("normal" if self.edit else "hidden")),
            cv.create_text(self.w // 2, self.h - self.hint_h + int(20 * self.scale),
                           text="滚轮调字号 · F8 完成", anchor="n", fill=C_EDIT,
                           font=("Microsoft YaHei", fs_h),
                           state=("normal" if self.edit else "hidden")),
        ]
        shown = self.visible if self.visible else list(DEFAULT_SLOTS)
        for i, slot in enumerate(shown):
            self._mk_row(slot, self.head_h + self.pad + i * self.row_h)
        gw = max(14, int(18 * self.scale))
        self.grip_id = cv.create_rectangle(self.w - gw - 3, self.h - gw - 3,
                                           self.w - 3, self.h - 3,
                                           fill="", outline=C_EDIT, width=2,
                                           state=("normal" if self.edit else "hidden"))
        self._apply_geom()

    def _mk_row(self, slot, y):
        s = self.scale
        cv = self.cv
        label = dict(ROWS)[slot]
        fs_n = max(8, int(12 * s))
        fs_v = max(8, int(15 * s))
        nid = cv.create_text(0, 0, text=label, anchor="w", fill=FG,
                             font=("Microsoft YaHei", fs_n, "bold"))
        vid = cv.create_text(0, 0, text="—", anchor="e", fill=FG_DIM,
                             font=("Consolas", fs_v, "bold"))
        bbg = cv.create_rectangle(0, 0, 0, 0, fill=C_BAR_BG, outline="")
        bid = cv.create_rectangle(0, 0, 0, 0, fill=C_READY, outline="")
        self.items[slot] = [nid, vid, bid, bbg, y]
        bar_y = y + int(25 * s)
        bar_h = max(3, int(4 * s))
        x0 = self.pad + 2
        x1 = self.w - self.pad - 2
        cv.coords(nid, x0, y + int(8 * s))
        cv.coords(vid, x1, y + int(8 * s))
        cv.coords(bbg, x0, bar_y, x1, bar_y + bar_h)
        cv.coords(bid, x0, bar_y, x0, bar_y + bar_h)

    def _layout(self):
        """只挪坐标，不重建 item（缩放中每帧调用，必须便宜）。"""
        cv = self.cv
        cv.coords(self.bg_id, 1, 1, self.w - 1, self.h - 1)
        cv.coords(self.title_id, self.pad + 4, self.head_h * 0.6)
        cv.coords(self.age_id, self.w - self.pad - 4, self.head_h * 0.6)
        cv.coords(self.hint_ids[0], self.w // 2, self.h - self.hint_h + int(4 * self.scale))
        cv.coords(self.hint_ids[1], self.w // 2, self.h - self.hint_h + int(20 * self.scale))
        s = self.scale
        for slot, (nid, vid, bid, bbg, y) in self.items.items():
            bar_y = y + int(25 * s)
            bar_h = max(3, int(4 * s))
            x0 = self.pad + 2
            x1 = self.w - self.pad - 2
            cv.coords(nid, x0, y + int(8 * s))
            cv.coords(vid, x1, y + int(8 * s))
            cv.coords(bbg, x0, bar_y, x1, bar_y + bar_h)
            bx0, by0, bx1, by1 = cv.coords(bbg)
            cx0 = cv.coords(bid)[0]
            cv.coords(bid, bx0, by0, cx0, by1)
        gw = max(14, int(18 * self.scale))
        cv.coords(self.grip_id, self.w - gw - 3, self.h - gw - 3, self.w - 3, self.h - 3)

    def _apply_geom(self):
        self.root.geometry("%dx%d+%d+%d" % (self.w, max(self.h, 40), self.x, self.y))

    # ---------- 编辑模式 ----------
    def _toggle_edit(self):
        self.edit = not self.edit
        if self.edit:
            self._click_through(False)
            try:
                self.root.focus_force()
            except Exception:
                pass
        else:
            self._click_through(True)
            self._save_geom()
        self._build()      # 进出编辑模式高度不同（底部提示带），必须整块重画
        try:
            self.cv.itemconfigure(self.bg_id, outline=(C_EDIT if self.edit else C_EDGE))
        except Exception:
            pass
        print("[cd_hud] 编辑模式 %s" % ("ON（拖动/F8 完成）" if self.edit else "OFF（已保存）"),
              file=sys.stderr)

    def _set_scale(self, v, rebuild=True):
        v = max(S_MIN, min(S_MAX, float(v)))
        if abs(v - self.scale) < 1e-3:
            return
        self.scale = v
        if rebuild:
            self.visible = list(self.visible)
            self._build()
        else:
            self._metrics()
            n = max(1, len(self.items))
            self.hint_h = int(36 * self.scale) if self.edit else 0
            self.h = self.head_h + self.pad * 2 + n * self.row_h + self.hint_h
            for i, slot in enumerate([k for k in self.items]):
                self.items[slot][4] = self.head_h + self.pad + i * self.row_h
            self._layout()
            self._apply_geom()

    def _nudge(self, dx, dy):
        if not self.edit:
            return
        self.x += dx
        self.y += dy
        self._apply_geom()

    def _on_press(self, ev):
        if not self.edit:
            return
        gw = max(14, int(18 * self.scale))
        if ev.x >= self.w - gw - 3 and ev.y >= self.h - gw - 3:
            self._drag = ("resize", ev.x_root, self.w, self.scale)
        else:
            self._drag = ("move", ev.x_root - self.x, ev.y_root - self.y, 0)

    def _on_move(self, ev):
        if not self.edit or not self._drag:
            return
        mode = self._drag[0]
        if mode == "move":
            self.x = ev.x_root - self._drag[1]
            self.y = ev.y_root - self._drag[2]
            self._apply_geom()
        else:
            _m, x0, w0, s0 = self._drag
            nw = max(W_MIN, min(W_MAX, w0 + (ev.x_root - x0)))
            if nw != self.w:
                self.w = nw
                ns = max(S_MIN, min(S_MAX, s0 * (float(nw) / float(w0))))
                if abs(ns - self.scale) > 0.01:
                    self._set_scale(ns, rebuild=False)
                else:
                    self._layout()
                self._apply_geom()

    def _on_release(self, _ev):
        if self._drag:
            self._drag = None
            self._save_geom()

    def _on_wheel(self, ev):
        if not self.edit:
            return
        step = 1.06 if ev.delta > 0 else (1 / 1.06)
        self._set_scale(self.scale * step)
        self._save_geom()

    # ---------- 数据 ----------
    def _stale(self):
        return (self.age > STALE_SEC) or (self.row is None)

    def poll(self):
        row, age = self.tail.poll()
        if row is not self.row:
            self.row = row
            self.snap_t = time.time()
        self.age = age

    def cell(self, slot):
        if self.row is None:
            return None
        v = HR.slot_of(self.row.get("cdo") or {}, slot)
        if v is None:
            return None
        left, total, _ready = v
        if total <= 0:
            return None
        drift = (time.time() - self.snap_t) if self.age < STALE_SEC else 0.0
        left = max(0.0, left - drift)
        frac = 1.0 - (left / total if total > 0 else 0.0)
        frac = max(0.0, min(1.0, frac))
        if left <= 0.05:
            return "就绪", C_READY, 1.0
        txt = "%.1f" % left if left < 10 else "%d" % round(left)
        col = C_WARN if left < 5 else C_LONG
        return txt, col, frac

    def _refresh_slots(self, known):
        """槽集合只增不减 —— 这是「面板不塌成一条」的关键。

        旧版按「当前是否失活」逐拍重算要显示的行，数据一 stale 所有槽都不见了，
        高度缩成只剩标题栏，看着就像坏了。现在只要某个槽出现过一次 total>0
        就永久留在面板上（失活时显示灰色的「—」）。
        """
        want = []
        for slot, _label in ROWS:
            v = None if self.row is None else HR.slot_of(self.row.get("cdo") or {}, slot)
            if v is not None and v[1] > 0:
                known.add(slot)
            if slot in known or slot in DEFAULT_SLOTS:
                want.append(slot)
        return want

    def tick(self):
        try:
            self.poll()
            self._keys()
            if self.hidden:
                self.root.after(TICK_MS, self.tick)
                return
            stale = self._stale()
            if not hasattr(self, "_known"):
                self._known = set()
            want = self._refresh_slots(self._known)
            if want != self.visible:
                self.visible = want
                self._build()
            dirty = False
            for slot in self.visible:
                if slot not in self.items:
                    dirty = True
                    continue
                nid, vid, bid, bbg, _y = self.items[slot]
                c = None if stale else self.cell(slot)
                if c is None:
                    txt, col, frac = "—", FG_DIM, 0.0
                else:
                    txt, col, frac = c
                self.cv.itemconfigure(vid, text=txt, fill=col)
                self.cv.itemconfigure(nid, fill=(FG_DIM if stale else FG))
                bx0, by0, bx1, by1 = self.cv.coords(bbg)
                self.cv.coords(bid, bx0, by0, bx0 + (bx1 - bx0) * frac, by1)
                self.cv.itemconfigure(bid, fill=col)
            if dirty:
                self._build()
            self.cv.itemconfigure(self.bg_id, fill=(BG_STALE if stale else BG))
            if stale:
                self.cv.itemconfigure(self.age_id, text="无数据", fill=C_LONG)
            else:
                self.cv.itemconfigure(self.age_id, text="%.1fs" % self.age, fill=FG_DIM)
        except Exception as exc:
            try:
                self.cv.itemconfigure(self.age_id, text="ERR", fill=C_LONG)
            except Exception:
                pass
            print("[cd_hud] tick 异常: %r" % (exc,), file=sys.stderr)
        self.root.after(TICK_MS, self.tick)

    # ---------- 全局热键 ----------
    def _hit(self, vk):
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)

    def _keys(self):
        d8 = self._hit(0x77)      # F8 编辑模式
        if d8 and not self.f8_down:
            self._toggle_edit()
        self.f8_down = d8

        d9 = self._hit(0x78)      # F9 隐藏/显示
        if d9 and not self.f9_down:
            self.hidden = not self.hidden
            if self.hidden:
                self.root.withdraw()
            else:
                self.root.deiconify()
                self.root.attributes("-topmost", True)
                self._apply_geom()
        self.f9_down = d9

        d10 = self._hit(0x79)     # F10 换停靠点
        if d10 and not self.f10_down:
            idx = (self._load_anchor() + 1) % len(self.ANCHORS)
            self._save_anchor(idx)
            self.x, self.y = self._anchor_xy(idx)
            self._apply_geom()
            self._save_geom()
            print("[cd_hud] 停靠 → %s" % self.ANCHORS[idx][0], file=sys.stderr)
        self.f10_down = d10

    def run(self):
        self.root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=None, help="数据目录（默认 .cap/live）")
    ap.add_argument("--seconds", type=float, default=0, help="跑 N 秒后自动退出")
    ap.add_argument("--scale", type=float, default=None, help="字号缩放（默认按模拟器窗口算）")
    ap.add_argument("--width", type=int, default=300, help="面板宽度（px）")
    ap.add_argument("--alpha", type=float, default=1.0, help="整窗透明度 0.4~1.0")
    ap.add_argument("--x", type=int, default=None)
    ap.add_argument("--y", type=int, default=None)
    ap.add_argument("--no-through", action="store_true", help="关闭点击穿透")
    ap.add_argument("--reset", action="store_true", help="忘掉保存的位置/大小")
    args = ap.parse_args()
    aware = _dpi()          # 必须在 tk.Tk() 之前
    print("[cd_hud] dpi=%s screen=%dx%d" % (aware, user32.GetSystemMetrics(0),
                                            user32.GetSystemMetrics(1)))
    Panel(args).run()


if __name__ == "__main__":
    main()
