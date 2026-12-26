# -*- coding: utf-8 -*-
"""边移动边 watch：只读 12 字节，安全可重复。
流程：后台起 `nrtunity --watch A,B,C > file`，0.8s 后 swipe 拖摇杆，等 watch 结束，解析结果。

用法:
  py -u watch_tcp.py <pid> --addrs <hex,hex,...> [--dir e] [--pause 0.8]
  py -u watch_tcp.py <pid> --uni <uni.json> [--y0 ..] [--y1 ..] [--dir e]
"""
import sys, os, json, subprocess, time

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
STICK = (460, 1055)
DIRS = {"e": (900, 1055), "w": (20, 1055), "n": (460, 615), "s": (460, 1495)}


def adb(args, t=90):
    p = subprocess.run([ADB, "-s", S] + args, capture_output=True, text=True, timeout=t)
    return (p.stdout or "") + (p.stderr or "")


def su(cmd, t=90):
    return adb(["shell", "su -c \"%s\"" % cmd], t)


def arg(name, d):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return d


def main():
    pid = int(sys.argv[1])
    addrs = []
    if "--addrs" in sys.argv:
        addrs = [int(x, 16) for x in arg("--addrs", "").split(",") if x.strip()]
    else:
        uni = arg("--uni", "")
        y0 = float(arg("--y0", -3.05))
        y1 = float(arg("--y1", -2.35))
        data = json.load(open(uni, encoding="utf-8"))
        addrs = [int(e["addr"], 16) + 0x10 for e in data["transforms"] if y0 < e["pos"][1] < y1]
    if not addrs:
        print("[err] 没有地址")
        return
    d = arg("--dir", "e")
    pause = float(arg("--pause", 0.8))
    print("[cand] %d 地址 dir=%s" % (len(addrs), d))

    for ci in range(0, len(addrs), 90):
        chunk = addrs[ci:ci + 90]
        fn = "/data/local/tmp/wt%d.json" % ci
        lista = ",".join(hex(a) for a in chunk)
        cmd = "/data/local/tmp/nrtunity --pid %d --watch %s > %s 2>&1 &" % (pid, lista, fn)
        adb(["shell", "su -c \"%s\"" % cmd.replace('"', '\\"')], 20)
        time.sleep(pause)
        tx, ty = DIRS[d]
        adb(["shell", "input swipe %d %d %d %d 2600" % (STICK[0], STICK[1], tx, ty)], 20)
        time.sleep(5.6)   # watch 24 帧 x 200ms = 4.8s
        raw = adb(["shell", "su -c \"cat %s\"" % fn], 30)
        try:
            j = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
        except Exception as ex:
            print("[bad] %s head=%r" % (ex, raw[:200]))
            continue
        rows = j["watch"]
        first, last = rows[0]["v"], rows[-1]["v"]
        out = []
        for k, a in enumerate(chunk):
            f, l = first[k], last[k]
            if f is None or l is None:
                continue
            dx, dz = l[0] - f[0], l[2] - f[2]
            dd = (dx * dx + dz * dz) ** 0.5
            out.append((dd, a, f, l))
        out.sort(reverse=True)
        print("[chunk @%d] %d 地址" % (ci, len(chunk)))
        for dd, a, f, l in out[:12]:
            print("  0x%x  dxz=%.4f  a=[%.3f,%.3f,%.3f] b=[%.3f,%.3f,%.3f]" % (a, dd, f[0], f[1], f[2], l[0], l[1], l[2]))


if __name__ == "__main__":
    main()
