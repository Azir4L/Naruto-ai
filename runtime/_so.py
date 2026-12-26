import sys, os, time
sys.path.insert(0, os.getcwd())
import relaunch as R
R.su("input keyevent 4")
time.sleep(5)
print("after back:", R.focus())
for i in range(10):
    time.sleep(8)
    f = R.focus() or ""
    print(i, f.split("u0 ")[-1].rstrip("}"))
R.shot("wo")
