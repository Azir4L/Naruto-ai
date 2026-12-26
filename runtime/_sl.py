import sys, os
sys.path.insert(0, os.getcwd())
import relaunch as R
R.shot("wl")
print("pid", R.pid())
print("focus", R.focus())
