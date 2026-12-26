# -*- coding: utf-8 -*-
"""probe_softdirty.py —— 判定这台内核到底支不支持 soft-dirty / 我们能不能用。

pagewatch.py 跑出来「清位后 1 秒脏页 0 / 98304」，三次都 0，两种可能：
  A) 内核没编 CONFIG_MEM_SOFT_DIRTY，bit55 永远是 0；
  B) 内核有，但 clear_refs 写不进去（Android 的 procfs 会拦），
     于是所有位一直保持「之前被清过」的状态。
必须先把这两者分开，否则会在一个永远返回 0 的工具上浪费一天。
"""

import time

import relaunch as R

PID = int(R.pid())


def sh(cmd):
    r = R.su(cmd)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


def one(tag, cmd):
    out = sh(cmd)
    print("%-28s %s" % (tag, out.replace("\n", " | ")[:200]))


print("[probe] pid =", PID)

# 1) clear_refs 到底能不能写（拿真实退出码，不用 python 的 repr）
one("clear_refs 权限", "stat -c '%%A %%U %%G' /proc/%d/clear_refs" % PID)
one("写 4 的退出码", "echo 4 > /proc/%d/clear_refs 2>/dev/null; echo RC=$?" % PID)
one("写 5 的退出码", "echo 5 > /proc/%d/clear_refs 2>/dev/null; echo RC=$?" % PID)
one("写 9(非法) 的退出码", "echo 9 > /proc/%d/clear_refs 2>/dev/null; echo RC=$?" % PID)

# 2) 已知会被写的页：连续读它自己的 pagemap 前后状态
VA = 0x7C0D099F4A80
PAGE = 0x7C0D099F4000
off = (PAGE // 4096) * 8
one("清位前 entry", "od -An -j %d -N 8 -tx8 /proc/%d/pagemap" % (off, PID))
sh("echo 4 > /proc/%d/clear_refs 2>/dev/null" % PID)
one("清位后 entry", "od -An -j %d -N 8 -tx8 /proc/%d/pagemap" % (off, PID))

# 3) 让它自己写一页（读 /proc/self/stat 会更新 atime 但不会 dirty；
#    改为让 shell 侧写 —— 这里只能用游戏进程自己的页，所以改用坐标页：
#    走一步会写它，但需要注入，交给调用方）
print("[probe] 现在可以走一步，然后重跑 pagewatch.py --pages 看 bit55 是否翻 1")

# 4) 内核侧证据：softdirty 是否被编进去
one("kernel version", "cat /proc/version | cut -c1-60")
one("/proc/config.gz", "ls -l /proc/config.gz 2>/dev/null || echo none")
one("vm.softdirty 相关", "ls /proc/sys/vm/ | tr '\\n' ' '")
one("Smaps 是否含 SoftDirty", "grep -c SoftDirty /proc/%d/smaps 2>/dev/null || echo 0" % PID)
one("/proc/PID/status VmFlags 段", "grep -m1 VmFlags /proc/%d/smaps 2>/dev/null | cut -c1-80" % PID)
