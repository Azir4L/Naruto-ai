import sys, os, time
sys.path.insert(0, os.getcwd())
import relaunch as R
print("pid", R.pid(), "focus", R.focus())
R.tap(226, 1233); time.sleep(1.2)
R.tap(1270, 1216)
for i in range(8):
    time.sleep(6)
    print(i, R.pid(), R.focus())
R.shot("wn")
