import io, re
s = io.open("nrtact.c", encoding="utf-8").read()
i = s.find("static void do_index(")
j = s.find("do_hold_act")
print(s[i:j][:3000])
