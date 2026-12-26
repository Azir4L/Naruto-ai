# -*- coding: utf-8 -*-
"""hostshot.py -- 主机侧零 adb 截图读 HUD 血条（2026-12-15）

PrintWindow(RenderWindow, PW_RENDERFULLCONTENT) 实测 ~30 ms/帧（2480x1395），
不走 adb RAW 14MB，也不占模拟器内核；2Hz 采样占主机 CPU 约 5%。
返回的 HP 比例与 fastshot 同口径（血条红色像素占比）。
"""
import ctypes
import time
from ctypes import wintypes

import numpy as np

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

HP_ROW = 94
HP_SELF_X = (238, 686)
HP_OPP_X = (1810, 2264)

_S = {}


class _BIH(ctypes.Structure):
    _fields_ = [
        ('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG), ('biHeight', wintypes.LONG),
        ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD),
        ('biCompression', wintypes.DWORD), ('biSizeImage', wintypes.DWORD),
        ('biXPelsPerMeter', wintypes.LONG), ('biYPelsPerMeter', wintypes.LONG),
        ('biClrUsed', wintypes.DWORD), ('biClrImportant', wintypes.DWORD),
    ]


def _find_hwnd():
    mains = []

    def cb(h, l):
        if user32.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(h, b, 128)
            if b.value == 'LDPlayerMainFrame':
                mains.append(h)
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    for m in mains:
        kids = []

        def ccb(h, l):
            b = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(h, b, 128)
            if b.value == 'RenderWindow' and user32.IsWindowVisible(h):
                r = wintypes.RECT()
                user32.GetClientRect(h, ctypes.byref(r))
                if r.right >= 800 and r.bottom >= 600:
                    kids.append(h)
            return True

        user32.EnumChildWindows(m, EnumProc(ccb), 0)
        if kids:
            return kids[0]
    return 0


def _release():
    try:
        if _S.get('bmp'):
            gdi32.DeleteObject(_S['bmp'])
        if _S.get('mdc'):
            gdi32.DeleteDC(_S['mdc'])
        if _S.get('hdc') and _S.get('hwnd'):
            user32.ReleaseDC(_S['hwnd'], _S['hdc'])
    except Exception:
        pass
    _S.clear()


def _ensure():
    h = _S.get('hwnd') or 0
    if not h or not user32.IsWindow(h):
        _release()
        h = _find_hwnd()
        if not h:
            return None
        _S['hwnd'] = h
    r = wintypes.RECT()
    user32.GetClientRect(h, ctypes.byref(r))
    w, hh = int(r.right), int(r.bottom)
    if w < 800 or hh < 600:
        return None
    if _S.get('w') != w or _S.get('h') != hh:
        _release()
        _S['hwnd'] = h
        hdc = user32.GetDC(h)
        mdc = gdi32.CreateCompatibleDC(hdc)
        bmp = gdi32.CreateCompatibleBitmap(hdc, w, hh)
        gdi32.SelectObject(mdc, bmp)
        buf = ctypes.create_string_buffer(w * hh * 4)
        _S.update({'w': w, 'h': hh, 'hdc': hdc, 'mdc': mdc, 'bmp': bmp, 'buf': buf})
    return _S


def _grab():
    s = _ensure()
    if not s:
        return None
    h, w, hh = s['hwnd'], s['w'], s['h']
    ok = user32.PrintWindow(h, s['mdc'], 2)
    if not ok:
        return None
    bi = _BIH()
    bi.biSize = ctypes.sizeof(_BIH)
    bi.biWidth = w
    bi.biHeight = -hh
    bi.biPlanes = 1
    bi.biBitCount = 32
    bi.biCompression = 0
    gdi32.GetDIBits(s['mdc'], s['bmp'], 0, hh, s['buf'], ctypes.byref(bi), 0)
    a = np.frombuffer(s['buf'], dtype=np.uint8, count=w * hh * 4).reshape(hh, w, 4)
    return a


def _ratio(row_bgrx, x0, x1):
    sub = row_bgrx[:, x0:x1, :3].astype(np.int16)
    b, g, r = sub[:, :, 0], sub[:, :, 1], sub[:, :, 2]
    red = (r > 150) & ((r - g) > 90) & ((r - b) > 90)
    return float(red.mean())


def hp():
    """返回 (self_ratio, opp_ratio)；不在战斗/抓不到返回 (None, None)。"""
    a = _grab()
    if a is None:
        return (None, None)
    h, w = a.shape[0], a.shape[1]
    sc = w / 2560.0
    ry = int(round(HP_ROW * sc))
    y0, y1 = max(0, ry - 2), min(h, ry + 3)
    sx0, sx1 = int(round(HP_SELF_X[0] * sc)), int(round(HP_SELF_X[1] * sc))
    ox0, ox1 = int(round(HP_OPP_X[0] * sc)), int(round(HP_OPP_X[1] * sc))
    band = a[y0:y1]
    s = _ratio(band, sx0, sx1)
    o = _ratio(band, ox0, ox1)
    if s < 0.02 and o < 0.02:
        return (None, None)
    return (min(1.0, s), min(1.0, o))


def state():
    s, o = hp()
    return {'hp_self': s, 'hp_opp': o}


if __name__ == '__main__':
    t0 = time.time()
    for i in range(3):
        print(state(), round((time.time() - t0) * 1000, 1), flush=True)
        time.sleep(0.15)