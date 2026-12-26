#!/usr/bin/env python
"""
nrtquiet.py —— 让本项目的子进程不再弹黑色控制台窗口

为什么需要：
    dashboard.py 被 guardian.py 以 DETACHED_PROCESS 拉起（无控制台）。这种进程
    每次 `subprocess.run([adb.exe ...])`，Windows 都会给 adb.exe 新建一个控制台
    窗口 —— 面板 20 Hz 循环里每秒一次 `adb pidof`，于是一秒闪一个黑框，实测被
    用户直接看到（m23836「为什么反复弹出 adb.exe 的窗口」）。

修法：
    在进程启动最早期 `import nrtquiet` （它会自己 install），之后所有
    subprocess.Popen / subprocess.run 都自动带 CREATE_NO_WINDOW。

注意：
    DETACHED_PROCESS(0x8) 与 CREATE_NO_WINDOW(0x08000000) 语义冲突（后者等价于
    CREATE_NEW_CONSOLE + 隐藏），同时传会让 CreateProcess 失败，所以调用方已经
    指定 creationflags 时不再叠加。
    设 NRT_ALLOW_WINDOWS=1 可关闭本补丁（调试用）。
"""
import os
import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008


def install():
    if os.name != "nt":
        return False
    if os.environ.get("NRT_ALLOW_WINDOWS"):
        return False
    if getattr(subprocess.Popen, "_nrt_quiet", False):
        return True

    orig = subprocess.Popen.__init__

    def _init(self, *a, **kw):
        flags = kw.get("creationflags", 0)
        if not (flags & DETACHED_PROCESS):
            kw["creationflags"] = flags | CREATE_NO_WINDOW
        # 有 console 时会话父进程不传 stdin，某些 adb 调用会挂在读 stdin 上
        if kw.get("stdin") is None and "stdin" not in kw:
            kw["stdin"] = subprocess.DEVNULL
        orig(self, *a, **kw)

    _init._nrt_quiet = True
    subprocess.Popen.__init__ = _init
    return True


INSTALLED = install()


if __name__ == "__main__":
    print("nrtquiet installed=%s  python=%s" % (INSTALLED, sys.version.split()[0]))
