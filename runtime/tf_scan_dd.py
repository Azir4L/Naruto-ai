# -*- coding: utf-8 -*-
"""用 dd（安全通道）扫 rw 段找 klass 指针 —— 替代会触发 TP 的 nrtclass --class。

判据链（全部有历史实测支撑）：
  * dd 顺序读单段 384 MB 安全；同段 40 次 open × 1 MB 安全；
    6 个不同段各 1 次 open × 8 MB 安全。
  * 分散读 8 个 metadata 段 ~120 MB（20 次 open）会杀进程 → 所以这里
    **限 open 次数**（默认 70）与**限总量**（默认 640 MB）。

用法：
  py -u tf_scan_dd.py                # 用 models/klass_rebased.json 的 KHTransform
  py -u tf_scan_dd.py --max-mb 400 --max-open 40
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mem_dd as MD

MODELS = os.path.join(HERE, "..", "models")
Q = 4294967296.0


def anon_rw(pid):
    import re
    txt = MD.sh_text_su("cat /proc/%d/maps" % pid, to=90)   # 2026-12-08: 无 root 走 su
    rows = []
    for ln in txt.splitlines():
        m = re.match(r"([0-9a-f]+)-([0-9a-f]+)\s+(\S{4})\s+\S+\s+\S+\s+\S+\s*(.*)$",
                     ln.strip())
        if not m:
            continue
        lo, hi = int(m.group(1), 16), int(m.group(2), 16)
        perm, nm = m.group(3), m.group(4).strip()
        if "w" not in perm:
            continue
        if nm.startswith("["):
            continue
        sz = hi - lo
        if sz <= 0 or sz > (2 << 30):
            continue
        rows.append((lo, hi, sz))
    return rows


def q32(b, off):
    v = int.from_bytes(b[off:off + 8], "little", signed=True)
    return v / Q


def tri(buf, base, off):
    """读 (x,0,z)：三组 16 字节槽。返回 (x,y,z) 或 None。"""
    if off + 48 > len(buf):
        return None
    vals = []
    for k in range(3):
        o = off + k * 16
        v = int.from_bytes(buf[o:o + 8], "little", signed=True)
        f = int.from_bytes(buf[o + 8:o + 16], "little", signed=False)
        if f != 1:
            return None
        x = v / Q
        if abs(x) > 40.0:
            return None
        vals.append(x)
    return tuple(vals)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-mb", type=float, default=640.0)
    ap.add_argument("--max-open", type=int, default=70)
    ap.add_argument("--chunk-mb", type=float, default=8.0)
    a = ap.parse_args()

    pid = MD.cur_pid()
    if not pid:
        print("!! 游戏没在跑")
        return 2
    with open(os.path.join(MODELS, "klass_rebased.json"), "r", encoding="utf-8") as f:
        d = json.load(f)
    if int(d.get("pid") or 0) != pid:
        print("!! klass_rebased.json 的 pid=%s 与当前 pid=%d 不符，先跑 klass_rebase.py"
              % (d.get("pid"), pid))
        return 2
    kl = int(d["klass"]["KHTransform"], 16)
    print("[scan] pid=%d klass=%#x alive=%s" % (pid, kl, MD.alive(pid)))

    rows = anon_rw(pid)
    print("[scan] 匿名 rw 段 %d 个 / %.1f MB"
          % (len(rows), sum(r[2] for r in rows) / 1048576.0))

    chunk = int(a.chunk_mb * 1048576)
    cap = int(a.max_mb * 1048576)
    t0 = time.time()
    total = 0
    opens = 0
    hits = []
    # ★ 顺序读比「按大小降序」更容易命中活体：实测按大小降序扫 70 次 open /
    #   445 MB 只 1 个命中且坐标非法（2026-11-11）。活体 KHTransform 常落在
    #   段表中间位置的小段里，所以这里从低地址往高地址顺序扫。
    for lo, hi, sz in rows:
        if total >= cap or opens >= a.max_open:
            break
        if sz < 65536:
            continue
        # 大段只读头部一块，小段整段读
        want = min(chunk, sz, cap - total)
        if want < 65536:
            continue
        b = MD.read(pid, lo, want, gap=0.04)
        opens += 1
        if not b:
            continue
        total += len(b)
        step = 8
        n = (len(b) // step) * step
        for off in range(0, n, step):
            if b[off:off + 8] == kl.to_bytes(8, "little"):
                inst = lo + off
                p = tri(b, lo, off + 0x80)
                if p is None:
                    p = tri(b, lo, off + 0x50)
                hits.append((inst, p))
        if opens % 10 == 0:
            al = MD.alive(pid)
            print("  open#%d %.0f MB hits=%d alive=%s (%.1fs)"
                  % (opens, total / 1048576.0, len(hits), al, time.time() - t0))
            if not al:
                print("[scan] !! 进程死亡，停止")
                return 3
    al = MD.alive(pid)
    print("[scan] 结束 opens=%d %.1f MB hits=%d alive=%s (%.1fs)"
          % (opens, total / 1048576.0, len(hits), al, time.time() - t0))
    good = [(i, p) for i, p in hits if p and abs(p[0]) > 0.05]
    print("[scan] 带合法坐标的命中 %d 个" % len(good))
    for i, p in good[:40]:
        print("   %#014x  (%.3f, %.3f, %.3f)" % (i, p[0], p[1], p[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
