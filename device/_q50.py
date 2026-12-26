import io
s = io.open("nrtact.c", encoding="utf-8").read()
i = s.find("do_index")
print("first at", i)
print(s[max(0,i-1500):i+1500])
