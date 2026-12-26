import time, relaunch as R
R.tap(1688, 315, wait=2.0)
im = R.shot("ex4")
print("ok", im.shape)
