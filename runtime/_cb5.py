import sys, os, numpy as np
sys.path.insert(0, os.getcwd())
import relaunch as R
im = R.grab()
crop = im[1190:1275, 165:290]
r = crop[:,:,0].astype(int); g = crop[:,:,1].astype(int); b = crop[:,:,2].astype(int)
green = (g > r + 25) & (g > b + 25)
print("green px", int(green.sum()))
print("mean rgb", int(r.mean()), int(g.mean()), int(b.mean()))
