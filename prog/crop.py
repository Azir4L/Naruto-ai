# -*- coding: utf-8 -*-
"""裁剪并可选放大图片，便于视觉模型看清局部。

用法:
    py -u crop.py <in.png> <out.png> <x0> <y0> <x1> <y1> [scale]
默认 scale=1。scale>1 用 LANCZOS 放大。
"""
import sys

from PIL import Image


def main():
    src, dst = sys.argv[1], sys.argv[2]
    x0, y0, x1, y1 = (int(v) for v in sys.argv[3:7])
    scale = float(sys.argv[7]) if len(sys.argv) > 7 else 1.0
    im = Image.open(src).convert("RGB")
    W, H = im.size
    x0, x1 = max(0, min(x0, W)), max(0, min(x1, W))
    y0, y1 = max(0, min(y0, H)), max(0, min(y1, H))
    im = im.crop((x0, y0, x1, y1))
    if scale != 1.0:
        im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
    im.save(dst)
    print(f"{dst} <- {src} box=({x0},{y0})-({x1},{y1}) out={im.width}x{im.height}")


if __name__ == "__main__":
    main()
