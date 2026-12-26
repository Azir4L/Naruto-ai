# -*- coding: utf-8 -*-
"""panel_boot.py —— 「对手CD面板.cmd」的实际执行体。

## 为什么要有这一层
cmd 里判断「采集器是否在跑」原本想用 wmic，但本机（2026-12-13 实测）
**没有 wmic**（where.exe wmic → INFO: Could not find files），
tasklist 又只给映像名、不给命令行，分不出 py -u runtime\live_collect.py。
所以改由 Python 用 Get-CimInstance 自查，cmd 只负责双击入口。

用法（cmd 会调）:  py -u runtime\panel_boot.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)


def say(msg):
    print(msg)
    sys.stdout.flush()


def find_collector():
    """返回正在跑的 live_collect 进程 pid 列表（不依赖 wmic）。"""
    ps = ("(Get-CimInstance Win32_Process -Filter \"name='python.exe' or name='py.exe'\" |"
          " Where-Object { $_.CommandLine -like '*live_collect*' } |"
          " ForEach-Object { $_.ProcessId }) -join ','")
    try:
        out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps],
                                      stderr=subprocess.DEVNULL, timeout=25)
        txt = out.decode("utf-8", "ignore").strip()
        return [int(x) for x in txt.split(",") if x.strip().isdigit()]
    except Exception:
        return []


def find_emulator():
    """雷电主进程在不在。"""
    try:
        out = subprocess.check_output(["tasklist", "/fi", "imagename eq dnplayer.exe"],
                                      stderr=subprocess.DEVNULL, timeout=15)
        return b"dnplayer.exe" in out
    except Exception:
        return False


def start_collector():
    live = os.path.join(ROOT, ".cap", "live")
    os.makedirs(live, exist_ok=True)
    try:
        os.remove(os.path.join(live, "STOP"))
    except OSError:
        pass
    subprocess.Popen(["py", "-u", "runtime\\live_collect.py", "--hz", "10"],
                     cwd=ROOT, creationflags=0x00000008)   # DETACHED_PROCESS
    return True


def main():
    say("=" * 40)
    say("   火影  对手CD  悬浮面板")
    say("=" * 40)
    say("")

    if not find_emulator():
        say("[!] 雷电模拟器没开。先打开雷电、进游戏，再双击本文件。")
        say("")
        os.system("pause")
        return 1
    say("[1/3] 模拟器在。")

    pids = find_collector()
    if pids:
        say("[2/3] 采集器已在跑 (pid %s)。" % ",".join(str(p) for p in pids))
    else:
        say("[2/3] 采集器没在跑，顺手起一个 (--hz 10)。")
        start_collector()
        time.sleep(2.5)
        p2 = find_collector()
        if p2:
            say("      起好了 (pid %s)。" % ",".join(str(p) for p in p2))
        else:
            say("      [!] 没起来。面板仍可用，但只能显示旧数据（会变灰）。")

    say("[3/3] 启动面板……")
    say("")
    say("  面板贴在模拟器画面右侧（不压技能轮盘、不压血条）。")
    say("    F8   编辑模式：鼠标直接拖动移动、拖右下角小方块改大小、滚轮调字号，")
    say("         方向键微调位置；再按 F8 退出即保存（位置和大小下次自动沿用）。")
    say("    F9   显示 / 隐藏")
    say("    F10  换预设停靠点（右中 → 右上 → 左上 → 左中 → 右下）")
    say("    想恢复默认位置：双击同目录下的「对手CD面板-重置位置.cmd」")
    say("")
    say("  关掉这个黑窗口 = 停止面板（采集器不受影响，继续攒数据）。")
    say("")
    sys.stdout.flush()

    try:
        rc = subprocess.call([sys.executable, "-u", os.path.join(HERE, "cd_hud.py")], cwd=ROOT)
        sys.stdout.flush()
    except KeyboardInterrupt:
        rc = 0
    say("")
    say("[!] 面板已退出 (code=%s)。" % rc)
    os.system("pause")
    return rc


if __name__ == "__main__":
    sys.exit(main() or 0)
