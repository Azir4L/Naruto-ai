# -*- coding: utf-8 -*-
"""直接量：move <d> 与 act1 <d> 哪个能真的推动角色。"""
import sys, time
sys.path.insert(0, ".")
import nrtnet, pos_live as PL

c = nrtnet.ActClient()

def uvp():
    r = PL.read() or {}
    p = r.get("self")
    return None if not p else (p[0], (p[1]+p[2])/1.4142135623730951)

def run(label, cmd, secs=0.6):
    c.send("act1 8"); time.sleep(0.25)
    a = uvp()
    t0 = time.time()
    n = 0
    while time.time() - t0 < secs:
        c.send(cmd); n += 1
        time.sleep(0.03)
    c.send("act1 8"); time.sleep(0.2)
    b = uvp()
    if not a or not b:
        print("%-14s NO POS" % label); return
    print("%-14s n=%2d  du=%+.3f  dv=%+.3f" % (label, n, b[0]-a[0], b[1]-a[1]))

run("move 2 (E)",   "move 2")
run("act1 2 (E)",   "act1 2")
run("move 6 (W)",   "move 6")
run("act1 6 (W)",   "act1 6")
run("move 0 (N)",   "move 0")
run("act1 0 (N)",   "act1 0")
c.close()
