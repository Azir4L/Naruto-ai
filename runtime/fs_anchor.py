"""实战内用「血量表锚点」反推 C++ Fighter 结构体布局。

背景（为什么换这条路）：
  - FighterState protobuf 在实战里**不常驻**（全域 2542MB + 小段 556MB 全扫过，
    解出的 300~400 个对象都是静态副本，hp 因果打不中任何地址）。
  - 但训练场的 `htable` 早就证明游戏里存在一个 C++ fighter 结构体，
    `+0x18 = cur_hp`(int32) / `+0x20 = max_hp`(int32)。
  - 官方 `.rodata` 里的 51 字段 schema（`models/nn/state_schema.json`）给了每个
    字段的**语义**，这正好可以当搜索判据：
        distance_from_left + distance_from_right ≈ 场地宽（15.5）
        distance_from_top  + distance_from_bottom
        hp / mp / skill1_cd(100.0 哨兵) / protection_level ...

流程（三步，每步都能单独跑）：
    --scan            找全进程里 cur==max 的 int32 对（不论具体数值），打一发技能后
                      谁掉血谁是真表 → 落盘 models/nn/fighter_anchor.json
    --near ADDR       在锚点 ±SPAN 内挖字段：float 对求和、100.0 哨兵、小整数枚举
    --layout ADDR     生成偏移→候选语义 的表

用法：
    py fs_anchor.py --scan --act 10 --settle 1.8
    py fs_anchor.py --near 0x7c0c12345018 --span 0x1000
"""
import sys, os, time, argparse, struct, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import nrtread as NR
import relaunch as R
import proto_find as PF
import nrtnet as NN

MAXB = 256 * 1024
SPAN_X = 15.5          # 场地宽（distance_from_left + distance_from_right）
CD_READY = 100.0       # skill CD 就绪哨兵（官方模型里的编码，实测一致）


def anon_rw(rd, min_mb=1.0):
    p = rd.pid()
    t = R.su("cat /proc/%s/maps" % p).stdout
    out = []
    for line in t.splitlines():
        m = __import__("re").match(
            r"([0-9a-f]+)-([0-9a-f]+)\s+(\S+)\s+\S+\s+\S+\s+\S+\s*(.*)", line)
        if not m:
            continue
        a, b, perm, name = (int(m.group(1), 16), int(m.group(2), 16),
                            m.group(3), m.group(4).strip())
        if "w" not in perm or (name and not name.startswith("[anon:")):
            continue
        if name.startswith("[anon:dalvik"):
            continue
        mb = (b - a) / 1048576.0
        if mb < min_mb:
            continue
        out.append((a, b))
    out.sort(key=lambda x: -(x[1] - x[0]))
    return out


def read_seg(rd, a, b):
    parts, cur = [], a
    while cur < b:
        n = min(MAXB, b - cur)
        try:
            parts.append(bytes(rd.block_bin(cur, n)))
        except Exception:
            parts.append(b"\x00" * n)
        cur += n
    return b"".join(parts)


def scan_pairs(segs, rd, lo=200000, hi=6000000, quiet=True):
    """找 i32[i] == i32[i+2] 且值在 [lo,hi] 的位置（cur/max 对，stride 8）。"""
    hits = {}
    t0 = time.time()
    for a, b in segs:
        try:
            buf = read_seg(rd, a, b)
        except Exception:
            continue
        x = np.frombuffer(buf, dtype=np.int32)
        if len(x) < 4:
            continue
        eq = x[:-2] == x[2:]
        rng = (x[:-2] >= lo) & (x[:-2] <= hi)
        idx = np.nonzero(eq & rng)[0]
        for i in idx:
            hits[a + i * 4] = int(x[i])
        if not quiet:
            print("   段 %x %.1fMB 累计 %d / %.1fs"
                  % (a, (b - a) / 1048576.0, len(hits), time.time() - t0), flush=True)
    print("[anchor] 扫描 %d 段 / %.0f MB → cur==max 候选 %d 个 / %.1fs"
          % (len(segs), sum(b - a for a, b in segs) / 1048576.0,
             len(hits), time.time() - t0), flush=True)
    return hits


def reread(rd, addrs):
    """批量读 4 字节（一次 read_i32，走 pos_live 那条快路径）。"""
    if not addrs:
        return {}
    return {a: v for a, v in zip(addrs, rd.read_i32(addrs))}


