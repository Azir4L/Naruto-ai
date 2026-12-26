# -*- coding: utf-8 -*-
"""adb_path.py —— adb 可执行文件的**唯一**解析入口。

════════════════════════════════════════════════════════════════════════
为什么单独抽出来
════════════════════════════════════════════════════════════════════════
历史上有 20+ 个文件各自写死 `D:/leidian/LDPlayer14/adb.exe`。换一台机器
（MuMu / 别的盘符 / 干脆把 platform-tools 加进 PATH）就集体 FileNotFoundError，
而报错发生在最底层 `subprocess.run`，上层只看到「血量读不出来」「面板一片 —」，
根本看不出是 adb 路径问题。实测本轮就是：设备在线、tcp:9703 通、
判定框正常，但血量/奥义全空，根因是 `nrt_state.ADB` 指向不存在的路径。

本模块按下面顺序解析，第一个存在的就用：

    1. 环境变量  NRT_ADB / LD_ADB / ADB
    2. PATH 里的 adb（shutil.which）
    3. 常见安装位置（雷电 / MuMu / 官方 platform-tools / 各盘符）

解析结果**进程内缓存**（`_CACHE`），每进程只探测一次。
"""
import os
import shutil

_CACHE = {"adb": None, "serials": None}

# MuMu Player 12 默认 host_port（lead 实测本机为 16416）；找不到 adb 设备名时用它兜底
_MUMU_SERIAL = "127.0.0.1:16416"

_CANDIDATES = (
    # ★★ 2026-12-11 修（这台机器的真主线是雷电，不是 MuMu）。
    #   实测：MuMu 的 adb 与雷电的 adb 跑 `adb devices` 都报 emulator-5554
    #   （同名不同机，serial 无法区分）；但只有雷电那台能看到
    #   com.tencent.KiHan（pid 2110），MuMu 那台只有它自己的
    #   com.android.launcher3。旧版把 MuMu 排第一，于是 pos_mem.ADB /
    #   addr_live.ADB 全部指向 MuMu，上层看到的是「Transform 扫不到、
    #   血量读不出、坐标恒 0」，被误判成「本版本内存布局变了」。
    #   → 顺序改成雷电优先，并且 find_adb() 会先按「谁看得见游戏进程」实测挑选。
    r"D:/leidian/LDPlayer14/adb.exe",
    r"C:/leidian/LDPlayer14/adb.exe",
    r"D:/MuMu Player 12/nx_main/adb.exe",
    r"C:/leidian/LDPlayer14/adb.exe",
    r"D:/leidian/LDPlayer9/adb.exe",
    r"D:/MuMuPlayer/nx_main/adb.exe",
    r"C:/Program Files/Netease/MuMuPlayer-12.0/shell/adb.exe",
    r"D:/Android/platform-tools/adb.exe",
    r"D:/platform-tools/adb.exe",
    r"C:/Android/platform-tools/adb.exe",
    r"C:/platform-tools/adb.exe",
    r"D:/MuMuPlayer/shell/adb.exe",
)


def find_adb():
    """返回可用的 adb 路径；实在找不到返回 "adb"（交给 PATH 兜底）。"""
    if _CACHE["adb"]:
        return _CACHE["adb"]
    for env in ("NRT_ADB", "LD_ADB", "ADB"):
        v = os.environ.get(env)
        if v and os.path.isfile(v):
            _CACHE["adb"] = v
            return v
    # ★ 2026-11-17：_CANDIDATES 必须排在 shutil.which 之前（PATH 里的 adb 不可控）。
    # ★★ 2026-12-11：候选之间不再「谁排第一用谁」，而是**先按「谁看得见游戏进程」实测挑选**。
    #   本机两个模拟器的 adb 都报 emulator-5554，serial 完全无法区分；
    #   唯一可靠判据是 `adb shell pidof com.tencent.KiHan` 有没有输出。
    found = [c for c in _CANDIDATES if os.path.isfile(c)]
    if found:
        if len(found) > 1:
            for c in found:
                if _sees_game(c):
                    _CACHE["adb"] = c
                    return c
        _CACHE["adb"] = found[0]
        return found[0]
    w = shutil.which("adb")
    if w:
        _CACHE["adb"] = w
        return w
    _CACHE["adb"] = "adb"
    return "adb"


def _sees_game(exe, pkg="com.tencent.KiHan", timeout=8):
    """这个 adb 后面那台设备上有没有在跑 pkg。用来在多模拟器共存时挑对 adb。"""
    try:
        import subprocess
        p = subprocess.run([exe, "shell", "pidof " + pkg], capture_output=True,
                           text=True, timeout=timeout)
        return bool((p.stdout or "").strip())
    except Exception:
        return False


def find_serial():
    """设备序列号。环境变量优先，其次 MuMu 的 TCP 序列号，最后雷电的 emulator-5554。

    ★ 2026-11-17 迁移：MuMu Player 12 的 adb 走 TCP，序列号是 127.0.0.1:<host_port>
      （本机实测 16416）。旧版无条件兜底 "emulator-5554" —— 在 MuMu 上那是
      **不存在的设备**，adb 会报 "device 'emulator-5554' not found"，而错误发生在
      subprocess 层，上层只看到「血量读不出来」。所以兜底顺序改成先 TCP 再 emulator。
    """
    env = os.environ.get("NRT_SERIAL") or os.environ.get("LD_SERIAL")
    if env:
        return env
    port = os.environ.get("NRT_ADB_PORT") or os.environ.get("MUMU_ADB_PORT")
    if port:
        return "127.0.0.1:%s" % port

    # ★★ 2026-12-08 修（本轮真 bug）：原来用「adb 路径里是否含 mumu」猜设备名 ——
    #   本机 `D:/MuMu Player 12/nx_main/adb.exe` 确实存在，于是被猜成
    #   127.0.0.1:16416；但那台 MuMu 的 adb 客户端连的是**已经在跑的雷电 adb
    #   server（5037）**，`adb devices` 实际只列出 emulator-5554。
    #   结果 hb_live / addr_live 全部报 `device '127.0.0.1:16416' not found`，
    #   上层只看到「读不到对方」「血量 0」。
    #   现在改成**问设备**：真跑一次 `adb devices`，谁在线用谁。
    #   env 显式给了就不问（保留人工覆盖能力）。
    live = _probe_serials()
    if live:
        for want in ("emulator-5554", _MUMU_SERIAL):
            if want in live:
                return want
        return live[0]
    # 全都没在线（模拟器没开）：退回旧猜法，让错误信息停在「设备不在」这层。
    if "mumu" in find_adb().lower():
        return _MUMU_SERIAL
    return "emulator-5554"


def _probe_serials():
    """跑一次 `adb devices`，返回 state=device 的序列号列表（可能为空）。"""
    if _CACHE["serials"] is not None:
        return _CACHE["serials"]
    out = []
    try:
        import subprocess
        p = subprocess.run([find_adb(), "devices"], capture_output=True,
                           text=True, timeout=12)
        for line in (p.stdout or "").splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                out.append(parts[0])
    except Exception:
        out = []
    _CACHE["serials"] = out
    return out


ADB = find_adb()
SERIAL = find_serial()
