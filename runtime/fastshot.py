#!/usr/bin/env python
"""
fastshot.py —— 亚 0.3 秒截图（raw screencap + 只取需要的行，单次 adb 往返）

实测（2026-11-02 ~ 11-03，雷电 / Android 14）
--------------------------------------------------
    screencap -p（设备侧 PNG 编码）          3.9 ~ 4.2 s
    exec-out screencap -p                    4.0 ~ 4.4 s
    screencap raw 写设备文件                 0.12 ~ 0.25 s（设备内耗时）
    screencap raw + tail/head 切行 + exec-out 0.245 s  ← 本文件做法（一次往返）
    旧做法（截图 + 多次 adb shell dd）        1.2 s

关键踩坑
--------
1. 这台雷电的 `/system/bin/dd` 是残的：任何 `dd ...` 都返回 `dd: no such tool`。
   必须用 `toybox dd`，或者更省事 —— 直接用 `tail -c +N | head -c M`（tail/head 正常）。
2. raw 头 16 字节 `[u32 w][u32 h][u32 fmt][u32 colorspace]`，fmt=1 → RGBA_8888，
   文件大小 = 16 + w*h*4 = 14745616。
3. 只能用 `exec-out`（二进制安全）；`adb shell` 会把 \r\n 转义搞坏二进制。
4. 用 `tail -c` 而不是 `dd`，字节数精确对齐 —— dd 的 bs/obs 会补零或多吐字节。

用法
----
    import fastshot
    st = fastshot.state()          # {'hp_self','hp_opp','orbs','orbs_detail'} 约 0.25 s
    hp = fastshot.hp()             # (self, opp)
    o  = fastshot.orbs()           # 0..4
"""
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
# ★ 2026-11-17 MuMu 迁移：原来是 `os.environ.get(..., 雷电路径)` 的 env-default 写法，
#   env 没设就落回雷电 → MuMu 上一条 adb 都发不出去（实测
#   `fastshot.state()` → RuntimeError: device 'emulator-5554' not found）。
#   现在统一走 adb_path（env → which → 各模拟器安装位置 → 兜底），与
#   nrt_env / nrt_state / addr_live 同一套解析，避免「对的 adb 连错的设备」。
if HERE not in sys.path:
    sys.path.insert(0, HERE)
try:
    from adb_path import find_adb as _find_adb, find_serial as _find_serial
    ADB, SERIAL = _find_adb(), _find_serial()
except Exception:                      # adb_path 缺失时保持旧行为，绝不静默变成空串
    ADB = os.environ.get("NRT_ADB", "D:/leidian/LDPlayer14/adb.exe")
    SERIAL = os.environ.get("NRT_SERIAL", "emulator-5554")

RAW = "/data/local/tmp/_fs.raw"

W, H = 2560, 1440
ROW_BYTES = W * 4
HDR = 16

# 血条：y=119 是主行，取 110..130 更稳
# ★ 2026-12-15 12:0x 实测：2560x1440 回放 HUD 血条在第 86..103 行（非 119），
#   旧常量导致 fastshot.hp() 在战斗中也恒返回 0.0。
HP_Y0, HP_Y1 = 82, 108
HP_ROW = 94
HP_ROW_IN_BLOCK = HP_ROW - HP_Y0
HP_SELF_X = (238, 686)
HP_OPP_X = (1810, 2264)

# 奥义点橙点：4 个质心，DOT_HALF=10 → 覆盖 1324..1384
ORB_Y0, ORB_Y1 = 1322, 1386
ORB_DOTS = [(1733, 1374), (1761, 1365), (1791, 1352), (1814, 1334)]
ORB_HALF = 10
# 阈值必须 0.15 而不是 0.30：战斗中「受击闪白/暗角」会把 4 颗点同时压到 0.26~0.29，
# 用 0.30 会误判成「全灭」。真正的灭灯是 0.00（实测），留足余量。
ORB_ON = 0.15


def grab_rows(y0, y1):
    """取一段连续行 [y0, y1)，返回 ndarray((y1-y0), W, 4)。一次 adb 往返（~0.25 s）。"""
    n = (y1 - y0) * ROW_BYTES
    s = HDR + y0 * ROW_BYTES + 1
    cmd = "screencap %s; tail -c +%d %s | head -c %d" % (RAW, s, RAW, n)
    buf = _run(cmd)
    if len(buf) < n:
        raise RuntimeError("short read %d/%d" % (len(buf), n))
    return np.frombuffer(buf[:n], dtype=np.uint8).reshape(y1 - y0, W, 4)