def cmd_scan(rd, a):
    segs = anon_rw(rd, min_mb=1.0)
    print("[anchor] 匿名可写段 %d 个 / %.0f MB"
          % (len(segs), sum(b - x for x, b in segs) / 1048576.0), flush=True)
    A = scan_pairs(segs, rd)
    if not A:
        print("[anchor] 无候选", flush=True)
        return 1
    # 值分布（真血量表通常是同一个值出现很多次，如 3105960）
    vals = collections.Counter(A.values())
    print("[anchor] 候选值 Top10: %s" % vals.most_common(10), flush=True)

    cli = NN.ActClient()
    print("[anchor] 打 act1 %d ..." % a.act, flush=True)
    cli.send("act1 %d" % a.act)
    time.sleep(a.settle)
    cli.send("act1 8")
    time.sleep(0.15)
    B = reread(rd, list(A.keys()))
    cli.close()

    drop = []
    for addr, v0 in A.items():
        v1 = B.get(addr)
        if isinstance(v1, int) and v1 < v0 - 50:
            drop.append((v0 - v1, addr, v0, v1))
    drop.sort(reverse=True)
    print("[anchor] 打技能后 cur 下降的地址 %d 个" % len(drop), flush=True)
    for d, addr, v0, v1 in drop[:20]:
        print("   %x (base %x)  %d → %d  (−%d)" % (addr, addr - 0x18, v0, v1, d), flush=True)

    out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "..", "models", "nn", "fighter_anchor.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"pid": rd.pid(), "ts": time.time(),
                   "n_cand": len(A),
                   "top_values": dict(vals.most_common(20)),
                   "drop": [{"cur": "0x%x" % a2, "base": "0x%x" % (a2 - 0x18),
                             "v0": v0, "v1": v1, "dd": d} for d, a2, v0, v1 in drop[:40]]},
                  f, ensure_ascii=False, indent=2)
    print("[anchor] 写出 %s" % out, flush=True)
    return 0 if drop else 1


def cmd_near(rd, addr, span):
    """在锚点 ±span 内找符合 schema 语义的字段。"""
    lo = addr - span
    hi = addr + span
    buf = read_seg(rd, lo, hi)
    f = np.frombuffer(buf, dtype=np.float32)
    i32 = np.frombuffer(buf, dtype=np.int32)
    base = addr - 0x18          # 假定 addr 是 cur_hp (+0x18)

    print("[near] 窗口 %x-%x (%d 字节)" % (lo, hi, hi - lo), flush=True)
    print("[near] 假定 base=%x  (cur_hp @ +0x18)" % base, flush=True)

    # 1) float 对求和 ≈ 场地宽 → distance_from_left/right
    pairs = []
    lim = len(f) - 2
    for i in range(lim):
        s = float(f[i]) + float(f[i + 2])
        if abs(s - SPAN_X) < 0.35 and abs(f[i]) < 20 and abs(f[i + 2]) < 20:
            pairs.append((i * 4, float(f[i]), float(f[i + 2]), s))
    print("[near] 满足 L+R≈%.1f 的 float 对 %d 组" % (SPAN_X, len(pairs)), flush=True)
    for off, v0, v1, s in pairs[:12]:
        print("   +0x%-5x  L=%.3f R=%.3f  sum=%.3f" % (off, v0, v1, s), flush=True)

    # 2) 100.0 哨兵（CD 就绪）
    cds = [i * 4 for i in range(len(f)) if abs(float(f[i]) - CD_READY) < 1e-4]
    print("[near] 100.0 哨兵 %d 个: %s"
          % (len(cds), ["+0x%x" % o for o in cds[:12]]), flush=True)

    # 3) int32 小整数（枚举类字段：protection_level / cur_skill / dir / flags）
    small = collections.defaultdict(list)
    for i in range(len(i32)):
        v = int(i32[i])
        if 0 <= v <= 64:
            small[v].append(i * 4)
    print("[near] 小整数 0..64 的偏移（每值最多 6 个）:", flush=True)
    for v in sorted(small):
        print("   %-3d → %s" % (v, ["+0x%x" % o for o in small[v][:6]]), flush=True)

    # 4) hp 附近 ±0x40 的逐字节/逐 int32
    print("[near] cur_hp(+0x18) 邻域 int32:", flush=True)
    for off in range(-0x40, 0x48, 4):
        p = addr + off
        if p < lo or p + 4 > hi:
            continue
        i = (p - lo) // 4
        print("   +0x%-5x  i32=%-12d f32=%s"
              % (off, int(i32[i]), ("%.4f" % float(f[i])) if abs(float(f[i])) < 1e8 else "-"),
              flush=True)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--near", default="")
    ap.add_argument("--span", type=lambda s: int(s, 0), default=0x1000)
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--settle", type=float, default=1.8)
    a = ap.parse_args()
    rd = NR.Reader()
    try:
        if a.scan:
            return cmd_scan(rd, a)
        if a.near:
            return cmd_near(rd, int(a.near, 16), a.span)
    finally:
        rd.close()
    print("nothing to do")
    return 0


if __name__ == "__main__":
    sys.exit(main())
