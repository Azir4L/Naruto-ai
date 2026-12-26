# -*- coding: utf-8 -*-
r"""在游戏进程的内存里找「解密后的 il2cpp metadata」。

背景：
  - 磁盘上的 global-metadata.dat 是加密的（首 4 字节 0x12724394，不是标准魔数
    0xFAB11BAF），所以 Il2CppDumper 直接跑会报错。
  - 但 il2cpp_init 在运行时会把 metadata **解密后放在内存里**，那份的头一定
    以 0xFAB11BAF 开头。
  - 历史上 nrtmeta（设备侧 C 工具）就是因为 TLS 段对齐 8 < 64 跑不起来而从未
    成功执行过。现在改成用 nrtread 的 B 命令从 Python 端扫，绕开这个阻塞。

判据（严格，避免把随机数据当成 metadata）：
  +0  u32 == 0xFAB11BAF
  +4  u32 version 16..40
  +8  u32 stringLiteralOffset >= 0x100
  +12 u32 stringLiteralSize   > 0 且 < 512 MB
  +16 u32 stringOffset > 0
  +20 u32 stringSize  > 0

用法：
  py -u _meta_hunt.py            # 扫全部可读段（含 r--/rw-）
  py -u _meta_hunt.py --rw       # 只扫 rw
  py -u _meta_hunt.py --limit 512
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrtread as NR          # noqa: E402
import relaunch as R          # noqa: E402

MAGIC = struct.pack("<I", 0xFAB11BAF)
CHUNK = 224 * 1024          # nrtread 的 B 命令单次上限 256 KB，留出 overlap 余量
OVERLAP = 0x200


def maps(pid):
    out = R.su("cat /proc/%d/maps" % pid, timeout=120)
    txt = (out.stdout or "") if out is not None else ""
    segs = []
    for line in txt.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        rng, perm = parts[0], parts[1]
        if not perm.startswith("r"):
            continue
        try:
            lo_s, hi_s = rng.split("-")
            lo, hi = int(lo_s, 16), int(hi_s, 16)
        except ValueError:
            continue
        name = parts[5] if len(parts) >= 6 else "[anon]"
        segs.append((lo, hi, perm, name))
    return segs


def header_ok(buf, i):
    if i + 32 > len(buf):
        return None
    ver = struct.unpack_from("<I", buf, i + 4)[0]
    if not (16 <= ver <= 40):
        return None
    sl_off, sl_sz = struct.unpack_from("<2I", buf, i + 8)
    st_off, st_sz = struct.unpack_from("<2I", buf, i + 16)
    if sl_off < 0x100 or sl_sz == 0 or sl_sz > (512 << 20):
        return None
    if st_off == 0 or st_sz == 0 or st_sz > (512 << 20):
        return None
    return dict(ver=ver, sl_off=sl_off, sl_sz=sl_sz, st_off=st_off, st_sz=st_sz)


def main():
    rw_only = "--rw" in sys.argv
    limit_mb = None
    if "--limit" in sys.argv:
        limit_mb = int(sys.argv[sys.argv.index("--limit") + 1])

    pid = int(R.pid())
    print("pid %d" % pid)
    segs = maps(pid)
    todo = [s for s in segs if (s[2].startswith("rw") if rw_only else True)]
    total = sum(hi - lo for lo, hi, _, _ in todo)
    print("可读段 %d 个（其中待扫 %d），共 %.1f MB" % (len(segs), len(todo),
                                                    total / 1048576.0))
    if limit_mb:
        print("限制 %d MB" % limit_mb)

    rd = NR.open_reader()
    print("reader pid=%s" % rd.pid())
    if int(rd.pid()) != pid:
        rd.set_pid(pid)
        print("set_pid -> %s" % rd.pid())

    t0 = time.time()
    done = 0
    hits = []
    try:
        for si, (lo, hi, perm, name) in enumerate(todo):
            size = hi - lo
            if size <= 0 or size > (4 << 30):
                continue
            print("\n[%d/%d] %012x-%012x %s %7.1f MB %s" %
                  (si + 1, len(todo), lo, hi, perm, size / 1048576.0, name))
            off = 0
            while off < size:
                n = min(CHUNK, size - off)
                want = min(n + OVERLAP, size - off)
                try:
                    buf = rd.block_bin(lo + off, want)
                except Exception as e:
                    print("   skip @%012x %s" % (lo + off, type(e).__name__))
                    off += n
                    continue
                if not buf:
                    off += n
                    continue
                st = 0
                while True:
                    j = buf.find(MAGIC, st)
                    if j < 0:
                        break
                    info = header_ok(buf, j)
                    if info:
                        addr = lo + off + j
                        print("   ★ HIT %012x %s" % (addr, info))
                        hits.append((addr, info, name))
                    st = j + 4
                used = min(n, len(buf))
                off += used
                done += used
                if limit_mb and done > (limit_mb << 20):
                    print("   (达到 %d MB 预算，停)" % limit_mb)
                    off = size
                    break
            if limit_mb and done > (limit_mb << 20):
                break
                el = time.time() - t0
                if el > 5 and int(el) % 30 == 0:
                    pass
    finally:
        try:
            rd.close()
        except Exception:
            pass

    el = time.time() - t0
    print("\n=== 扫完 %.1f s，读了 %.1f MB (%.1f MB/s) ===" %
          (el, done / 1048576.0, done / 1048576.0 / max(el, 0.01)))
    print("命中 %d 处" % len(hits))
    for a, i, n in hits:
        print("   %012x  %s  [%s]" % (a, i, n))


if __name__ == "__main__":
    main()
