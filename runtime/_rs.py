import time
import relaunch as R
import htable as HT
R.tap(1024, 88)
time.sleep(2.0)
print("pair after reset", HT.read_pair())
