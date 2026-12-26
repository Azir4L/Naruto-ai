# -*- coding: utf-8 -*-
"""极小窗口版 klass 定位：只在类名字符串地址周围 ±WIN 里找 klass，
避免整段/多段扫描触发腾讯 TP。

背景（实测）：
  * 顺序读一个 384 MB 大段 6×64 MB（6 次打开 /proc/pid/mem）→ 安全。
  * 读 8 个 metadata 段共约 120 MB（约 20 次打开）→ 17 秒后 SIGSEGV（libzyte）。
  * `nrtclass --class` 扫 2 GB 堆 → 立刻 signal 9。
  推断：TP 对「打开 /proc/<pid>/mem 的次数 / 访问的不同段数」敏感。

所以这里把每次运行的打开次数压到 ≤8 次、总量压到 ≤64 MB：
  对每个类名字符串地址，读 [a-WIN, a+WIN)，找 u64 == a 的字，
  klass = hit - 0x10（Il2CppClass: +0x00 image, +0x08 gc_desc, +0x10 name, +0x18 namespaze）。

用法：
    py -u klass_win.py KHTransform
    py -u klass_win.py KHTransform 4194304
"""
import os
import re
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mem_dd as MD

WIN = 2 * 1048576          # 默认 ±2 MB


def str_addrs(pid, name):
    out = MD.sh_text("su -c '/data/local/tmp/nrtclass --pid %d --str %s 2>&1'" % (pid, name), to=120)
    return [int(l.strip(), 16) for l in out.splitlines()
            if re.match(r"^0x[0-9a-f]+$", l.strip())]


def u64_at(pid, a):
    b = MD.read(pid, a, 8)
    if not b or len(b) < 8:
        return None
    return int(np.frombuffer(b[:8], dtype="<u8")[0])


def cstr(pid, a, n=64):
    b = MD.read(pid, a, n)
    if not b:
        return ""
    z = b.find(b"\x00")
    if z >= 0:
        b = b[:z]
    return b.decode("utf-8", "replace")


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "KHTransform"
    win = int(sys.argv[2]) if len(sys.argv) > 2 else WIN
    pid = MD.cur_pid()
    if not pid:
        print("!! 游戏没在跑")
        return 2
    print("[w] pid %d target %s window ±%.1f MB" % (pid, name, win / 1048576.0))

    addrs = sorted(set(str_addrs(pid, name)))
    print("[w] 名字符串地址 %d 个" % len(addrs))
    if not addrs:
        print("!! 类未加载")
        return 3

    opens = 0
    found = []
    for a in addrs[:8]:
        lo = max(0, a - win) & ~7
        b = MD.read(pid, lo, 2 * win)
        opens += 1
        if b is None:
            print("   [w] 读 %#x 失败" % lo)
            break
        n = len(b) // 8
        arr = np.frombuffer(b[:n * 8], dtype="<u8")
        idx = np.nonzero(arr == np.uint64(a))[0]
        for i in idx:
            p = lo + 8 * int(i)
            kl = p - 0x10
            found.append(kl)
        print("   [w] %#x 窗口 %#x-%#x 命中 %d  alive=%s"
              % (a, lo, lo + 2 * win, len(idx), MD.alive(pid)))
        if not MD.alive(pid):
            print("!! 进程已死")
            return 4
        if len(found) >= 12:
            break

    print("[w] klass 候选 %d 个（opens=%d）" % (len(found), opens))
    good = []
    for kl in sorted(set(found)):
        n1 = u64_at(pid, kl + 0x10)
        nm = cstr(pid, n1) if n1 else ""
        if nm == name:
            good.append(kl)
            print("   ✓ klass %#x  name@+0x10 -> '%s'" % (kl, nm))
    if not good:
        print("!! 没确认到 klass")
        return 5
    print("[w] KLASS=%s alive=%s" % (hex(good[0]), MD.alive(pid)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
