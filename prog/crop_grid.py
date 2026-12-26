# -*- coding: utf-8 -*-
"""按四象限/自定义网格把大截图裁成小块（原生分辨率），便于逐块看清内容。

用法:
  py -u crop_grid.py <png> quad            # 四象限，各存 <stem>_q0..q3.png
  py -u crop_grid.py <png> box x0 y0 x1 y1 out.png
"""
import sys

from PIL import Image


def main():
    p = sys.argv[1]
    im = Image.open(p).convert("RGB")
    W, H = im.size
    stem = p.rsplit(".", 1)[0]
    mode = sys.argv[2] if len(sys.argv) > 2 else "quad"
    if mode == "quad":
        boxes = [
            (0, 0, W // 2, H // 2),
            (W // 2, 0, W, H // 2),
            (0, H // 2, W // 2, H),
            (W // 2, H // 2, W, H),
        ]
        for i, b in enumerate(boxes):
            out = f"{stem}_q{i}.png"
            im.crop(b).save(out)
            print(out, b, "->", im.crop(b).size)
    else:
        x0, y0, x1, y1 = (int(v) for v in sys.argv[3:7])
        out = sys.argv[7]
        im.crop((x0, y0, x1, y1)).save(out)
        print(out, (x0, y0, x1, y1), "->", im.crop((x0, y0, x1, y1)).size)


if __name__ == "__main__":
    main()
