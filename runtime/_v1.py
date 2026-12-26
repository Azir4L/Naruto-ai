import io, re
p = "pos_live.py"
s = io.open(p, encoding="utf-8").read()
for k in ["import math", "SQ2", "JUMP_MAX", "JUMP_HOLD_MAX", "'hold'", "pos_why"]:
    print(k, "->", s.count(k))
i = s.find("_CLEAN['total'] += 1")
print("---- clean block ----")
print(s[i-80:i+1400])
