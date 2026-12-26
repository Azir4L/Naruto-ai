# -*- coding: utf-8 -*-
"""真人输入侧车记录器（P0-4：keydown/keyup 时间戳 + 长按语义）。

位置：runtime/live_input.py
用途：live_collect 开录时同时启动宿主侧键鼠轮询，把按键 down/up（含 VK、
映射动作、按住时长）、鼠标 down/up/拖动的**同一时间轴**事件写到
live-*.input.jsonl。主文件 live-*.jsonl 的每拍只额外带 "in"（当前按住键名），
不改变训练用字段。

时间对齐：主文件每拍的 t 与侧车每个事件的 t 都相对同一个 session t0
（live_collect.open_session 的 self.t_sess），离线用 align_frames()/bisect
即可把「按下时刻」对齐到最近一拍，不再依赖 aid 跳变的 ±133 ms。
长按判据：key up 时算 dur = up - down，dur >= NRT_LONG_PRESS_S（默认 0.5 s）
记 long=True。只是记录事实，不自动改训练标签；长按派生（22..26）的阈值
后续在离线建集期单独验证。
"""
import bisect
import json
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import mumu_win as MW
import human_rec as HR

VER = "live-input-1"


def long_press_threshold():
    try:
        return float(os.environ.get("NRT_LONG_PRESS_S", "0.5"))
    except Exception:
        return 0.5


