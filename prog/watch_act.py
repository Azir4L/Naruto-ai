# -*- coding: utf-8 -*-
"""边用 nrtact 走位边 watch：只读 12 字节/地址，安全可重复。

流程：后台起 `nrtunity --pid P --watch A,B,... > file`，0.8s 后用 nrtact 发 `move <dir>`，
保持 2.4s 再 `move 8`，等 watch 结束，解析并输出每个地址的 dxz。

用法（在 runtime/ 下跑）:
  py -u ../prog/watch_act.py <pid> --uni <uni.json> [--y0 -3.6] [--y1 -2.0] [--dir 6]
  py -u ../prog/watch_act.py <pid> --addrs 0x...,0x... [--dir 6]
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import nrtnet  # noqa: E402

ADB = r"D:/leidian/LDPlayer14/adb.exe"
S = "emulator-5554"


def adb(args, t=90):
    p = subprocess.run([ADB, "-s", S] + args, capture_output=True, timeout=t)
    return (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")


def su(cmd, t=90):
    return adb(["shell", 'su -c "%s"' % cmd], t)


def arg(name, d):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return d


def main():
    pid = int(sys.argv[1])
    if "--addrs" in sys.argv:
        addrs = [int(x, 16) for x in arg("--addrs", "").split(",") if x.strip()]
    else:
        uni = arg("--uni", "")
        y0 = float(arg("--y0", -3.6))
        y1 = float(arg("--y1", -2.0))
        data = json.load(open(uni, encoding="utf-8"))
        addrs = [int(e["addr"], 16) + 0x10 for e in data["transforms"]
                 if y0 < e["pos"][1] < y1 and abs(e["pos"][0]) < 12 and abs(e["pos"][2]) < 8]
    if not addrs:
        print("[err] 没有地址")
        return
    d = int(arg("--dir", "6"))
    pause = float(arg("--pause", 0.8))
    hold = float(arg("--hold", 2.4))
    print("[cand] %d 地址 dir=%d" % (len(addrs), d))

    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.3)

    results = []
    for ci in range(0, len(addrs), 90):
        chunk = addrs[ci:ci + 90]
        fn = "/data/local/tmp/wa%d.json" % ci
        lista = ",".join(hex(a) for a in chunk)
        cmd = "/data/local/tmp/nrtunity --pid %d --watch %s > %s 2>&1 &" % (pid, lista, fn)
        su(cmd.replace('"', '\\"'), 20)
        time.sleep(pause)
        act.send("move %d" % d)
        time.sleep(hold)
        act.send("move 8")
        time.sleep(3.4)     # watch 24 帧 x 200ms = 4.8s，扣掉已过去的
        raw = su("cat %s" % fn, 30)
        try:
            j = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
        except Exception as ex:
            print("[bad] %s head=%r" % (ex, raw[:200]))
            continue
        rows = j["watch"]
        first, last = rows[0]["v"], rows[-1]["v"]
        for k, a in enumerate(chunk):
            f, l = first[k], last[k]
            if f is None or l is None:
                continue
            dx, dz = l[0] - f[0], l[2] - f[2]
            dd = (dx * dx + dz * dz) ** 0.5
            results.append((dd, a, f, l))
        print("[chunk @%d] %d 地址 done" % (ci, len(chunk)))

    act.send("reset")
    act.close()
    results.sort(reverse=True)
    print("=== top 20 ===")
    for dd, a, f, l in results[:20]:
        print("  0x%x  dxz=%.4f  a=[%.3f,%.3f,%.3f] b=[%.3f,%.3f,%.3f]"
              % (a, dd, f[0], f[1], f[2], l[0], l[1], l[2]))
    json.dump([{"addr": "0x%x" % a, "dxz": dd, "a": f, "b": l} for dd, a, f, l in results],
              open(os.path.join(_cap(), "watch_act.json"), "w", encoding="utf-8"), indent=0)


def _cap():
    return os.environ.get("NRT_CAP") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".cap")


if __name__ == "__main__":
    main()
