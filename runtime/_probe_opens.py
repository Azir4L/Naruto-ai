# -*- coding: utf-8 -*-
"""搞清楚「读内存」到底哪一步会触发 TP 杀进程 —— 判据实验。

已知（2026-11-11 实测）：
  * dd 顺序读 0x12c00000 的 384 MB（6 次 open，每次 64 MB）→ 全程存活
  * dd 分散读 8 个 metadata 段共 ~120 MB（约 20 次 open）→ 17 s 后被杀
  * process_vm_readv（nrtread / nrtclass --class）→ 立刻被杀

两个变量还没分开：**open 次数** 与 **区域分散度/总量**。
本脚本用三个对照实验把它们分开（每个实验后都报 alive）：

  A) 同一段 0x12c00000 上做 40 次 open × 1 MB（40 次 open / 40 MB）
  B) 同一段 0x12c00000 上做 2 次 open × 8 MB（2 次 open / 16 MB）
  C) 6 个不同大段各 1 次 open × 8 MB（6 次 open / 48 MB）

用法：py -u _probe_opens.py [A|B|C|all]
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mem_dd as MD

BIG = 0x12C00000


def segs(pid, want=6, skip_first=0):
    import re
    import subprocess
    p = subprocess.run([MD.ADB, "shell", "cat /proc/%d/maps" % pid],
                       capture_output=True, timeout=90)
    txt = (p.stdout or b"").decode("utf-8", "replace")
    rows = []
    for ln in txt.splitlines():
        m = re.match(r"([0-9a-f]+)-([0-9a-f]+)\s+(\S{4})\s+\S+\s+\S+\s+\S+\s*(.*)$",
                     ln.strip())
        if not m:
            continue
        lo, hi = int(m.group(1), 16), int(m.group(2), 16)
        if "w" not in m.group(3) or m.group(4).strip().startswith("["):
            continue
        rows.append((lo, hi))
    rows.sort(key=lambda r: -(r[1] - r[0]))
    return rows[skip_first:skip_first + want]


def main():
    mode = (sys.argv[1] if len(sys.argv) > 1 else "all").upper()
    pid = MD.cur_pid()
    if not pid:
        print("!! 游戏没在跑")
        return 2
    print("[env] pid=%d" % pid)

    if mode in ("A", "ALL"):
        print("\n--- A: 同一段 %#x 上 40 次 open × 1 MB" % BIG)
        t0 = time.time()
        for i in range(40):
            b = MD.read(pid, BIG + i * 1048576, 1048576, gap=0.02)
            if b is None:
                print("  open#%d 读失败" % i)
            if i % 10 == 9:
                print("  open#%d alive=%s (%.1fs)"
                      % (i + 1, MD.alive(pid), time.time() - t0))
                if not MD.alive(pid):
                    print("[A] 死亡 → open 次数是触发条件")
                    return 0
        time.sleep(20)
        print("[A] 20s 后 alive=%s（存活 → 单纯多次 open 不致命）" % MD.alive(pid))

    if mode in ("B", "ALL"):
        print("\n--- B: 同一段 %#x 上 2 次 open × 8 MB" % BIG)
        for i in range(2):
            MD.read(pid, BIG + i * 8388608, 8388608, gap=0.05)
        time.sleep(20)
        print("[B] alive=%s" % MD.alive(pid))

    if mode in ("C", "ALL"):
        print("\n--- C: 6 个不同大段各 1 次 open × 8 MB")
        ss = segs(pid, 6, skip_first=1)
        for lo, hi in ss:
            print("  读 %#x-%#x (%.1f MB)" % (lo, hi, (hi - lo) / 1048576.0))
            MD.read(pid, lo, min(8388608, hi - lo), gap=0.05)
        time.sleep(20)
        print("[C] alive=%s（死亡 → 区域分散是触发条件）" % MD.alive(pid))

    print("\n[final] alive=%s pid=%s" % (MD.alive(pid), MD.cur_pid()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
