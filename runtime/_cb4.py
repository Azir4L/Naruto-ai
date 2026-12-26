import sys, os, numpy as np
sys.path.insert(0, os.getcwd())
import relaunch as R
im = R.grab()
# 精确定位勾选框：在 x 140..260, y 1180..1260 找灰/白边框方块
sub = im[1170:1270, 130:280]
r = sub[:,:,0].astype(int); g = sub[:,:,1].astype(int); b = sub[:,:,2].astype(int)
bright = (r+g+b)/3
edge = (bright > 90) & (bright < 200)
ys, xs = np.where(edge)
print("edge px", len(xs))
if len(xs):
    print("rel x %d..%d  y %d..%d  -> abs x %d..%d y %d..%d"
          % (xs.min(), xs.max(), ys.min(), ys.max(),
             130+xs.min(), 130+xs.max(), 1170+ys.min(), 1170+ys.max()))
    print("center abs (%d, %d)" % (130+(xs.min()+xs.max())//2, 1170+(ys.min()+ys.max())//2))
