import sys, io, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import pos_live as PL, panel as P, nrtnet, relaunch as R

act = nrtnet.ActClient()
P.set_switch(P.SW_NO_REGEN, True)
P.set_switch(P.SW_ENEMY_ATK, False)
time.sleep(0.5)

def show(tag):
    st = PL.read()
    print("%-14s self=%s opp=%s dist=%.3f hS=%.3f hO=%.3f" % (
        tag, tuple(round(x,3) for x in st["self"]), tuple(round(x,3) for x in st["opp"]),
        st["dist"], st["hself"], st["hopp"]))
    return st

R.tap(*P.HUD_RESET); time.sleep(2.2)
P.summon_enemy(); time.sleep(1.6)
a = show("after summon")
for d,nm in ((2,"E"),(6,"W"),(0,"N"),(4,"S")):
    act.send("act1 %d" % d); time.sleep(0.8); act.send("act1 8"); time.sleep(0.35)
    b = show("walk " + nm)
    print("     dX=%.3f dZ=%.3f dh=%.3f" % (b["self"][0]-a["self"][0], b["self"][2]-a["self"][2], b["hself"]-a["hself"]))
    a = b

print("=== knockup: skill1 ===")
P.summon_enemy(); time.sleep(1.4)
act.send("act1 8"); time.sleep(0.3)
act.send("act1 10")
t0=time.time(); mx=0.0
while time.time()-t0 < 3.0:
    st = PL.read()
    if st["hopp"] > mx: mx = st["hopp"]
    if st["hopp"] > 0.05:
        print("  t=%.2f hO=%.3f dist=%.3f" % (time.time()-t0, st["hopp"], st["dist"]))
    time.sleep(0.12)
print("max hO = %.3f" % mx)
act.close()
