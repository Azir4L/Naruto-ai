import os
from PIL import Image
HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.normpath(os.path.join(HERE, "..", ".cap"))
src = os.path.join(CAP, "cur.png")
dst = os.path.join(CAP, "cur_s3.png")
im = Image.open(src)
im.thumbnail((640, 360))
im.save(dst)
print(dst, os.path.getsize(dst), im.size)
