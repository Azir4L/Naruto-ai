"""奥义点字段的重定位签名（v30）

背景
  orb_seq_all2.py 跑完 7 点完整链后，全 2.3 GB 匿名段只剩一个地址：
      0x7da6b4664ca8   值 = orbs + 5
  orb_field_verify.py 活体验证 11/11 全对、16/16 逐拍同步。

问题
  绝对地址会随进程重启变化，必须能重新定位。

已知结构（dump 出来看过的）
      +0   v      = orbs + 5
      +4   .. +20  全 0（5 个 int32）
      +24  ptr_lo
      +28  0x7DA7（32167，即 ptr_hi）

但「值 == orbs+5」在这段 44 MB 里就有 1174 个槽，光靠值不行。
本脚本统计整块签名在全内存里的命中数，确认它足够独特。
"""
import sys
import time

import numpy as np

import nrt_state as S
import orb_world2 as W

CHUNK_MB = 24
A = 0x7da6b4664ca8
ORBS = 5          # 当前 orbs=0 时值应为 5；用 9 时 orbs=4
VAL = 9


def scan(rd, segs, val):
    """统计满足签名 [val][0×5][ptr_lo][0x7DA7] 的地址。"""
    hits = []
    for lo, ln in segs:
        off = 0
        while off < ln:
            n = min(CHUNK_MB * 1048576, ln - off)
            n4 = (n // 4) * 4
            if n4 >= 4:
                d, bad = rd.read_block(lo + off, n4)
                m = (len(d) // 4) * 4
                if m >= 4:
                    a = np.frombuffer(d[:m], np.int32)
                    if len(a) > 8:
                        c0 = a[:-8] == val
                        zeros = np.ones(len(c0), bool)
                        for k in range(1, 6):
                            zeros &= (a[k:k + len(c0)] == 0)
                        hi = a[7:7 + len(c0)] == 32167
                        idx = np.where(c0 & zeros & hi)[0]
                        if len(idx):
                            hits.append((lo + off) + idx.astype(np.uint64) * 4)
            off += n
    return np.concatenate(hits) if hits else np.zeros(0, np.uint64)


def scan_loose(rd, segs, val):
    """只要求值 == val，用于看基线噪声。"""
    hits = []
    for lo, ln in segs:
        off = 0
        while off < ln:
            n = min(CHUNK_MB * 1048576, ln - off)
            n4 = (n // 4) * 4
            if n4 >= 4:
                d, bad = rd.read_block(lo + off, n4)
                m = (len(d) // 4) * 4
                if m >= 4:
                    a = np.frombuffer(d[:m], np.int32)
                    idx = np.where(a == val)[0]
                    if len(idx):
                        hits.append((lo + off) + idx.astype(np.uint64) * 4)
            off += n
    return np.concatenate(hits) if hits else np.zeros(0, np.uint64)


def main():
    rd = W.setup()
    pid = S._pid_int()
    segs = [(lo, ln) for lo, ln in W.anon_segs(pid, max_mb=400) if ln >= 0.2 * 1048576]
    print("[sig] %d 段 / %.1f MB" % (len(segs), sum(n for _, n in segs) / 1048576.0))

    import fastshot as F
    orbs = F.state()["orbs"]
    val = orbs + 5
    print("   当前 orbs=%d -> 期望值 %d" % (orbs, val))

    t0 = time.time()
    loose = scan_loose(rd, segs, val)
    print("   [宽松] 值==%d 的槽 %d 个  %.1fs" % (val, len(loose), time.time() - t0))

    t0 = time.time()
    strict = scan(rd, segs, val)
    print("   [签名] %d 个  %.1fs" % (len(strict), time.time() - t0))
    print("   目标 0x%x 在签名集合里：%s" % (A, bool((strict == A).any())))
    for x in strict[:30]:
        mark = "  <<< 目标" if int(x) == A else ""
        print("     0x%x%s" % (int(x), mark))

    # 存下来
    np.save("../models/orb_sig.npy", strict)
    print("   -> models/orb_sig.npy")


if __name__ == "__main__":
    main()
