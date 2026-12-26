"""验证 0x7893772d3770 / 0x7893772d3778 是不是对手血量。

它们来自「复位回血」唯一变量法：打掉血到 0.9602 → 采样 → 复位回 1.0 →
refine-rel 只剩这两个，base=0.960938 → 0.998047（比例 1.0386，血条实际 1.0415，
误差来自血条像素量化）。

三重判据：
  A 静态：不变
  B 打斗：随 skill1 掉血下降
  C 复位：立刻回 1.0
"""
import subprocess, time, os, sys, json

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hp_bar, relaunch as R

ADDRS = "0x7893772d3770,0x7893772d3778"
RESET = (1024, 88)
SKILL1 = (2064, 1264)


def sh(cmd, timeout=200):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def itap(x, y):
    sh("input tap %d %d" % (x, y), timeout=20)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def watch(p, rounds, interval):
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --watch %s --rounds %d "
           "--interval %d'" % (p, ADDRS, rounds, interval))
    rows = []
    for line in sh(cmd, timeout=240).stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
                if "v" in d:
                    rows.append(d["v"])
            except Exception:
                pass
    return rows


def show(tag, rows):
    if not rows:
        print(tag, "无数据", flush=True)
        return
    a = [r[0] for r in rows]
    b = [r[1] for r in rows] if len(rows[0]) > 1 else a
    print("%s  n=%d  first=%.5f/%.5f  min=%.5f/%.5f  last=%.5f/%.5f"
          % (tag, len(rows), a[0], b[0], min(a), min(b), a[-1], b[-1]), flush=True)


def main():
    p = R.pid()
    print("pid", p, "bar", round(opp(), 4), flush=True)

    show("A 静态(应不变)", watch(p, 5, 300))

    # B：打斗中后台 watch
    proc = subprocess.Popen(
        [ADB, "-s", S, "shell",
         "su -c '/data/local/tmp/nrthunt --pid %s --watch %s --rounds 20 --interval 400'"
         % (p, ADDRS)], stdout=subprocess.PIPE, text=True)
    time.sleep(0.8)
    b0 = opp()
    itap(*SKILL1)
    time.sleep(1.6)
    itap(*SKILL1)
    time.sleep(1.6)
    b1 = opp()
    out = proc.communicate(timeout=120)[0]
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
                if "v" in d:
                    rows.append(d["v"])
            except Exception:
                pass
    print("B 打斗中  血条 %.4f -> %.4f (dmg %+.4f)" % (b0, b1, b0 - b1), flush=True)
    show("  内存", rows)

    # C：复位
    itap(*RESET)
    time.sleep(1.2)
    print("C 复位后  血条 %.4f" % opp(), flush=True)
    show("  内存", watch(p, 6, 300))


if __name__ == "__main__":
    main()
