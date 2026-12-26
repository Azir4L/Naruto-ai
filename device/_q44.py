import io, re
s = io.open("nrtact.c", encoding="utf-8").read()
i = s.find("nrt_btn_pos")
print(s[max(0,i-500):i+900])
