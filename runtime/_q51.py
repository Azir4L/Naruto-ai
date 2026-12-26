import io
s = io.open("autoplay.py", encoding="utf-8").read().splitlines()
def show(a,b):
    for i in range(a-1,b):
        print("%5d %s" % (i+1, s[i].rstrip()))
print("=== 290-330 ===");  show(290, 332)
print("=== 360-380 ===");  show(360, 380)
print("=== 400-415 ===");  show(400, 415)
print("=== 300-320 DPS ==="); show(300, 315)
