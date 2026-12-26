# -*- coding: utf-8 -*-
"""安全版 klass + 活体 Transform 定位（全程 dd 读内存，不碰 nrtclass --class）。

流程：
  1. `nrtclass --str <类名>` 拿类名字符串地址（安全，只扫字符串区）。
  2. 从 maps 里找「包含这些字符串地址的段」，确定类名所在的 metadata 段。
  3. il2cpp 的 Il2CppClass 里 name 在 +0x10。所以在 metadata 段附近找
     u64 == 字符串地址 且 cstr(hit) == 类名 → klass = hit - 0x10。
     （用 dd 读，段通常只有几 MB）
  4. 用 klass 在「小 rw 段」里找对象（u64 == klass），读 +0x80 的 Q32.32 坐标。

用法：
    py -u klass_safe.py KHTransform
    py -u klass_safe.py KHPlayerActor
"""
import os
import re
import struct
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mem_dd as MD

Q = 4294967296.0
TF_POS = 0x80


def parse_maps(pid):
    txt = MD.sh_text_su("cat /proc/%d/maps" % pid, to=90)   # 2026-12-08: 无 root 走 su
    out = []
    for ln in txt.splitlines():
        m = re.match(r"^([0-9a-f]+)-([0-9a-f]+)\s+(\S+)\s+\S+\s+\S+\s+\S+\s*(.*)$", ln)
        if not m:
            continue
        out.append((int(m.group(1), 16), int(m.group(2), 16),
                    m.group(3), m.group(4).strip()))
    return out


def seg_of(segs, a):
    for lo, hi, perm, nm in segs:
        if lo <= a < hi:
            return (lo, hi, perm, nm)
    return None


def str_addrs(pid, name):
    out = MD.sh_text("su -c '/data/local/tmp/nrtclass --pid %d --str %s 2>&1'" % (pid, name), to=120)
    return [int(l.strip(), 16) for l in out.splitlines()
            if re.match(r"^0x[0-9a-f]+$", l.strip())]


def small_rw_blocks(segs, max_kb=4096, gap_mb=2.0):
    keep = []
    for lo, hi, perm, nm in segs:
        if not perm.startswith("rw") or "w" not in perm:
            continue
        if nm.startswith("["):
            continue
        if (hi - lo) > max_kb * 1024:
            continue
        keep.append((lo, hi))
    keep.sort()
    gap = int(gap_mb * 1048576)
    out = []
    for lo, hi in keep:
        if out and lo - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return [(a, b) for a, b in out]


def find_klass(pid, segs, name, addrs):
    """在类名字符串所在段里找 klass（Il2CppClass.name 在 +0x10）。"""
    cands = []
    for a in addrs:
        s = seg_of(segs, a)
        if not s:
            continue
        lo, hi, perm, nm = s
        size = hi - lo
        if size > 64 * 1048576:      # 太大的段跳过（会触发 TP）
            print("   [find] %#x 段 %d MB 太大，跳过" % (a, size // 1048576))
            continue
        b = MD.read(pid, lo, size)
        if b is None:
            print("   [find] 读 %#x 失败" % lo)
            continue
        n = len(b) // 8
        arr = np.frombuffer(b[:n * 8], dtype="<u8")
        idx = np.nonzero(arr == np.uint64(a))[0]
        print("   [find] 段 %#x-%#x(%s) 里 name 指针命中 %d" % (lo, hi, perm, len(idx)))
        for i in idx:
            h = lo + 8 * int(i)
            for back in (0x10, 0x0, 0x18, 0x20):
                cands.append(h - back)
    return sorted(set(cands))


def cstr(pid, a, n=64):
    b = MD.read(pid, a, n)
    if not b:
        return ""
    z = b.find(b"\x00")
    if z >= 0:
        b = b[:z]
    return b.decode("utf-8", "replace")


def pos_of(pid, t):
    b = MD.read(pid, t + TF_POS, 48)
    if not b or len(b) < 48:
        return None
    v = [struct.unpack_from("<q", b, 16 * k)[0] / Q for k in range(3)]
    if any(abs(x) > 40.0 for x in v):
        return None
    return tuple(round(x, 4) for x in v)


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "KHTransform"
    pid = MD.cur_pid()
    if not pid:
        print("!! 游戏没在跑")
        return 2
    print("[k] pid %d target %s" % (pid, name))
    segs = parse_maps(pid)
    print("[k] segments %d" % len(segs))

    addrs = str_addrs(pid, name)
    print("[k] 名字符串地址 %d 个" % len(addrs))
    if not addrs:
        print("!! 类还没加载（游戏在主菜单/着色器预热中）")
        return 3

    kl_cands = find_klass(pid, segs, name, addrs)
    print("[k] klass 候选 %d 个" % len(kl_cands))
    kl = None
    for c in kl_cands[:200]:
        nm = cstr(pid, c + 0x10)
        if nm == name:
            kl = c
            print("[k] ✓ klass = %#x (name='%s')" % (c, nm))
            break
    if not kl:
        for c in kl_cands[:200]:
            nm = cstr(pid, c)
            if nm == name:
                kl = c
                print("[k] ✓ klass = %#x (name at +0)" % c)
                break
    if not kl:
        print("!! 没找到 klass")
        return 4

    blocks = small_rw_blocks(segs)
    tot = sum(h - l for l, h in blocks) / 1048576.0
    print("[k] 小 rw 段 %d 块 / %.1f MB" % (len(blocks), tot))
    bufs = MD.read_blocks(pid, blocks, gap=0.04, cap_mb=400.0)
    if not bufs:
        print("!! 没读到")
        return 5

    KL = np.uint64(kl)
    objs = []
    for lo, b in bufs:
        n = len(b) // 8
        arr = np.frombuffer(b[:n * 8], dtype="<u8")
        for i in np.nonzero(arr == KL)[0]:
            objs.append(lo + 8 * int(i))
    objs = sorted(set(objs))
    print("[k] 对象候选 %d 个" % len(objs))

    good = []
    for t in objs[:600]:
        p = pos_of(pid, t)
        if p:
            good.append((t, p))
    print("[k] 有坐标的对象 %d 个" % len(good))
    for t, p in good[:40]:
        print("   %#-14x %s" % (t, p))
    print("[k] alive =", MD.alive(pid))
    return 0


if __name__ == "__main__":
    sys.exit(main())
