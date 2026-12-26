import time, relaunch as R
# 退出训练场：HUD 暂停 -> 退出战斗
R.tap(2480, 50, wait=2.0)
R.tap(1000, 910, wait=3.0)
im = R.shot("ex1")
print("ok", im.shape)
