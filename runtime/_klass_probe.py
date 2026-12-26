# -*- coding: utf-8 -*-
"""不调用 nrtclass --class 的安全 klass / 活体 Transform 定位。

为什么需要它：`nrtclass --class` 会扫 2GB 堆逐字比较 klass，被腾讯 TP
（libzyte/libtcb）判定为扫描工具并主动 kill 进程（实测 signal 9，多次）。
`--probe` / `--str` 只碰小范围，安全。

流程（全程只用安全的 `--str` + 我们自己限量的段读）：
  1. `nrtclass --str KHTransform` 拿到类名字符串地址（安全，1 s）。
  2. 读 maps，只取「< 2MB 的匿名 rw 段」（实测活体 KHTransform 常落在这种小段里，
     而 nrtclass 的 is_heap_seg 会漏掉它们），合并成块，总量约 400 MB。
  3. 第一遍：在这些字节里找 u64 == 任一类名字符串地址 → 候选 klass，
     再用 cstr(klass+0x10) 核对是否等于类名。
  4. 第二遍（复用同一份 buffer）：找 u64 == klass → 候选对象地址；
     读 +0x80 的 Q32.32 三元组做为坐标。
  5. 打印候选，供人工/标定使用。
"""
import os
import re
import struct
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
PKG = "com.tencent.KiHan"
Q = 4294967296.0
TF_POS = 0x80


def sh(c, to=120):
    r = subprocess.run([ADB, "shell", c], capture_output=True, timeout=to)
    return (r.stdout or b"").decode("utf-8", "replace")


def cur_pid():
    s = sh("pidof " + PKG).strip()
    return int(s.split()[0]) if s else None


def ensure_reader(pid):
    """确保 nrtread 服务绑定到 pid，返回 reader。"""
    import nrtread as NR
    txt = sh("ps -A -o PID,ARGS 2>/dev/null | grep nrtread | grep -v grep")
    ok = ("--pid %d" % pid) in txt
    if not ok:
        sh("su -c 'pkill -f nrtread'")
        time.sleep(0.6)
        sh("su -c 'nohup /data/local/tmp/nrtread --tcp 9703 --pid %d "
           ">/data/local/tmp/read.log 2>&1 &'" % pid)
        time.sleep(1.6)
        sh("forward tcp:9703 tcp:9703")
    rd = NR.open_reader()
    rd.set_pid(pid)
    return rd


def rw_small_segs(pid, max_kb=2048, gap_mb=2.0):
    txt = sh("cat /proc/%d/maps" % pid, to=90)
    segs = []
    for ln in txt.splitlines():
        f = ln.split()
        if len(f) < 6:
            continue
        perm = f[1]
        if "w" not in perm or not perm.startswith("rw"):
            continue
        if f[5].startswith("["):
            continue
        try:
            lo, hi = [int(x, 16) for x in f[0].split("-")]
        except Exception:
            continue
        if (hi - lo) > max_kb * 1024:
            continue
        segs.append((lo, hi))
    segs.sort()
    gap = int(gap_mb * 1048576)
    out = []
    for lo, hi in segs:
        if out and lo - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return [(a, b) for a, b in out]


def str_addrs(pid, name):
    out = sh("su -c '/data/local/tmp/nrtclass --pid %d --str %s 2>&1'" % (pid, name), to=120)
    addrs = []
    for ln in out.splitlines():
        ln = ln.strip()
        if re.match(r"^0x[0-9a-f]+$", ln):
            addrs.append(int(ln, 16))
    return addrs


def grab(rd, blocks, verbose=True):
    bufs = []
    t0 = time.time()
    tot = 0
    for lo, hi in blocks:
        ln = (hi - lo) & ~7
        if ln <= 0:
            continue
        try:
            b, bad = rd.read_block(lo, ln)
        except Exception as e:
            if verbose:
                print("   [grab] ERR %#x %s" % (lo, e))
            continue
        if not b:
            continue
        bufs.append((lo, ln, b))
        tot += len(b)
    if verbose:
        print("[g] %d blocks / %.1f MB / %.1f s" % (len(bufs), tot / 1048576.0, time.time() - t0))
    return bufs


def cstr(rd, a, n=48):
    try:
        b, _ = rd.read_block(a, n)
    except Exception:
        return ""
    if not b:
        return ""
    z = b.find(b"\x00")
    if z >= 0:
        b = b[:z]
    return b.decode("utf-8", "replace")


def pos_of(rd, t):
    try:
        b, _ = rd.read_block(t + TF_POS, 48)
    except Exception:
        return None
    if not b or len(b) < 48:
        return None
    v = [struct.unpack_from("<q", b, 16 * k)[0] / Q for k in range(3)]
    if any(abs(x) > 40.0 for x in v):
        return None
    return tuple(round(x, 4) for x in v)


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "KHTransform"
    pid = cur_pid()
    if not pid:
        print("!! 游戏没在跑")
        return 2
    print("[k] pid %d  target %s" % (pid, name))
    rd = ensure_reader(pid)
    print("[k] reader ok pid=%s" % rd.pid())

    sa = str_addrs(pid, name)
    print("[k] 类名字符串地址 %d 个: %s" % (len(sa), [hex(x) for x in sa][:8]))
    if not sa:
        print("!! 拿不到类名字符串地址")
        return 3

    blocks = rw_small_segs(pid)
    tot = sum(h - l for l, h in blocks) / 1048576.0
    print("[k] 小 rw 段 %d 块 / %.1f MB" % (len(blocks), tot))
    bufs = grab(rd, blocks)
    if not bufs:
        print("!! 没读到数据")
        return 4

    # ---- 第一遍：找 klass（u64 == 类名字符串地址）----
    S = np.array(sorted(set(sa)), dtype=np.uint64)
    kl_cands = []
    for lo, ln, b in bufs:
        n = min(ln // 8, len(b) // 8)
        a = np.frombuffer(b, dtype="<u8", count=n)
        for s in S:
            idx = np.nonzero(a == s)[0]
            for i in idx:
                kl_cands.append(lo + 8 * int(i))
    print("[k] 名字指针命中 %d 个" % len(kl_cands))
    # klass 结构里 name 在 +0x10；所以真实 klass = hit - 0x10
    kl = None
    for h in kl_cands[:400]:
        for back in (0x10, 0x0, 0x18):
            cand = h - back
            nm = cstr(rd, h)
            if nm == name:
                kl = cand
                break
        if kl:
            break
    print("[k] klass = %s" % (hex(kl) if kl else None))
    if not kl:
        return 5

    # ---- 第二遍：找对象（u64 == klass）----
    KL = np.uint64(kl)
    objs = []
    for lo, ln, b in bufs:
        n = min(ln // 8, len(b) // 8)
        a = np.frombuffer(b, dtype="<u8", count=n)
        for i in np.nonzero(a == KL)[0]:
            objs.append(lo + 8 * int(i))
    objs = sorted(set(objs))
    print("[k] 对象候选 %d 个" % len(objs))
    good = []
    for t in objs:
        p = pos_of(rd, t)
        if p:
            good.append((t, p))
    print("[k] 有坐标的对象 %d 个：" % len(good))
    for t, p in good[:40]:
        print("   0x%-14x %s" % (t, p))
    return 0


if __name__ == "__main__":
    sys.exit(main())
