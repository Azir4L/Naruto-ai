"""shot.py —— 全幅快速截图（raw + 一次 exec-out，比 PNG 快 8 倍）

PNG 路线（exec-out screencap -p）实测 4.0~4.4 s，因为设备侧 PNG 编码占大头。
raw 路线（screencap 写设备文件 + adb pull 14 MB）实测 0.7~0.9 s。

用法：
    import shot
    im = shot.full()          # -> np.uint8 (1440, 2560, 3) RGB
    shot.save("name")         # 存 .cap/name.png 与 .cap/name_s.png（1280x720 缩略）
    shot.show("name")         # 存完返回缩略图路径，方便 read_image

坐标约定：全幅逻辑坐标 2560x1440（雷电 ROT_0 纯缩放，input tap 直接吃）。
"""
import os
import subprocess
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", ".cap")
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


RAW = "/data/local/tmp/_shot.raw"
W, H = 2560, 1440
HDR = 16
ROW_BYTES = W * 4


def _run(args, timeout=30):
    return subprocess.run(args, capture_output=True, timeout=timeout)


def full(tries=3):
    """返回整幅 RGB ndarray。失败抛 RuntimeError。"""
    os.makedirs(CAP, exist_ok=True)
    last = ""
    for _ in range(tries):
        r = _run([ADB, "-s", SERIAL, "exec-out", "sh", "-c", "screencap %s" % RAW])
        if r.returncode != 0:
            last = r.stderr.decode("utf-8", "ignore")[:200]
            continue
        lp = os.path.join(CAP, "_shot.raw")
        r = _run([ADB, "-s", SERIAL, "pull", RAW, lp], timeout=60)
        if r.returncode != 0:
            last = r.stderr.decode("utf-8", "ignore")[:200]
            continue
        try:
            d = np.fromfile(lp, dtype=np.uint8)
        except Exception as e:                      # noqa: BLE001
            last = str(e)
            continue
        need = HDR + H * ROW_BYTES
        if d.size < need:
            last = "short read %d < %d" % (d.size, need)
            continue
        body = d[HDR:HDR + H * ROW_BYTES].reshape(H, W, 4)
        return body[:, :, 2::-1].copy()             # BGRA -> RGB
    raise RuntimeError("shot.full failed: %s" % last)


def save(name, im=None, thumb=True):
    """存图，返回 (png 路径, 缩略图路径或 None)。"""
    os.makedirs(CAP, exist_ok=True)
    im = full() if im is None else im
    p = os.path.join(CAP, name + ".png")
    Image.fromarray(im).save(p)
    if not thumb:
        return p, None
    tp = os.path.join(CAP, name + "_s.png")
    Image.fromarray(im).resize((1280, 720), Image.LANCZOS).save(tp)
    return p, tp


def crop(im, x0, y0, x1, y1, scale=1):
    """裁一块并（可选）放大，返回 PIL Image，便于看清小字。"""
    a = Image.fromarray(im[y0:y1, x0:x1])
    if scale != 1:
        a = a.resize((int(a.width * scale), int(a.height * scale)), Image.LANCZOS)
    return a


if __name__ == "__main__":
    import sys
    import time
    if len(sys.argv) > 1 and sys.argv[1] == "--bench":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 5
        ts = []
        for _ in range(n):
            t0 = time.time()
            full()
            ts.append((time.time() - t0) * 1000)
        ts.sort()
        print("n=%d median %.1f ms  min %.1f  max %.1f" %
              (n, ts[len(ts) // 2], ts[0], ts[-1]))
    else:
        name = sys.argv[1] if len(sys.argv) > 1 else "shot"
        p, tp = save(name)
        print(p, tp)
