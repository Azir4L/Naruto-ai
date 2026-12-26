import sys, os
sys.path.insert(0, os.getcwd())
import relaunch as R
R.shot("wm")
print("focus", R.focus())
