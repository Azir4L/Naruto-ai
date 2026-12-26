import time
import autoplay as AP, nrtnet, pos_live as PL
act = nrtnet.ActClient(); ex = AP.Expert(act)
for i in range(8):
    st = ex.read()
    if not st:
        print(i, "None"); time.sleep(0.2); continue
    print(i, "self", tuple(round(x,2) for x in st["self"]), "opp", tuple(round(x,2) for x in st["opp"]), "dist", round(st["dist"] or -1,2))
    time.sleep(0.2)
act.close()
