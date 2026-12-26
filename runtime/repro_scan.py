#!/usr/bin/env python
"""repro_scan.py —— 复现「扫内存把游戏搞崩」，量化安全预算。

已知现象（/data/tombstones 里 15 条游戏崩溃，两种栈）：
  ① libhoudini.so 三帧      fault addr 0x4000206a5b80（在 <anonymous:40006014b000> 附近）
  ② je_large_dalloc → je_free → libtcb.so   fault addr 0x0（空指针）
两者都在 ARM→x86 转译层 / 腾讯保护组件里，且都出现在大范围 process_vm_readv 之后。

本脚本按 pos_v5 的真实负载（4 MB 一块、6 ms 限速、连续扫 ~1 GB）持续跑，
每 20 秒报一次「读了几个 GB / pid 有没有变 / 崩溃数有没有涨」，
用来确认「读内存 → 崩」的因果关系，并找出不崩的读取速率上限。

用法：
    py repro_scan.py --secs 180                # 复现
    py repro_scan.py --secs 120 --chunk 1024   # 更温和（1 MB 块）
    py repro_scan.py --secs 120 --no-throttle  # 完全不限速（最凶）
"""
import os
import sys
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=int, default=180)
    ap.add_argument("--chunk", type=int, default=4096, help="每次读多少 KB")
    ap.add_argument("--throttle", type=int, default=6, help="每块之后睡多少 ms")
    ap.add_argument("--no-throttle", action="store_true")
    ap.add_argument("--max-mb", type=int, default=1200, help="只扫前多少 MB 的匿名段")
    a = ap.parse_args()

    import crash_probe as C
    import nrt_state as S
    import relaunch as R

    def alive_pid():
        p = S._pid_int()
        return p if C.pid() == p and p else 0

    pid = alive_pid()
    if not pid:
        print("!! 游戏不在前台，先 py arena.py 就位")
        return
    n0 = C.crash_count()
    rd = S.reader()
    if not rd:
        print("!! nrtread 不可用")
        return
    rd.set_pid(pid)

    maps = (R.su("cat /proc/%d/maps" % pid).stdout or "")
    segs, total = [], 0
    for line in maps.splitlines():
        parts = line.split()
        if len(parts) < 2 or "rw" not in parts[1][:2]:
            continue
        lo, hi = [int(x, 16) for x in parts[0].split("-")]
        name = parts[-1] if len(parts) >= 6 else ""
        if any(k in name for k in ("/dev/", "dalvik", "gralloc", "EGL", "jit",
                                   "media", "vdso", "vvar", "ashmem", "memfd",
                                   "houdini", ".so", ".oat", ".vdex", ".art")):
            continue
        if hi - lo < 1024 * 1024:
            continue
        segs.append((lo, hi))
        total += hi - lo
    print("[repro] pid=%d 匿名 rw %d 段 / %.0f MB  块=%dKB 限速=%s"
          % (pid, len(segs), total / 1048576.0, a.chunk,
             "off" if a.no_throttle else "%dms" % a.throttle))

    chunk = a.chunk * 1024
    t0 = time.time()
    loaded = 0
    last_report = t0
    n_read = 0
    while time.time() - t0 < a.secs:
        for lo, hi in segs:
            if loaded >= a.max_mb * 1024 * 1024:
                break
            a0 = lo
            while a0 < hi:
                n = min(chunk, hi - a0)
                try:
                    rd.read_block(a0, n)
                    n_read += 1
                    loaded += n
                except Exception as e:
                    print("[repro] 读失败 %s" % str(e)[:70])
                a0 += n
                if not a.no_throttle and a.throttle:
                    time.sleep(a.throttle / 1000.0)
            if time.time() - t0 > a.secs:
                break
        # 一轮扫完从头再来
        now = time.time()
        if now - last_report >= 20:
            last_report = now
            p = alive_pid()
            nc = C.crash_count()
            print("[repro] t=%3.0fs 读 %.0f MB / %d 次  崩溃 +%d  pid=%s"
                  % (now - t0, loaded / 1048576.0, n_read, nc - n0, p or "**掉了**"))
            if nc > n0:
                print("[repro] ★ 复现成功：读内存期间游戏崩了")
                break
            if not p:
                print("[repro] ★ pid 掉了（游戏可能已崩或被杀）")
                break
            loaded = 0

    nc = C.crash_count()
    print("[repro] 结束：读了 %.0f MB 共 %d 次，新增游戏崩溃 %d"
          % (loaded / 1048576.0, n_read, nc - n0))
    if nc > n0:
        print("[repro] 最后一条：")
        print(C.last_game_crash()[:900])


if __name__ == "__main__":
    main()
