import io, re
s = io.open("nrtact.c", encoding="utf-8").read()
i = s.find("do_act1")
print(s[i-200:i+2200])
