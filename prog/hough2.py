import sys, cv2, numpy as np
p, x0, y0 = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
im = cv2.imread(p)
g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
roi = g[y0:y0+600, x0:x0+600]
roi = cv2.medianBlur(roi, 5)
for p2 in (40, 60, 80, 110):
    c = cv2.HoughCircles(roi, cv2.HOUGH_GRADIENT, dp=1.2, minDist=200,
                         param1=120, param2=p2, minRadius=80, maxRadius=200)
    if c is None:
        print('p2',p2,'none'); continue
    c = np.round(c[0]).astype(int)
    print('p2',p2,'n',len(c))
    for x,y,r in c[:8]:
        print('   crop(%d,%d) r=%d  -> full (%d,%d)' % (x,y,r,x+x0,y+y0))
