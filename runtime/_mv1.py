import time, pos_live as PM, nrtnet as NET

act = NET.ActClient()
def probe(d, mode, hold=0.5):
    act.send("act1 8"); time.sleep(0.32)
    p0 = PM.read()["self"]
    t0 = time.time()
    while time.time() - t0 < hold:
        act.send(("move %d" if mode == "move" else "act1 %d") % d)
        time.sleep(0.03)
    act.send("act1 8")
    p1 = PM.read()["self"]
    du = p1[0] - p0[0]
    dv = ((p1[1]-p0[1]) + (p1[2]-p0[2])) / 1.41421356
    return round(du, 3), round(dv, 3), [round(x,2) for x in p0]

print("self now", [round(x,2) for x in PM.read()["self"]], "dist", PM.read()["dist"])
for mode in ("move", "act1"):
    for d in (2, 6, 0, 4):
        print(mode, d, probe(d, mode))
act.close()
