#!/usr/bin/env python
"""act_guard.py —— 注入通道自检与自愈。

为什么需要这个
--------------
坐标定位失败过很多轮，表面原因各不相同，但查下来反复出现同一条：
**`nrtact` 的 uinput 注入会静默失效**（`move 2` 帧差从 36 掉到 0.9，也就是
画面根本没动），而定位脚本仍然按「我走了」去比较前后快照 → 得出「没有候选」，
把「注入坏了」误判成「坐标不在这些段里」。

这个模块把「注入是否真的生效」变成一次显式测量，坏了就重启守护进程再测，
最多重试 N 次；全部失败才抛异常。

用法
----
    import act_guard
    act = act_guard.ensure()          # 返回一个已确认可用的 ActClient
    act_guard.verify(act)             # 只测一次，返回 True/False
"""
import os
import sys
import time
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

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

ACT_PORT = 9701
MIN_DIFF = 8.0          # 正常 move 帧差 20~40；<8 视为注入失效


def _adb(*args, timeout=25):
    try:
        return subprocess.run([ADB, "-s", SERIAL] + list(args),
                              capture_output=True, text=True, timeout=timeout)
    except Exception:
        return None


def _frame(scale=1):
    """取一帧灰度小图，用于算帧差。

    `adboost exec-out screencap -p` 返回的是二进制 PNG，用 text=True 解码会
    直接抛 UnicodeDecodeError（0x89 'PNG' 魔数）。所以这里不碰 adb 的文本模式，
    直接复用 shot.py 的 RAW 路径（0.7~0.9 s，比 PNG 快 8 倍）。
    """
    try:
        import shot
        import numpy as np
        im = shot.full(tries=2)
        g = (im[:, :, 0].astype(np.int16) + im[:, :, 1] + im[:, :, 2]) // 3
        return g[::4, ::4]
    except Exception:
        return None


def frame_diff(move_idx=2, secs=0.9):
    """走一步，量前后帧差。返回 float（越大表示真的动了）。"""
    import numpy as np
    from nrtnet import ActClient
    try:
        act = ActClient(port=ACT_PORT)
    except Exception:
        return -1.0
    a = _frame()
    if a is None:
        return -1.0
    try:
        act.send("move %d" % move_idx)
        time.sleep(secs)
        act.send("release")
        time.sleep(0.55)
    except Exception:
        return -1.0
    b = _frame()
    if b is None or a.shape != b.shape:
        return -1.0
    return float(np.abs(a - b).mean())


def restart():
    """重启 nrtact 并重建 forward。"""
    import relaunch as R
    R.su('pkill -x nrtact; sleep 0.8; '
         'setsid /data/local/tmp/nrtact --tcp %d </dev/null '
         '>/data/local/tmp/act.log 2>&1 &' % ACT_PORT)
    subprocess.run([ADB, "forward", "tcp:%d" % ACT_PORT, "tcp:%d" % ACT_PORT],
                   capture_output=True)
    time.sleep(2.0)


DIRS = (6, 0, 4, 2)      # W N S E —— 先测不贴墙的方向
DIR_NAME = {6: "W", 0: "N", 4: "S", 2: "E"}


def best_diff(verbose=False):
    """四个方向都测一遍取最大帧差。

    为什么不能只测一个方向：复位只重置敌人、**不重置我方**（用户 m21162），
    所以我方经常停在 +x 板边，朝 E 走根本不动 —— 实测帧差 E=2.29 / W=36.81 /
    N=28.29 / S=8.98。以前固定用 E 测，把「撞墙」误判成「注入失效」，
    反复误报重启了十几次。
    """
    best, best_dir = -1.0, None
    for i in DIRS:
        d = frame_diff(move_idx=i)
        if verbose:
            print("[act_guard]   %s 方向帧差=%.2f" % (DIR_NAME[i], d))
        if d > best:
            best, best_dir = d, i
        if d >= MIN_DIFF * 3:        # 已经很明确了，不用再测别的方向
            break
    if verbose and best_dir is not None:
        print("[act_guard]   最大帧差 %.2f（%s 方向）" % (best, DIR_NAME[best_dir]))
    return best


def verify(tries=2, verbose=True):
    """测注入是否生效；不生效就在内部重启一次再测。返回 (ok, diff)。"""
    d = -1.0
    for k in range(tries):
        d = best_diff(verbose=verbose)
        if verbose:
            print("[act_guard] 第 %d 次自检 最大帧差=%.2f" % (k + 1, d))
        if d >= MIN_DIFF:
            return True, d
        if k + 1 < tries:
            if verbose:
                print("[act_guard] 四向最大帧差都不足，重启 nrtact")
            restart()
    return False, d


def ensure(tries=3, verbose=True):
    """返回一个确认可用的 ActClient；注入救不回来就抛 RuntimeError。"""
    from nrtnet import ActClient
    ok, d = verify(tries=tries, verbose=verbose)
    if not ok:
        raise RuntimeError("注入通道不可用（帧差 %.2f < %.1f），游戏可能已崩"
                           % (d, MIN_DIFF))
    return ActClient(port=ACT_PORT)


def game_alive(verbose=False):
    """游戏进程 + 前台是否都在。返回 pid 或 0。"""
    r = _adb("shell", "pidof com.tencent.KiHan")
    pid = 0
    if r and r.stdout.strip():
        try:
            pid = int(r.stdout.split()[0])
        except Exception:
            pid = 0
    r2 = _adb("shell", "dumpsys window | grep mCurrentFocus")
    foc = (r2.stdout or "").strip() if r2 else ""
    if verbose:
        print("[act_guard] pid=%s focus=%s" % (pid, foc[:90]))
    return pid if pid and "KiHan" in foc else 0


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--restart", action="store_true")
    ap.add_argument("--diff", action="store_true")
    a = ap.parse_args()
    if a.restart:
        restart()
        print("[act_guard] nrtact 已重启")
    if a.check:
        pid = game_alive(verbose=True)
        if not pid:
            print("[act_guard] 游戏没在前台/没在跑")
            return
    if a.diff or a.check:
        print("[act_guard] 帧差 = %.2f（阈值 %.1f）" % (frame_diff(), MIN_DIFF))
    if a.check:
        ok, d = verify()
        print("[act_guard] 可用" if ok else "[act_guard] 不可用")


if __name__ == "__main__":
    main()
