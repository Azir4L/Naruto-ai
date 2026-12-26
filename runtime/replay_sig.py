"""在内存里按字节签名定位录像文件本体，再从它附近找解码后的数据结构。

为什么这比"猜数组形状"可靠：
  .pvp 文件下载后必然整块读进内存再解析。文件字节是已知的，签名唯一。
  找到它 = 找到 GameRecord 解析器的输入，从它附近的指针/结构走一步就能
  摸到解析结果（逐帧输入数组、帧数、时间戳数组）。

用法：
  py -u replay_sig.py --file .cap/replays/h1.pvp --sig-len 48
  py -u replay_sig.py --file .cap/replays/h1.pvp --near 0xADDR --span 0x4000
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread as NR                       # noqa: E402
import proto_find as PD                    # noqa: E402
from replay_dec import load_record, walk   # noqa: E402

CHUNK = 256 * 1024


def read_seg(rd, lo, hi):
    buf = bytearray()
    a = lo
    while a < hi:
        n = min(CHUNK, hi - a)
        try:
            buf += rd.block_bin(a, n)
        except Exception:
            break
        a += n
    return bytes(buf)


def pick_signature(b, sig_len=48, n=4):
    """从文件里挑 n 个互不重叠的签名片段（靠近结尾更不容易撞车）。"""
    sigs = []
    for k in range(n):
        # 均匀取样，避开可能的全零区
        off = int(len(b) * (0.15 + 0.2 * k))
        for _ in range(200):
            cand = b[off:off + sig_len]
            if cand.count(0) < sig_len * 0.5 and len(set(cand)) > 12:
                sigs.append((off, cand))
                break
            off += 37
    return sigs


def find_all(rd, sigs, min_mb):
    """全内存找签名，返回 {off: [addr...]}"""
    res = {off: [] for off, _ in sigs}
    segs = [(lo, hi, (hi - lo) / 1048576.0) for lo, hi in PD.segs(min_mb=min_mb)]
    segs.sort(key=lambda x: -x[2])
    total = 0.0
    for lo, hi, mb in segs:
        buf = read_seg(rd, lo, hi)
        if not buf:
            continue
        total += mb
        for off, cand in sigs:
            pos = 0
            while True:
                i = buf.find(cand, pos)
                if i < 0:
                    break
                res[off].append(lo + i)
                pos = i + 1
        # 前几个签名全部命中就提前结束（说明找到了）
        if all(res[o] for o, _ in sigs):
            break
    return res, total


def cmd_sig(a):
    b, _ = load_record(a.file)
    print("[sig] %s  %d B" % (os.path.basename(a.file), len(b)))
    sigs = pick_signature(b, a.sig_len, a.nsig)
    for off, s in sigs:
        print("   签名 @%-7d %s" % (off, s[:16].hex()))

    NR.reset_reader()
    rd = NR.Reader()
    print("[sig] pid=%s 开始扫（min %0.0f MB）" % (rd.pid(), a.min_mb))
    res, total = find_all(rd, sigs, a.min_mb)
    print("[sig] 扫了 %.0f MB" % total)
    for off, cand in sigs:
        addrs = res[off]
        print("   @%-7d 命中 %d 处 %s"
              % (off, len(addrs), " ".join("0x%x" % x for x in addrs[:6])))

    # 若某个签名命中，反推文件起始地址
    base_votes = {}
    for off, cand in sigs:
        for ad in res[off]:
            base = ad - off
            base_votes[base] = base_votes.get(base, 0) + 1
    if base_votes:
        best = sorted(base_votes.items(), key=lambda x: -x[1])[:6]
        print("\n[sig] 反推的文件起始地址（票数）:")
        for base, v in best:
            print("   0x%-14x  %d 票" % (base, v))
        open_addr = best[0][0]
        print("\n[sig] 建议：--near 0x%x" % open_addr)
    else:
        print("\n[sig] 没有命中。文件可能被流式解析后释放（不常驻内存）。")


def cmd_near(a):
    NR.reset_reader()
    rd = NR.Reader()
    addr = int(a.near, 16)
    span = a.span
    lo = addr - (span // 2)
    buf = rd.block_bin(lo, span)
    print("[near] 0x%x .. 0x%x  (%d B)" % (lo, lo + len(buf), len(buf)))
    # 按 16 字节一行打印，标注像指针的 qword
    import struct
    for i in range(0, min(len(buf), a.limit), 16):
        row = buf[i:i + 16]
        qs = struct.unpack("<QQ", row) if len(row) == 16 else ()
        mark = ""
        for q in qs:
            if 0x1000000000 < q < 0x800000000000:
                mark += " [ptr]"
                break
        print("  +%06x  %-47s %s%s"
              % (i, row.hex(" "), "".join(chr(c) if 32 <= c < 127 else "." for c in row), mark))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=".cap/replays/h1.pvp")
    ap.add_argument("--sig-len", type=int, default=48)
    ap.add_argument("--nsig", type=int, default=4)
    ap.add_argument("--min-mb", type=float, default=2.0)
    ap.add_argument("--near", default="")
    ap.add_argument("--span", type=lambda x: int(x, 0), default=0x2000)
    ap.add_argument("--limit", type=int, default=0x800)
    a = ap.parse_args()
    if a.near:
        cmd_near(a)
    else:
        cmd_sig(a)


if __name__ == "__main__":
    main()
