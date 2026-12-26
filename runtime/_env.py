import time
import relaunch as R
import pos_live as PL
import htable as HT
p = R.pid()
print("pid", p)
print("focus", R.focus()[:80] if hasattr(R,'focus') else "n/a")
st = PL.read()
print("self", st.get("self"), "opp", st.get("opp"))
print("dist", st.get("dist"), "pos_ok", st.get("pos_ok"), st.get("pos_why"))
print("hp", HT.read_pair())
