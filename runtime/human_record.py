# -*- coding: utf-8 -*-
"""真人手打对局记录器：抓触摸事件流 + 尽力采内存状态，落盘 jsonl。

## 为什么用 getevent 而不是复用 autoplay

`autoplay.py` 的记录是「规则专家自己决策 + 自己执行」，拿不到人的操作。
用户手打时，宿主鼠标/触摸会被雷电注入到 guest 的 `/dev/input/event4`（"input"，
ABS_MT_POSITION_X max 2559 / Y max 1439，正好对应 2560x1440）；`event7`
"nrt-virtual-touch" 是 nrtact 的虚拟设备，也一并监听以防混淆。

## 数据格式（每行一条 json）

    {"type":"touch","wall":...,"mono":...,"dev":...,"pts":[[slot,x,y],...]}
    {"type":"state","wall":...,"pos_ok":...,"src":...,"self":[x,y,z],
     "opp":[x,y,z],"dist":...,"hp_s":...,"hp_o":...}
    {"type":"meta","wall":...,"event":"start"/"stop","dev":...,"hz":...}

`mono` 是内核 CLOCK_MONOTONIC 秒（与游戏录像时间轴对齐用），`wall` 是本机墙上时钟。

## 注意

- 状态线程**只读** `pos_live.read()` 与 `nrt_state.read(validate=False, with_orbs=False)`；
  绝不调 `with_orbs=True`（会触发三轮复位 + tap 屏幕，干扰用户操作）。
- 实战/观战场景下三表（transform/hp_side/orb_field）可能失效，状态字段会是 None
  或垃圾值 —— 这是**预期的**，触摸序列才是主数据，不要因为状态脏就丢弃整批。
- 每行写完立即 flush，`job_kill` 掉进程也不丢已记的帧。

## 用法

    py -u runtime/human_record.py --duration 3 --out .cap/human-selftest.jsonl  # 自检
    py -u runtime/human_record.py --duration 900 --out .cap/human-1114.jsonl   # 正式
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

ADB = "D:/leidian/LDPlayer14/adb.exe"
SERIAL = "emulator-5554"
DEVS = ["/dev/input/event4", "/dev/input/event7"]
CAP = os.path.join(ROOT, ".cap")

# getevent -t 输出： [  12345.678901] /dev/input/event4: 0003 0035 00000320
LINE = re.compile(
    r"^\[\s*([0-9.]+)\]\s+(/dev/input/event\d+):\s+"
    r"([0-9a-fA-F]{4})\s+([0-9a-fA-F]{4})\s+([0-9a-fA-F]+)")

EV_SYN, EV_KEY, EV_ABS = 0x00, 0x01, 0x03
SYN_REPORT = 0x00
ABS_MT_SLOT = 0x2F
ABS_MT_TRACKING_ID = 0x39
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36


class Recorder(object):
    def __init__(self, out, hz=10.0, with_state=True):
        self.out = out
        self.hz = hz
        self.with_state = with_state
        self.lock = threading.Lock()
        self.fp = io.open(out, "w", encoding="utf-8", newline="\n")
        self.stop = threading.Event()
        self.n_touch = 0
        self.n_state = 0

    def write(self, rec):
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
        with self.lock:
            self.fp.write(line + "\n")
            self.fp.flush()

    def meta(self, event, **kw):
        d = {"type": "meta", "wall": time.time(), "event": event}
        d.update(kw)
        self.write(d)

    def touch_loop(self):
        cmd = [ADB, "-s", SERIAL, "shell", "getevent", "-t"] + DEVS
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 text=True, encoding="utf-8", errors="replace", bufsize=1)
        except Exception as e:
            self.meta("getevent_failed", error=repr(e))
            return
        slots = {}
        cur = 0
        mono = 0.0
        dev = DEVS[0]
        try:
            for raw in p.stdout:
                if self.stop.is_set():
                    break
                m = LINE.match(raw.strip())
                if not m:
                    continue
                mono = float(m.group(1))
                dev = m.group(2)
                typ, code, val = (int(m.group(3), 16), int(m.group(4), 16),
                                  int(m.group(5), 16))
                if typ == EV_ABS:
                    s = slots.setdefault(cur, {"x": 0, "y": 0, "active": False})
                    if code == ABS_MT_SLOT:
                        cur = val
                        slots.setdefault(cur, {"x": 0, "y": 0, "active": False})
                    elif code == ABS_MT_TRACKING_ID:
                        s["active"] = (val != 0xFFFFFFFF)
                    elif code == ABS_MT_POSITION_X:
                        s["x"] = val
                    elif code == ABS_MT_POSITION_Y:
                        s["y"] = val
                elif typ == EV_KEY:
                    pass
                elif typ == EV_SYN and code == SYN_REPORT:
                    pts = [[s, v["x"], v["y"]] for s, v in slots.items() if v["active"]]
                    if pts:
                        self.n_touch += 1
                        self.write({"type": "touch", "wall": time.time(),
                                    "mono": mono, "dev": dev, "pts": pts})
        finally:
            try:
                p.terminate()
            except Exception:
                pass

    def state_loop(self):
        if not self.with_state:
            return
        try:
            import pos_live as PL
        except Exception:
            PL = None
        try:
            import nrt_state as NS
        except Exception:
            NS = None
        dt = 1.0 / max(1.0, self.hz)
        while not self.stop.is_set():
            rec = {"type": "state", "wall": time.time()}
            try:
                p = PL.read() if PL is not None else {}
                rec.update({"pos_ok": p.get("pos_ok"), "src": p.get("src"),
                            "self": p.get("self"), "opp": p.get("opp"),
                            "dist": p.get("dist"), "dep_self": p.get("dep_self"),
                            "dep_opp": p.get("dep_opp"), "hself": p.get("hself"),
                            "hopp": p.get("hopp")})
            except Exception as e:
                rec["pos_err"] = repr(e)
            try:
                s = NS.read(validate=False, with_orbs=False) if NS is not None else {}
                rec["hp_s"] = (s.get("self") or {}).get("ratio")
                rec["hp_o"] = (s.get("opp") or {}).get("ratio")
            except Exception as e:
                rec["hp_err"] = repr(e)
            self.n_state += 1
            self.write(rec)
            self.stop.wait(dt)

    def run(self, duration):
        self.meta("start", dev=",".join(DEVS), hz=self.hz,
                  with_state=self.with_state, duration=duration)
        th = []
        for fn in (self.touch_loop, self.state_loop):
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            th.append(t)
        try:
            if duration > 0:
                self.stop.wait(duration)
                self.stop.set()
            else:
                while not self.stop.is_set():
                    time.sleep(0.5)
        except KeyboardInterrupt:
            self.stop.set()
        time.sleep(0.4)
        self.meta("stop", n_touch=self.n_touch, n_state=self.n_state)
        self.fp.close()
        print(u"[human_record] 完成 touch=%d state=%d -> %s"
              % (self.n_touch, self.n_state, self.out))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--duration", type=float, default=900.0,
                    help=u"秒；0 = 直到被 kill")
    ap.add_argument("--hz", type=float, default=10.0)
    ap.add_argument("--no-state", action="store_true")
    a = ap.parse_args()
    if not os.path.isdir(CAP):
        os.makedirs(CAP)
    out = a.out or os.path.join(
        CAP, "human-%s.jsonl" % time.strftime("%Y%m%d-%H%M%S"))
    if not os.path.isabs(out):
        out = os.path.join(ROOT, out)
    Recorder(out, hz=a.hz, with_state=(not a.no_state)).run(a.duration)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
