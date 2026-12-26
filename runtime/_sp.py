import sys, os, time
sys.path.insert(0, os.getcwd())
import relaunch as R
R.tap(2191, 1082)
for i in range(6):
    time.sleep(4)
    f = (R.focus() or "").split("u0 ")[-1].rstrip("}")
    print(i, f)
R.shot("wp")
