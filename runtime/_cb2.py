import sys, os, numpy as np
sys.path.insert(0, os.getcwd())
import relaunch as R
from PIL import Image
im = R.grab()
crop = im[1075:1165, 140:340]
Image.fromarray(crop).resize((crop.shape[1]*4, crop.shape[0]*4), Image.NEAREST).save("../.cap/chkbox2.png")
print("saved", crop.shape)
