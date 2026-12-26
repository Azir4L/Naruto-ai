"""mem_hp2.py —— 双段扫描定位血量：用「满血常数 3105960」当锚点。

核心洞察
--------
血量对象在内存里通常成对出现：
    struct { int32 max_hp; int32 cur_hp; ... }   // 或者顺序反过来
满血常数 3105960 是**不变的常量**，比「当前血量」好找得多 ——
它只会在整场战斗里出现固定几次，而且不随时间变化。

所以先定位所有 == 3105960 的地址（几百个），再在**它们附近 ±64 字节**里
找一个小一点的 int32（0 < v < 3105960 且随时间下降）——那就是当前血量。

这比在 500 万个候选里做时序分析快两个数量级。

用法：
  py mem_hp2.py --pid 2151 --near          # 扫满血常数，打印附近窗口
  py mem_hp2.py --pid 2151 --track SECS    # 采样这些窗口，找下降的那个
"""
import argparse
import json
import os
import re
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ADB = os.environ.get("NRT_ADB", "D:/MuMu Player 12/shell/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "127.0.0.1:16416")
HP_FULL = 3105960
BIN = "/data/local/tmp/hpx.bin"
CACHE = os.path.join(HERE, "..", "models", "mem_hp.json")


def adb(*args, timeout=240):
    cmd = [ADB, "-s", SERIAL] + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       errors="replace")
    return p.returncode, p.stdout, p.stderr


def su(cmd, timeout=360):
    esc = cmd.replace("'", "'\"'\"'")
    return adb("shell", "su -c '%s'" % esc, timeout=timeout)


def pid_of():
    rc, out, _ = su("pidof com.tencent.KiHan")
    m = re.search(r"\d+", out or "")
    return int(m.group(0)) if m else None


def nrtctl(msg):
    return su('/data/local/tmp/nrtctl "%s"' % msg)


def blocks(text):
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def scan_full(pid, value=HP_FULL):
    """跑 --exact 采样，把地址表拉回来。返回地址列表。"""
    rc, out, err = su("/data/local/tmp/nrthunt --pid %d --exact %d "
                      "--sample 1 --hz 4 --out %s" % (pid, value, BIN))
    text = (out or "") + (err or "")
    n = None
    for b in blocks(text):
        if "candidates" in b:
            n = b["candidates"]
    local = os.path.abspath(os.path.join(HERE, "..", ".cap", "hpx.bin"))
    adb("pull", BIN, local, timeout=120)
    addrs = []
    if os.path.exists(local):
        with open(local, "rb") as f:
            raw = f.read(16)
            if len(raw) == 16:
                magic, count, rounds, hz = struct.unpack("<IIII", raw)
                if magic == 0x4E525448:
                    buf = f.read(8 * count)
                    if len(buf) == 8 * count:
                        addrs = list(struct.unpack("<%dQ" % count, buf))
    return n, addrs


def read_int32(pid, addrs):
    """用 --watch 批量读（i32 模式由 --exact 设置的 g_i32 保证）。"""
    if not addrs:
        return []
    vals = []
    for i in range(0, len(addrs), 60):
        chunk = addrs[i:i + 60]
        args = ",".join("0x%x" % a for a in chunk)
        rc, out, err = su("/data/local/tmp/nrthunt --pid %d --i32 --watch %s "
                          "--rounds 1 --interval 100" % (pid, args))
        for b in blocks(out):
            if "v" in b:
                vals.extend(b["v"])
                break
    return vals


def build_neighbors(addrs, span=64, step=4):
    """以每个满血常量为锚点，展开成 ±span 内所有 4 字节对齐地址。"""
    out = set()
    for a in addrs:
        base = a & ~0x3
        for d in range(-span, span + 1, step):
            v = base + d
            if v > 0:
                out.add(v)
    return sorted(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--near", action="store_true")
    ap.add_argument("--track", type=float, default=0.0, help="采样秒数")
    ap.add_argument("--hz", type=float, default=6.0)
    args = ap.parse_args()

    pid = args.pid or pid_of()
    if not pid:
        print("找不到游戏进程")
        return 1

    if args.near:
        n, addrs = scan_full(pid)
        print("满血常数 %d 命中 %s 个" % (HP_FULL, n if n is not None else len(addrs)))
        if not addrs:
            return 0
        print("前 8 个:", ["0x%x" % a for a in addrs[:8]])
        print("地址跨度: 0x%x .. 0x%x" % (min(addrs), max(addrs)))
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "hp_full": HP_FULL,
                       "anchors": ["0x%x" % a for a in addrs]}, f, indent=2)
        print("已写 %s" % CACHE)
        return 0

    if args.track:
        with open(CACHE, encoding="utf-8") as f:
            meta = json.load(f)
        anchors = [int(a, 16) for a in meta["anchors"]]
        near = build_neighbors(anchors)
        print("锚点 %d → 邻域 %d 个地址，采样 %.1fs @ %.0fHz"
              % (len(anchors), len(near), args.track, args.hz))
        rounds = max(4, int(args.track * args.hz))
        series = {}
        for r in range(rounds):
            vals = read_int32(pid, near)
            for i, v in enumerate(vals):
                if i >= len(near):
                    break
                series.setdefault(near[i], []).append(v)
            time.sleep(1.0 / args.hz)
        # 找「单调下降且在合法区间内」的
        best = []
        for a, vs in series.items():
            if len(vs) < 5:
                continue
            if any(v < 0 or v > HP_FULL + 1000 for v in vs):
                continue
            rises = sum(1 for i in range(1, len(vs)) if vs[i] > vs[i - 1] + 200)
            drops = sum(1 for i in range(1, len(vs)) if vs[i] < vs[i - 1] - 200)
            span = max(vs) - min(vs)
            if drops >= 1 and rises == 0 and span > 500:
                best.append((span, drops, a, vs[0], vs[-1]))
        best.sort(reverse=True)
        print("下降候选 %d 个" % len(best))
        for span, drops, a, v0, v1 in best[:10]:
            print("  0x%x  %d → %d  (跌 %d, 跨度 %d)" % (a, v0, v1, drops, span))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
