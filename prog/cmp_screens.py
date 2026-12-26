# -*- coding: utf-8 -*-
"""把当前帧与若干参考帧比较，判断当前处于哪个界面（不依赖看图）。

用法:
  py -u cmp_screens.py <cur.png> <ref1.png> <ref2.png> ...

对每个参考帧输出：
  mad     平均绝对差（0~255），越小越像
  dmean   两帧整体均值差
  hdiff   直方图距离（0~1）
  lm      左半 / 右半的 mad，帮助区分"同一场景不同站位"
按 mad 升序打印。
"""
import sys

import numpy as np
from PIL import Image


def load(p, size=(640, 360)):
    return np.asarray(Image.open(p).convert("RGB").resize(size, Image.BILINEAR)).astype(float)


def stats(a, b):
    d = np.abs(a - b)
    mad = float(d.mean())
    h1 = np.histogram(a.mean(axis=2), bins=32, range=(0, 255))[0].astype(float)
    h2 = np.histogram(b.mean(axis=2), bins=32, range=(0, 255))[0].astype(float)
    h1 /= max(1.0, h1.sum())
    h2 /= max(1.0, h2.sum())
    hd = float(np.abs(h1 - h2).sum() / 2)
    w = a.shape[1]
    return mad, float(a.mean() - b.mean()), hd, float(d[:, :w // 2].mean()), float(d[:, w // 2:].mean())


def main():
    cur_p = sys.argv[1]
    cur = load(cur_p)
    print(f"cur {cur_p} mean={cur.mean():.1f}")
    rows = []
    for p in sys.argv[2:]:
        try:
            ref = load(p)
        except Exception as e:  # noqa: BLE001
            print(f"  skip {p}: {e}")
            continue
        rows.append((stats(cur, ref), p))
    rows.sort()
    for (mad, dm, hd, lm, rm), p in rows:
        print(f"  mad={mad:6.2f} dmean={dm:+7.2f} histdist={hd:.3f} "
              f"left={lm:6.2f} right={rm:6.2f}  {p}")


if __name__ == "__main__":
    main()
