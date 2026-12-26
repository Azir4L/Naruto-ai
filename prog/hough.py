import sys, cv2, numpy as np
p = sys.argv[1]
im = cv2.imread(p)
g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
g = cv2.medianBlur(g, 5)
for lo, hi, rmin, rmax in [(60,200,40,140),(30,255,40,140),(100,255,60,200)]:
    c = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT, dp=1.5, minDist=120,
                         param1=lo, param2=hi, minRadius=rmin, maxRadius=rmax)
    if c is None:
        print(lo,hi,'none'); continue
    c = np.round(c[0]).astype(int)
    print(lo,hi,'n=',len(c))
    for x,y,r in c[:30]:
        print('  ', x,y,r)
