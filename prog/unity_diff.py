# -*- coding: utf-8 -*-
"""nrtunity --diff 定位移动后变化最大的候选（定活体坐标），再用 --watch 复核。
用法: py -u unity_diff.py <pid> <dir: E|W|N|S> [gap_ms] [min_d]
"""
import sys, os, subprocess, json, time

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
STICK = (460, 1055)
OFF = {"E": (440, 0), "W": (-440, 0), "N": (0, -440), "S": (0, 440)}


def sh(cmd, to=300):
    return subprocess.run([ADB, "-s", S, "shell", cmd], capture_output=True, text=True, timeout=to)


def swipe(dx, dy, ms):
    return sh("input swipe %d %d %d %d %d" % (STICK[0], STICK[1], STICK[0] + dx, STICK[1] + dy, ms))


def main():
    pid = int(sys.argv[1])
    d = sys.argv[2] if len(sys.argv) > 2 else "E"
    gap = int(sys.argv[3]) if len(sys.argv) > 3 else 6000
    min_d = sys.argv[4] if len(sys.argv) > 4 else "1.0"
    dx, dy = OFF[d]
    # 后台起 diff
    p = subprocess.Popen(
        [ADB, "-s", S, "shell",
         "su -c '/data/local/tmp/nrtunity --pid %d --diff --gap-ms %d --min-d %s --max-d 30 --limit 60'" % (pid, gap, min_d)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    # 等 READY（快照 A 完成）
    t0 = time.time()
    line = ""
    while time.time() - t0 < 240:
        line = p.stdout.readline()
        if not line:
            break
        print("[log] " + line.rstrip())
        if "READY" in line:
            break
    # 持续走位填满 gap
    left = gap / 1000.0
    while left > 0:
        seg = min(2.4, left)
        swipe(dx, dy, int(seg * 1000))
        left -= seg + 0.15
    out, _ = p.communicate(timeout=300)
    out = out or ""
    for ln in out.splitlines():
        print("[log] " + ln)
    for ln in out.splitlines():
        if '"moved"' in ln:
            try:
                j = json.loads(ln[ln.index("{"):])
            except Exception:
                continue
            for it in j.get("moved", []):
                print("  0x%s  a=%s b=%s d=%.3f" % (it["addr"][2:], it["a"], it["b"], it["d"]))


if __name__ == "__main__":
    main()