def grab_multi(bands, timeout=25):
    """一次 screencap + 多次 tail/head 拼接，单次 adb 往返取多段行。

    bands = [(y0, y1), ...]
    返回 [ndarray((y1-y0), W, 4), ...]
    实测 3 段共 0.26 s（比逐段各跑一次省 2 次往返）。
    """
    parts, total = [], 0
    for (y0, y1) in bands:
        n = (y1 - y0) * ROW_BYTES
        s = HDR + y0 * ROW_BYTES + 1
        parts.append("tail -c +%d %s | head -c %d" % (s, RAW, n))
        total += n
    cmd = "screencap %s; %s" % (RAW, "; ".join(parts))
    buf = _run(cmd, timeout=timeout)
    if len(buf) < total:
        raise RuntimeError("short read %d/%d" % (len(buf), total))
    out, off = [], 0
    for (y0, y1) in bands:
        n = (y1 - y0) * ROW_BYTES
        out.append(np.frombuffer(buf[off:off + n], dtype=np.uint8).reshape(y1 - y0, W, 4))
        off += n
    return out


def _run(cmd, timeout=20):
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out", "sh", "-c", cmd],
                       capture_output=True, timeout=timeout,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError("adb exec-out failed: %s" % r.stderr[-300:])
    return r.stdout


def grab_blocks():
    """一次往返拿回血条带 + 奥义点带。
    返回 (hp_block(21,W,4), orb_block(64,W,4))"""
    n_hp = (HP_Y1 - HP_Y0) * ROW_BYTES
    n_orb = (ORB_Y1 - ORB_Y0) * ROW_BYTES
    s_hp = HDR + HP_Y0 * ROW_BYTES + 1        # tail -c 是 1-based
    s_orb = HDR + ORB_Y0 * ROW_BYTES + 1
    cmd = ("screencap %s; "
           "tail -c +%d %s | head -c %d; "
           "tail -c +%d %s | head -c %d") % (
        RAW, s_hp, RAW, n_hp, s_orb, RAW, n_orb)
    buf = _run(cmd)
    need = n_hp + n_orb
    if len(buf) < need:
        raise RuntimeError("short read %d/%d" % (len(buf), need))
    a = np.frombuffer(buf[:need], dtype=np.uint8)
    hp_b = a[:n_hp].reshape(HP_Y1 - HP_Y0, W, 4)
    orb_b = a[n_hp:].reshape(ORB_Y1 - ORB_Y0, W, 4)
    return hp_b, orb_b


def _ratio(block, row, x0, x1):
    a = block[row, :, :3].astype(np.int16)
    r, g, b = a[:, 0], a[:, 1], a[:, 2]
    red = (r > 150) & ((r - g) > 90) & ((r - b) > 90)
    return float(red[x0:x1].mean())


def hp_from(hp_b):
    return (_ratio(hp_b, HP_ROW_IN_BLOCK, *HP_SELF_X),
            _ratio(hp_b, HP_ROW_IN_BLOCK, *HP_OPP_X))


def orbs_from(orb_b, detail=False):
    vals = []
    for x, y in ORB_DOTS:
        r0 = y - ORB_HALF - ORB_Y0
        r1 = y + ORB_HALF - ORB_Y0
        patch = orb_b[max(0, r0):r1, x - ORB_HALF:x + ORB_HALF, :3].astype(np.int16)
        if patch.size == 0:
            vals.append(0.0)
            continue
        r, g, b = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        on = (r > 200) & (g > 60) & (g < 190) & (b < 90)
        vals.append(float(on.mean()))
    n = int(sum(1 for v in vals if v > ORB_ON))
    return (n, vals) if detail else n


def state():
    t0 = time.time()
    hp_b, orb_b = grab_blocks()
    s, o = hp_from(hp_b)
    n, vals = orbs_from(orb_b, detail=True)
    return {"hp_self": s, "hp_opp": o, "orbs": n,
            "orbs_detail": [round(v, 3) for v in vals],
            "ms": round((time.time() - t0) * 1000, 1)}


def hp():
    hp_b, _ = grab_blocks()
    return hp_from(hp_b)


def orbs(detail=False):
    _, orb_b = grab_blocks()
    return orbs_from(orb_b, detail=detail)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", type=int, default=0)
    ap.add_argument("--loop", type=int, default=0)
    ap.add_argument("--hz", type=float, default=4.0)
    args = ap.parse_args()
    if args.bench:
        ts = []
        for _ in range(args.bench):
            st = state()
            ts.append(st["ms"])
            print(st, flush=True)
        ts.sort()
        print("median %.1f ms  min %.1f  max %.1f" % (ts[len(ts) // 2], ts[0], ts[-1]))
        return
    if args.loop:
        dt = 1.0 / max(0.5, args.hz)
        for i in range(args.loop):
            t0 = time.time()
            print(i, state(), flush=True)
            time.sleep(max(0.0, dt - (time.time() - t0)))
        return
    print(state())


if __name__ == "__main__":
    main()