class InputRecorder(object):
    """与一场 live 采集同生命周期的键鼠记录器（线程都是 daemon）。"""

    def __init__(self, base_path, t0=None, hz=250, keymap=None, log=None):
        self.t0 = float(t0 if t0 is not None else time.time())
        b = str(base_path)
        if b.endswith(".jsonl"):
            b = b[:-6]
        self.out = b + ".input.jsonl"
        self.hz = hz
        self.log = log or (lambda _s: None)
        self.enabled = False
        self.reason = ""
        self.hwnd = 0
        self.keymap = {}
        self.ksrc = "none"
        self.kt = None
        self.mt = None
        self.long_s = long_press_threshold()
        self.started_at = time.time()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._writer = None
        self._stopped = False
        self._last_summary = None
        self._last_write_error = None
        try:
            hwnd = MW.find_device_window()
            if not hwnd:
                self.reason = "no-window"
                return
            self.hwnd = int(hwnd)
            if keymap is None:
                keymap, ksrc, _st = HR.resolve_keymap(None)
                self.ksrc = ksrc
            self.keymap = dict(keymap or {})
            self.kt = HR.KeyTracker(self.hwnd, hz=hz)
            self.mt = HR.MouseTracker(self.hwnd, hz=hz)
            self.kt.start()
            self.mt.start()
            self.enabled = True
            # P0-4 续：先落一份 meta，再起 1Hz 原子刷新线程；进程被杀也能留下已录事件
            self._write(False)
            self._writer = threading.Thread(target=self._writer_loop, daemon=True)
            self._writer.start()
        except Exception as e:
            self.reason = "%s: %s" % (type(e).__name__, str(e)[:120])
            self.enabled = False

    def snapshot(self, t_epoch=None):
        """这一拍落下时仍按住的键名（供 row["in"] 使用；关闭/不可用返回 []）。"""
        if not self.enabled or self.kt is None:
            return []
        try:
            return sorted(MW.vk_name(c) for c in list(self.kt.current))
        except Exception:
            return []

    def _stop_threads(self):
        for th in (self.kt, self.mt):
            if th is None:
                continue
            try:
                th.stop()
            except Exception:
                pass
        for th in (self.kt, self.mt):
            if th is None:
                continue
            try:
                th.join(timeout=1.0)
            except Exception:
                pass

    def _stop_writer(self):
        self._wake.set()
        th = self._writer
        self._writer = None
        if th is not None:
            try:
                th.join(timeout=2.0)
            except Exception:
                pass

    def _writer_loop(self):
        while not self._wake.wait(1.0):
            self._write(False)

    def _build(self):
        """从跟踪器当前快照生成全套事件行（stop 与 1Hz 部分落盘共用）。"""
        raw_keys = list(getattr(self.kt, "events", []) or [])
        clicks = list(getattr(self.mt, "clicks", []) or [])
        moves_all = list(getattr(self.mt, "moves", []) or [])
        meta = {
            "_input_meta": VER,
            "t0_epoch": round(self.t0, 6),
            "started_local": time.strftime("%Y-%m-%d %H:%M:%S",
                                           time.localtime(self.started_at)),
            "hwnd": self.hwnd,
            "keymap_source": self.ksrc,
            "keymap": self.keymap,
            "hz": self.hz,
            "long_press_s": self.long_s,
            "enabled": bool(self.enabled),
            "reason": self.reason,
        }
        down_t = {}
        key_rows = []
        for ev in raw_keys:
            try:
                te, kind, vk, name = ev[0], ev[1], ev[2], ev[3]
            except Exception:
                continue
            t = round(float(te) - self.t0, 4)
            if kind == "down":
                down_t[vk] = float(te)
                key_rows.append({"t": t, "k": "key", "ev": "down",
                                 "vk": int(vk), "name": str(name),
                                 "act": self.keymap.get(name)})
            else:
                dt = down_t.pop(vk, None)
                dur = None if dt is None else round(max(0.0, float(te) - dt), 3)
                key_rows.append({"t": t, "k": "key", "ev": "up",
                                 "vk": int(vk), "name": str(name),
                                 "act": self.keymap.get(name),
                                 "dur": dur,
                                 "long": (dur is not None and dur >= self.long_s)})
        click_rows = []
        mdown_t = None
        for c in clicks:
            try:
                tc, kind = float(c[0]), c[1]
                gx, gy = float(c[3]), float(c[4])
            except Exception:
                continue
            t = round(tc - self.t0, 4)
            try:
                kind_c, val_c = HR.classify_click(gx, gy)
            except Exception:
                kind_c, val_c = None, None
            row = {"t": t, "k": "mouse", "ev": kind, "x": round(gx, 1),
                   "y": round(gy, 1), "hit": kind_c, "val": val_c}
            if kind == "down":
                mdown_t = tc
            else:
                dur = None if mdown_t is None else round(max(0.0, tc - mdown_t), 3)
                row["dur"] = dur
                row["long"] = (dur is not None and dur >= self.long_s)
                mdown_t = None
            click_rows.append(row)
        move_rows = []
        last_t = -1e9
        for mv in moves_all:
            try:
                tm, gx, gy = float(mv[0]), float(mv[1]), float(mv[2])
            except Exception:
                continue
            if tm - last_t < 0.02:
                continue
            last_t = tm
            move_rows.append({"t": round(tm - self.t0, 4), "k": "move",
                              "x": round(gx, 1), "y": round(gy, 1)})
        acts = []
        try:
            acts = HR.keys_to_actions(raw_keys, self.keymap)
        except Exception:
            acts = []
        action_rows = []
        for a in acts:
            try:
                ta, an, note, dur = a[0], a[1], a[2], a[3] if len(a) > 3 else None
            except Exception:
                continue
            action_rows.append({"t": round(float(ta) - self.t0, 4),
                                "k": "act", "act": int(an), "note": note,
                                "dur": None if dur is None else round(float(dur), 3),
                                "long": (dur is not None and float(dur) >= self.long_s)})
        mdown_prev = None
        for c in clicks:
            try:
                tc, kind = float(c[0]), c[1]
                gx, gy = float(c[3]), float(c[4])
            except Exception:
                continue
            if kind == "down":
                mdown_prev = tc
                continue
            if kind != "up" or mdown_prev is None:
                continue
            dur = max(0.0, tc - mdown_prev)
            td = mdown_prev - self.t0
            mdown_prev = None
            try:
                kind_c, val_c = HR.classify_click(gx, gy)
                if kind_c == "btn" and val_c in HR.BTN_ACTION:
                    an = HR.BTN_ACTION[val_c]
                elif kind_c == "stick" and val_c is not None:
                    an = int(val_c)
                else:
                    continue
            except Exception:
                continue
            action_rows.append({"t": round(td, 4), "k": "act", "act": int(an),
                                "note": "mouse:%s" % (val_c,),
                                "dur": round(dur, 3),
                                "long": bool(dur >= self.long_s)})
        unreleased = sorted(MW.vk_name(c) for c in list(getattr(self.kt, "current", []) or []))
        summary = {
            "enabled": bool(self.enabled),
            "reason": self.reason,
            "out": self.out,
            "keys": len(key_rows),
            "clicks": len(click_rows),
            "moves": len(move_rows),
            "actions": len(action_rows),
            "long_presses": sum(1 for x in action_rows if x.get("long")),
            "long_press_s": self.long_s,
            "unreleased": unreleased,
            "close_reason": "",
        }
        end = {"_input_end": True, "close_reason": "",
               "keys": summary["keys"], "clicks": summary["clicks"],
               "moves": summary["moves"], "actions": summary["actions"],
               "long_presses": summary["long_presses"],
               "long_press_s": self.long_s, "unreleased": unreleased,
               "enabled": summary["enabled"], "reason": self.reason}
        return meta, key_rows, click_rows, move_rows, action_rows, end, summary

    def _write(self, final=False, close_reason=""):
        """原子写侧车。final=False 是 1Hz 部分快照（meta.partial=True，无 _input_end）。"""
        try:
            if self.kt is None and self.mt is None:
                return
            with self._lock:
                meta, key_rows, click_rows, move_rows, action_rows, end, summary = self._build()
            meta["partial"] = not final
            end["close_reason"] = close_reason
            summary["close_reason"] = close_reason
            d = os.path.dirname(os.path.abspath(self.out))
            if d:
                os.makedirs(d, exist_ok=True)
            tmp = self.out + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps(meta, ensure_ascii=False) + "\n")
                for rows in (key_rows, click_rows, move_rows, action_rows):
                    for r in rows:
                        f.write(json.dumps(r, ensure_ascii=False) + "\n")
                if final:
                    f.write(json.dumps(end, ensure_ascii=False) + "\n")
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass
            os.replace(tmp, self.out)
            self._last_summary = summary
            self._last_write_error = None
        except Exception as e:
            self._last_write_error = "%s: %s" % (type(e).__name__, str(e)[:120])
            if final:
                self._last_summary = {"enabled": bool(self.enabled), "reason": self.reason,
                                      "out": self.out, "keys": 0, "clicks": 0, "moves": 0,
                                      "actions": 0, "long_presses": 0, "long_press_s": self.long_s}

    def stop(self, close_reason=""):
        """停线程并写最终侧车（含 _input_end）；返回 summary。"""
        if self.kt is None and self.mt is None:
            return {"enabled": False, "reason": self.reason, "out": None,
                    "keys": 0, "clicks": 0, "moves": 0, "actions": 0,
                    "long_presses": 0}
        if self._stopped:
            s = dict(self._last_summary or {})
            if self._last_write_error:
                s["write_error"] = self._last_write_error
            return s
        self._stopped = True
        self._stop_writer()
        self._stop_threads()
        self._write(True, close_reason)
        s = dict(self._last_summary or {"enabled": bool(self.enabled), "reason": self.reason,
                                        "out": self.out, "keys": 0, "clicks": 0, "moves": 0,
                                        "actions": 0, "long_presses": 0})
        if self._last_write_error:
            s["write_error"] = self._last_write_error
        return s

