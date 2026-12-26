# -*- coding: utf-8 -*-
"""_mv2 -- 摇杆「重新按下」到底为什么丢：扫 松杆后间隔 与 是否重新 finger_down。"""
import time, pos_live as PM, nrtnet as NET

act = NET.ActClient()
SQ2 = 1.41421356

def rd():
    d = PM.read()
    s = d["self"]
    return s[0], (s[1] + s[2]) / SQ2

def hold(d, sec=0.5, cmd="act1"):
    t0 = time.time()
    while time.time() - t0 < sec:
        act.send(("%s %d" % (cmd, d)))
        time.sleep(0.03)

def rel():
    act.send("act1 8")

print("start", [round(x, 2) for x in PM.read()["self"]])

# A) 扫「松杆 -> 再按」的间隔
for gap in (0.30, 0.50, 0.80, 1.20):
    ok = 0
    res = []
    for d in (2, 6, 0, 4):
        rel(); time.sleep(gap)
        u0, v0 = rd()
        hold(d)
        rel()
        u1, v1 = rd()
        m = abs(u1-u0) + abs(v1-v0)
        res.append(round(m, 2))
        if m > 0.30:
            ok += 1
    print("gap %.2f  ok %d/4  moves %s  x=%.2f" % (gap, ok, res, rd()[0]))

# B) 不松杆连续改向（每次 0.5s）
rel(); time.sleep(0.4)
print("--- continuous (no release between dirs) ---")
seq = [2, 6, 0, 4, 2, 6, 0, 4]
moved = 0
for d in seq:
    u0, v0 = rd()
    hold(d)
    u1, v1 = rd()
    m = abs(u1-u0) + abs(v1-v0)
    print("  dir %d  move %.2f  x=%.2f" % (d, m, u1))
    if m > 0.30:
        moved += 1
print("continuous ok %d/%d" % (moved, len(seq)))
rel()
act.close()
