import sys, io, time, statistics
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import pos_live as PL, panel as P, relaunch as R

P.set_switch(P.SW_ENEMY_ATK, False)
R.tap(*P.HUD_RESET); time.sleep(2.5)
P.summon_enemy(); time.sleep(1.5)

hs, ho = [], []
t0=time.time()
while time.time()-t0 < 20.0:
    st = PL.read()
    hs.append(st["hself"]); ho.append(st["hopp"])
    time.sleep(0.08)

def stat(name, a):
    a=sorted(a)
    n=len(a)
    q=lambda p: a[min(n-1,int(p*n))]
    print("%-6s n=%d min=%.4f p50=%.4f p90=%.4f p99=%.4f max=%.4f  >=1.0:%d  >=0.60:%d  >=0.22:%d  ==0:%d" % (
        name, n, a[0], q(.5), q(.9), q(.99), a[-1],
        sum(1 for x in a if x>=1.0), sum(1 for x in a if x>=0.60),
        sum(1 for x in a if x>=0.22), sum(1 for x in a if x==0)))
stat("self", hs); stat("opp", ho)
