# -*- coding: utf-8 -*-
"""用「走位把双方分开」来验证 self_t / opp_t 是否各自独立跟随时。

★ 为什么要这一步：2026-11-11 定位到 self_t=0x76515f716000 / opp_t=0x76515f7a2240
  （来自 KHPlayerActor+0x050 + AI_Active 区分），但当时两者坐标**完全相同**
  (7.7438, -0.7594) —— 因为「改变敌人位置」把对手瞬移到了我方身上。
  必须先把双方分开，才能确认两个地址确实是两个独立角色。

用法: py -u _verify_two.py
"""
import json
import os
import subprocess
import sys
import time

import mem_dd as MD
import transform as T

ADB = MD.ADB
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "ckpt", "_verify_two.json")
Q = 4294967296.0


def real_pid():
    r = subprocess.run([ADB, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=60)
    s = (r.stdout or b"").decode("utf-8", "replace").strip()
    return int(s.split()[0]) if s else None


def pos(pid, t):
    b = MD.read(pid, t + 0x80, 0x30, gap=0)
    if not b or len(b) < 0x30:
        return None
    def c(o):
        return int.from_bytes(b[o:o + 8], "little", signed=True) / Q
    return (round(c(0), 4), round(c(0x10), 4), round(c(0x20), 4))


def tap(x, y, w=1.0):
    subprocess.run([ADB, "shell", "input", "tap", str(x), str(y)],
                   capture_output=True, timeout=40)
    time.sleep(w)


def drag(dx, dy, ms=2000):
    sx, sy = T.STICK
    subprocess.run([ADB, "shell", "input", "swipe",
                    str(sx), str(sy), str(sx + dx), str(sy + dy), str(ms)],
                   capture_output=True, timeout=max(9.0, ms / 1000.0 + 6))
    time.sleep(0.5)


def dist(a, b):
    if not a or not b:
        return None
    return round(((a[0] - b[0]) ** 2 + ((a[1] - b[1]) + (a[2] - b[2])) ** 2 / 2.0) ** 0.5, 4)


def main():
    pid = real_pid()
    if not pid:
        print("游戏没在跑")
        return 2
    tc = json.load(open(os.path.join(HERE, "..", "models", "transform.json"),
                       "r", encoding="utf-8"))
    self_t = int(tc["self_t"], 16)
    opp_t = int(tc["opp_t"], 16)
    print("[2x] pid=%d self_t=%#x opp_t=%#x" % (pid, self_t, opp_t), flush=True)

    rows = []

    def rec(tag):
        s = pos(pid, self_t)
        o = pos(pid, opp_t)
        rows.append({"tag": tag, "self": s, "opp": o, "dist": dist(s, o)})
        print("   %-10s self=%s opp=%s dist=%s"
              % (tag, s, o, dist(s, o)), flush=True)
        return s, o

    rec("start")

    # 走位（选能走的方向走两段）
    best = (0.0, None)
    for dx, dy, nm in ((-340, 0, "W"), (340, 0, "E"), (0, -340, "N"), (0, 340, "S")):
        p0 = pos(pid, self_t)
        drag(dx, dy, 1500)
        p1 = pos(pid, self_t)
        if not p0 or not p1:
            continue
        dv = max(abs(p1[0] - p0[0]), abs(p1[2] - p0[2]))
        print("   %s 我方位移 %.2f" % (nm, dv), flush=True)
        if dv > best[0]:
            best = (dv, (dx, dy, nm))
    rec("after-walk")

    if best[1]:
        drag(*best[1][:2], ms=2400)
        drag(*best[1][:2], ms=2400)
        rec("walk-2")

    # 召唤：对手应该跳到我方位置
    tap(72, 504, 0.9)
    tap(1085, 490, 1.8)
    tap(1344, 392, 1.0)
    time.sleep(1.8)
    rec("after-summon")

    # 再走开：我方动、对手不动
    if best[1]:
        drag(*best[1][:2], ms=2400)
        time.sleep(0.6)
        s, o = rec("walk-away")

    ok = False
    if len(rows) >= 4:
        s0, o0 = rows[0]["self"], rows[0]["opp"]
        s1, o1 = rows[1]["self"], rows[1]["opp"]
        # 判据：走位时 self 变、opp 基本不变；召唤后 opp 跳到 self 附近
        self_moved = s0 and s1 and max(abs(s1[0] - s0[0]), abs(s1[2] - s0[2])) > 1.0
        opp_still = o0 and o1 and max(abs(o1[0] - o0[0]), abs(o1[2] - o0[2])) < 1.0
        after = [r for r in rows if r["tag"] == "after-summon"]
        opp_near = bool(after) and after[0]["dist"] is not None and after[0]["dist"] < 1.5
        ok = bool(self_moved and opp_still and opp_near)
        print("[2x] 我方走位=%s 对手静止=%s 召唤后贴身=%s → %s"
              % (self_moved, opp_still, opp_near,
                 "★ 两个地址独立且正确" if ok else "✗ 判据未通过"), flush=True)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "t": time.time(), "self_t": hex(self_t),
                   "opp_t": hex(opp_t), "rows": rows, "ok": ok}, f,
                  ensure_ascii=False, indent=1)
    print("[2x] → %s" % OUT, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
