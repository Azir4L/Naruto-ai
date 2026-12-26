import traceback, autoplay as A
ex = A.Expert(None, inject=False)
for i in range(12):
    st = ex.read()
    if st is None:
        print(i, "read()->None"); continue
    print(i, "orbs", st.get("orbs"), "orbs_o", st.get("orbs_o"), "_n", getattr(ex,"_opp_orb_n",None), "_v", getattr(ex,"_opp_orb_v",None))
