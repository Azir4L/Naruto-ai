# -*- coding: utf-8 -*-
"""Tiny local OCR for the watch-count label under each highlight-list button.

Reads the white digits right of the blue two-person icon. Templates are
built from game screenshots in runtime/hl_ocr_templates.npz.
"""
import os
import numpy as np
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
TPL_PATH = os.path.join(HERE, "hl_ocr_templates.npz")
_TPL = None

def _templates():
    global _TPL
    if _TPL is None:
        z = np.load(TPL_PATH)
        _TPL = {k: z[k].astype(np.float32) for k in z.files}
    return _TPL

def _glyphs_from_crop(sub):
    white = ((sub.min(axis=2) > 165) &
             ((sub.max(axis=2) - sub.min(axis=2)) < 70)).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(white, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if a < 12 or h < 10:
            continue
        core = (lab[y:y+h, x:x+w] == i).astype(np.float32)
        nw = max(1, min(24, int(round(w * 24.0 / max(1, h)))))
        g = cv2.resize(core, (nw, 24), interpolation=cv2.INTER_AREA)
        canvas = np.zeros((24, 24), dtype=np.float32)
        x0 = (24 - nw) // 2
        canvas[:, x0:x0 + min(nw, 24 - x0)] = g[:, :max(0, min(nw, 24 - x0))]
        out.append((int(x), canvas))
    out.sort(key=lambda t: t[0])
    return [c for _, c in out]

def read_count(img_rgb, cy):
    """Return integer watch count for a row whose orange button center is y=cy."""
    try:
        sub = img_rgb[cy + 45:cy + 105, 2170:2340]
        gs = _glyphs_from_crop(sub)
        if not gs:
            return None
        tpl = _templates()
        digits = []
        for g in gs:
            best = None
            for d, t in tpl.items():
                e = float(np.mean((g - t) ** 2))
                if best is None or e < best[0]:
                    best = (e, d)
            if best is None or best[0] > 0.16:
                return None
            digits.append(best[1])
        s = "".join(digits)
        if not s or len(s) > 5:
            return None
        return int(s)
    except Exception:
        return None
