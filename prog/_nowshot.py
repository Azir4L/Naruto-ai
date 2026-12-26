import os, sys
import numpy as np
from PIL import Image
HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.normpath(os.path.join(HERE, "..", "runtime"))
CAP = os.path.normpath(os.path.join(HERE, "..", ".cap"))
sys.path.insert(0, RUN)
import relaunch as R  # noqa: E402

arr = R.grab(tries=3)          # (1440,2560,3) RGB
im = Image.fromarray(arr.astype("uint8"))
out = os.path.join(CAP, "now_s.png")
im.thumbnail((640, 360))
im.save(out)
print(out, os.path.getsize(out), im.size)
