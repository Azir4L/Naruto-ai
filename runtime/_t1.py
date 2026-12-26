import autoplay as AP
import nrt_actions as A
ex = AP.Expert(None, inject=False)
for nm in ["attack","skill1","skill3","ult_a","ult_b","ult_c"]:
    i = AP.NAME_IDX[nm]
    print("%-7s idx %2d min_orbs %d cd %5.2f reach %5.2f dps(1.5) %.4f dps(0.9) %.4f" % (
        nm, i, A.min_orbs(i), AP.cd_of(nm), ex.reach_of(nm), ex.dps_of(nm,1.5), ex.dps_of(nm,0.9)))
