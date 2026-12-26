# -*- coding: utf-8 -*-
"""pagewatch.py —— 用内核 soft-dirty 位找「这一秒被写过」的页。

为什么需要它：
    之前找 state_normalized[1008] 一直靠「按值差分」——两拍快照逐字节比。
    这条路有个致命盲点：**写入相同值 = 看起来没变化**。
    一个每帧重算、但很多维恰好不变的缓冲（掩码、one-hot、常量段），
    差分法会把它当成静态数据丢掉。已证伪的 3078-float 块、-1.7e38 块、
    651-float 块都是这么漏过去的。

    Linux 的 soft-dirty 位（pagemap bit 55）记的是「自上次 clear 之后
    这页有没有被**写**过」，与写入的值是否相同无关。清位后等一段，
    有 bit55 的页就是写过的页 —— 哪怕它一个字节都没变。

    前置：/proc/<pid>/clear_refs 可写（echo 4）、/proc/<pid>/pagemap 可读。
    这台雷电 pid 2187 实测两者都行，root 下不需要额外权限。

用法：
    py pagewatch.py --clear                     # 清掉所有 soft-dirty 位
    py pagewatch.py --pages 0x7c0d099f4a80 4    # 看这几个地址所在的页脏没脏
    py pagewatch.py --scan --min-mb 8 --top 30  # 清位 → 等 --wait 秒 → 找脏页最多的段

注意：
    clear_refs 是**全进程**的，会清掉游戏侧所有页的位，但不影响游戏运行。
    扫描时 pagemap 每页 8 字节，2.3 GB = 590k 页 = 4.7 MB，走 adb 太慢；
    所以 --scan 按段、按块读，并且只把 hit 的页号回传（不传原始 pagemap）。
"""

from __future__ import annotations

import argparse
import time

import relaunch as R

PAGE = 4096
BIT_SOFT_DIRTY = 55
BIT_PRESENT = 63


def _sh(cmd: str) -> str:
    r = R.su(cmd)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


def pid_int() -> int:
    return int(R.pid())


def clear(pid: int | None = None) -> bool:
    """写 4 到 clear_refs：把全部页的 soft-dirty 位清零。"""
    p = pid or pid_int()
    out = _sh("echo 4 > /proc/%d/clear_refs && echo CLR_OK" % p)
    return "CLR_OK" in out


def entries(pid: int, va: int, pages: int) -> list[int]:
    """读 va 起 pages 个页的 pagemap 条目（每项 64 位）。"""
    off = (va // PAGE) * 8
    n = max(1, int(pages))
    # 这台雷电的 dd 是残的（dd: no such tool），只能用 od 的 -j/-N。
    out = _sh("od -An -j %d -N %d -tx8 /proc/%d/pagemap" % (off, n * 8, pid))
    vals = []
    for tok in out.split():
        try:
            vals.append(int(tok, 16))
        except ValueError:
            continue
    return vals


def dirty_pages(pid: int, va: int, pages: int) -> list[int]:
    """返回 dirty 的页号列表（相对 va 的页偏移）。"""
    roll = 0
    if va % PAGE:
        roll = va % PAGE
        va -= roll
        pages += 1
    vals = entries(pid, va, pages)
    return [i for i, v in enumerate(vals) if (v >> BIT_SOFT_DIRTY) & 1]


def report_addrs(addrs: list[int]) -> None:
    """给定若干地址，报告它们各自所在页的 soft-dirty 状态。"""
    pid = pid_int()
    print("[pagewatch] pid=%d" % pid)
    for a in addrs:
        v = entries(pid, a & ~(PAGE - 1), 1)
        if not v:
            print("  0x%x  读不到" % a)
            continue
        e = v[0]
        print("  0x%x  页 0x%x  present=%d soft_dirty=%d"
              % (a, a & ~(PAGE - 1),
                 (e >> BIT_PRESENT) & 1, (e >> BIT_SOFT_DIRTY) & 1))


def segs(min_mb: float = 8.0, max_segs: int = 60) -> list[tuple[int, int]]:
    """匿名可读可写大段。注意 /proc/<pid>/maps 匿名行只有 5 个字段。"""
    pid = pid_int()
    raw = _sh("cat /proc/%d/maps" % pid)
    out = []
    for line in raw.splitlines():
        q = line.split()
        if len(q) != 5:
            continue
        if "rw" not in q[1]:
            continue
        try:
            lo, hi = [int(x, 16) for x in q[0].split("-")]
        except ValueError:
            continue
        if (hi - lo) / 1048576.0 < min_mb:
            continue
        out.append((lo, hi))
    out.sort(key=lambda t: -(t[1] - t[0]))     # 大的在前
    return out[:max_segs]


def scan(min_mb: float, wait: float, top: int, chunk_pages: int) -> None:
    pid = pid_int()
    ss = segs(min_mb)
    print("[pagewatch] pid=%d 段 %d 个" % (pid, len(ss)))
    if not clear(pid):
        print("[pagewatch] clear_refs 写不进去，停")
        return
    print("[pagewatch] 已清位，等 %.1f s 收集写入 …" % wait)
    time.sleep(wait)

    rows = []
    for i, (lo, hi) in enumerate(ss):
        n = (hi - lo) // PAGE
        hit = 0
        first = []
        done = 0
        while done < n:
            k = min(chunk_pages, n - done)
            d = dirty_pages(pid, lo + done * PAGE, k)
            hit += len(d)
            if len(first) < 6:
                first += [lo + (done + j) * PAGE for j in d[:6 - len(first)]]
            done += k
        rows.append((hit, lo, hi, n, first))
        if hit:
            print("  段 0x%x-0x%x  %6.1f MB  %4d/%d 页脏 (%.1f%%)  head=%s"
                  % (lo, hi, (hi - lo) / 1048576.0, hit, n,
                     100.0 * hit / max(1, n), [hex(x) for x in first]))

    rows.sort(key=lambda t: -t[0])
    print("\n[pagewatch] 脏页最多的段：")
    for hit, lo, hi, n, first in rows[:top]:
        print("  %4d/%d (%.1f%%)  0x%x-0x%x  %.1f MB"
              % (hit, n, 100.0 * hit / max(1, n), lo, hi, (hi - lo) / 1048576.0))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clear", action="store_true", help="只清 soft-dirty 位")
    ap.add_argument("--pages", nargs="+", default=None,
                    help="检查这些地址所在页的 soft-dirty 状态（十六进制）")
    ap.add_argument("--scan", action="store_true", help="清位→等→找脏页最多的段")
    ap.add_argument("--min-mb", type=float, default=8.0)
    ap.add_argument("--wait", type=float, default=1.0)
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--chunk-pages", type=int, default=2048)
    a = ap.parse_args()

    if a.clear:
        print("[pagewatch] clear ->", clear())
    if a.pages:
        report_addrs([int(x, 16) for x in a.pages])
    if a.scan:
        scan(a.min_mb, a.wait, a.top, a.chunk_pages)


if __name__ == "__main__":
    main()