def load_input_file(path):
    """返回 (meta, events)；events 只含 key/mouse/act/move 行（不含 _meta/_end）。"""
    meta, events = {}, []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                r = json.loads(line)
                if "_input_meta" in r:
                    meta = r
                elif "_input_end" in r:
                    meta["_end"] = r
                else:
                    events.append(r)
    except Exception:
        pass
    return meta, events


def align_frames(row_times, events, kinds=("key", "mouse")):
    """把输入事件按「按下时刻」对齐到最近的一拍。

    row_times: 升序的拍相对时间（与 live_collect 的 row["t"] 同一时间轴）。
    events: load_input_file() 的事件（含 k/ev/t/act/name/dur/long）。
    只取 down（按下时刻是决策时刻）；返回每条 down 的
    {"t", "row", "row_t", "dt_ms", "k", "act", "name", "dur", "long"}。
    """
    rows = sorted(float(x) for x in row_times)
    if not rows:
        return []
    out = []
    for e in events:
        k = e.get("k")
        if k not in kinds:
            continue
        if k != "act" and e.get("ev") != "down":
            continue
        t = float(e.get("t", 0.0))
        i = bisect.bisect_left(rows, t)
        if i == 0:
            j = 0
        elif i >= len(rows):
            j = len(rows) - 1
        else:
            j = i if abs(rows[i] - t) <= abs(t - rows[i - 1]) else i - 1
        out.append({"t": t, "row": j, "row_t": rows[j],
                    "dt_ms": round((rows[j] - t) * 1000.0, 1),
                    "k": k, "act": e.get("act"),
                    "name": e.get("name") or e.get("note"), "dur": e.get("dur"),
                    "long": bool(e.get("long"))})
    return out


def summarize_alignment(aligned):
    if not aligned:
        return {"n": 0}
    d = sorted(abs(float(x.get("dt_ms") or 0.0)) for x in aligned)
    n = len(d)
    return {"n": n,
            "abs_dt_ms_p50": round(d[n // 2], 1),
            "abs_dt_ms_p90": round(d[min(n - 1, int(n * 0.9))], 1),
            "abs_dt_ms_max": round(d[-1], 1),
            "long": sum(1 for x in aligned if x.get("long")),
            "unmapped": sum(1 for x in aligned if x.get("act") is None)}
