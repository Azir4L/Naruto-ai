import io
s = io.open("arena.py", encoding="utf-8").read()
lines = s.split("\n")
for i, ln in enumerate(lines, 1):
    if any(k in ln for k in ["决斗", "练习", "训练", "单挑", "对决", "退出", "tap"]):
        print("%4d %s" % (i, ln.rstrip()[:120]))
