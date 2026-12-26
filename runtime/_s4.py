import time, relaunch as R
R.tap(2280, 1115, wait=4.0)
im = R.shot("ex3")
print("ok", im.shape)
