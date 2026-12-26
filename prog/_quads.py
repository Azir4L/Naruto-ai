# -*- coding: utf-8 -*-
"""Split .cap/now_s.png (640x360 thumbnail) into quadrants for viewing."""
import os
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.normpath(os.path.join(HERE, "..", ".cap"))
SRC = os.path.join(CAP, "now_s.png")
im = Image.open(SRC)
w, h = im.size
quads = {
    "now_tl.png": (0, 0, w // 2, h // 2),
    "now_tr.png": (w // 2, 0, w, h // 2),
    "now_bl.png": (0, h // 2, w // 2, h),
    "now_br.png": (w // 2, h // 2, w, h),
}
for name, box in quads.items():
    q = im.crop(box)
    q = q.resize((q.width * 2, q.height * 2), Image.LANCZOS)
    p = os.path.join(CAP, name)
    q.save(p)
    print(name, q.size, os.path.getsize(p))
