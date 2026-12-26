# -*- coding: utf-8 -*-
"""probe_sd2.py —— 用「我们自己能控制的进程」判定 soft-dirty 到底能不能用。

之前的测试有个说不清的地方：清位后让游戏走一步，坐标值确实变了
（self -7.591 → -3.3841），但那一页的 bit55 仍然是 0。
两种解释：
  A) 内核没编 CONFIG_MEM_SOFT_DIRTY（bit55 永远 0）；
  B) 内核有，但游戏那边写的是这张物理页的**另一个映射**
     （houdini 转译层常见 guest/host 双映射），我们读的 PTE 不是被写的那条。

A/B 用一个我们能完全控制的进程就能分开：起一个 shell 循环自己写自己的内存，
清位 → 写 → 读 pagemap。翻转 = 机制可用；不翻转 = 机制不可用。
"""

import base64
import time

import relaunch as R

T = "/sys/kernel/tracing"


def sh(cmd, timeout=60):
    r = R.sh(cmd, timeout=timeout)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


def su(cmd, timeout=60):
    r = R.su(cmd, timeout=timeout)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


# ---- 1) 起一个 python（设备上有吗？没有就用 sh + dd 写 /dev/zero？）----
print("[sd2] 设备上有 python 吗:", su("which python3 python 2>/dev/null || echo NONE"))

# 用 sh 自己造一个写入者：不断向一个文件 mmap 写？sh 做不到。
# 退而求其次：用 `sleep` 进程 + /proc/sleep/clear_refs，sleep 几乎不写内存，
# 再看「有没有任何页 dirty」—— 如果连 system_server 这种高频写的进程都 0，就是内核不支持。
print("\n[sd2] 找一个高频写的系统进程（system_server）:")
spid = su("pidof system_server || echo NONE")
print("  system_server pid =", spid)
if spid.isdigit():
    p = int(spid)
    su("echo 4 > /proc/%d/clear_refs" % p)
    time.sleep(1.0)
    # 只统计前 4096 页（16 MB），够判断有没有翻转过
    out = su("od -An -j 0 -N 32768 -tx8 /proc/%d/pagemap" % p)
    vals = []
    for tok in out.split():
        try:
            vals.append(int(tok, 16))
        except ValueError:
            pass
    n_sd = sum(1 for v in vals if (v >> 55) & 1)
    n_pres = sum(1 for v in vals if (v >> 63) & 1)
    print("  前 %d 页: present=%d  soft_dirty=%d" % (len(vals), n_pres, n_sd))

# ---- 2) 对游戏进程做同样的统计（不做任何操作，纯 idle）----
gpid = int(R.pid())
su("echo 4 > /proc/%d/clear_refs" % gpid)
time.sleep(1.0)
out = su("od -An -j 0 -N 32768 -tx8 /proc/%d/pagemap" % gpid)
vals = []
for tok in out.split():
    try:
        vals.append(int(tok, 16))
    except ValueError:
        pass
n_sd = sum(1 for v in vals if (v >> 55) & 1)
n_pres = sum(1 for v in vals if (v >> 63) & 1)
print("\n[sd2] 游戏 pid=%d 前 %d 页: present=%d soft_dirty=%d" % (gpid, len(vals), n_pres, n_sd))

# ---- 3) 直接看内核有没有 soft-dirty 的痕迹 ----
print("\n[sd2] /proc/PID/smaps 里 VmFlags 含 sd 的段数（游戏）:")
print("  ", su("grep -c 'VmFlags:.* sd' /proc/%d/smaps" % gpid) or "0")
print("[sd2] 同上（system_server）:")
if spid.isdigit():
    print("  ", su("grep -c 'VmFlags:.* sd' /proc/%d/smaps" % int(spid)) or "0")
