# -*- coding: utf-8 -*-
"""对一组候选地址做「走位前后 watch」，只读 12 字节，不触发 TP。
用法: py -u watch_move.py <pid> <uni.json> [--y0 -3.05] [--y1 -2.35] [--dir e]
输出：每个地址的位移量，按大小排序。
"""
import sys, os, json, subprocess, time

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
STICK = (460, 1055)
DIRS = {"e": (900, 1055), "w": (20, 1055), "n": (460, 615), "s": (460, 1495)}


def sh(cmd, t=60):
    p = subprocess.run([ADB, "-s", S, "shell", cmd], capture_output=True, text=True, timeout=t)
    return (p.stdout or "") + (p.stderr or "")


def su(cmd, t=60):
    return sh("su -c '%s'" % cmd.replace("'", "'\\''"), t)


def argf(name, d):
    if name in sys.argv:
        i = sys.argv.index(name)
        return float(sys.argv[i + 1])
    return d


def main():
    pid = int(sys.argv[1])
    uni = sys.argv[2]
    y0 = argf("--y0", -3.05)
    y1 = argf("--y1", -2.35)
    d = "e"
    if "--dir" in sys.argv:
        d = sys.argv[sys.argv.index("--dir") + 1]

    data = json.load(open(uni, encoding="utf-8"))
    band = [e for e in data["transforms"] if y0 < e["pos"][1] < y1]
    addrs = [int(e["addr"], 16) + 0x10 for e in band]
    print("[cand] %d 个 y∈(%.2f,%.2f)" % (len(addrs), y0, y1))
    if not addrs:
        return
    # 分块，每块 ≤ 96 个（nrtunity 上限）
    lists = [addrs[i:i + 96] for i in range(0, len(addrs), 96)]
    for li, chunk in enumerate(lists):
        arg = ",".join(hex(a) for a in chunk)
        su("/data/local/tmp/nrtunity --pid %d --watch %s > /data/local/tmp/w%d.json 2>&1" % (pid, arg, li), 90)
        raw = su("cat /data/local/tmp/w%d.json" % li, 30)
        try:
            j = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
        except Exception as ex:
            print("[bad] chunk %d: %s ; head=%r" % (li, ex, raw[:200]))
            continue
        rows = j["watch"]
        first, last = rows[0]["v"], rows[-1]["v"]
        out = []
        for k, a in enumerate(chunk):
            if first[k] is None or last[k] is None:
                continue
            dx = last[k][0] - first[k][0]
            dz = last[k][2] - first[k][2]
            dd = (dx * dx + dz * dz) ** 0.5
            out.append((dd, a, first[k], last[k]))
        out.sort(reverse=True)
        print("[chunk %d] %d 地址, 24 帧" % (li, len(chunk)))
        for dd, a, f, l in out[:10]:
            print("  0x%x  dxz=%.4f  a=[%.3f,%.3f,%.3f] b=[%.3f,%.3f,%.3f]" % (a, dd, f[0], f[1], f[2], l[0], l[1], l[2]))


if __name__ == "__main__":
    main()
