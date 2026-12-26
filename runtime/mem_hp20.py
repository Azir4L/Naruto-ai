"""阶段 1：成对结构扫描（--pair），绕开"不知道血量量纲"。

思路：
  血量必然是一对「当前值 / 最大值」。
  在整段 rw 里滑动 4 字节，对每个位置 A 同时按 int32 和 float 读 v1=@A, v2=@A+4，
  保留 v1/v2 落在血条比例窄带内的地址。

关键是**全程不复位**（复位会重建对手对象，地址作废），所以：
  scan1 = 血条 x 时的 (v1/v2 ≈ x) 全集合
  打掉血到 y
  scan2 = (v1/v2 ≈ y) 全集合
  取地址交集 → 同时满足两个比例的结构，数量应该塌到个位数。

因为两次扫描对象都没变，地址可以直接求交，不需要 bin 文件。

用法：py mem_hp20.py
"""
import json
import subprocess
import sys
import time

import os

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hp_bar
import relaunch as R

RESET = (1024, 88)
SKILL1 = (2064, 1264)

TOL = 0.012          # 血条读数到比例的容差
MIN_CANDS = 1
WATCH_ROUNDS = 6
WATCH_MS = 400


def sh(cmd, timeout=600):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def itap(x, y, wait=0.0):
    sh("input tap %d %d" % (x, y), timeout=20)
    if wait:
        time.sleep(wait)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def pair_scan(pid, ratio, tag):
    """返回 {addr: ratio_float}。"""
    lo, hi = max(0.0, ratio - TOL), min(1.0, ratio + TOL)
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --pair "
           "--ratio %.6f,%.6f'" % (pid, lo, hi))
    t0 = time.time()
    r = sh(cmd, timeout=900)
    dt = time.time() - t0
    out = {}
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except Exception:
                continue
            a = d.get("addr")
            if a:
                out[a] = float(d.get("v", 0.0))
        elif "[pair]" in line or "[cand]" in line or "[stable]" in line:
            print("   ", line, flush=True)
    print("  [%s] ratio=%.4f → %d 个候选  (%.1fs)"
          % (tag, ratio, len(out), dt), flush=True)
    return out


def watch(pid, addrs, rounds=WATCH_ROUNDS, interval=WATCH_MS):
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --watch %s "
           "--rounds %d --interval %d'" % (pid, ",".join(addrs), rounds, interval))
    rows = []
    for line in sh(cmd, timeout=300).stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
                if "v" in d:
                    rows.append(d["v"])
            except Exception:
                pass
    return rows


def beat(target, tries=6):
    """只点单发 skill1，逐步把血压到 target 以下。返回新血条值。"""
    prev = opp()
    for _ in range(tries):
        itap(*SKILL1)
        time.sleep(0.8)
        cur = opp()
        if cur <= target:
            prev = cur
            if cur <= target:
                return cur
        prev = cur
        time.sleep(0.7)
    return opp()


def main():
    pid = R.pid()
    print("pid=%s" % pid, flush=True)
    itap(*RESET, wait=2.0)
    x = opp()
    print("复位后 opp=%.4f" % x, flush=True)
    if x < 0.97:
        itap(*RESET, wait=2.5)
        x = opp()
        print("再复位 opp=%.4f" % x, flush=True)
    if not (0.90 <= x <= 1.01):
        print("血条读不到满血，当前 %.4f，退出" % x)
        return

    # 第一次扫描：满血附近的 (cur/max) 结构。
    # 满血时 cur/max ≈ 1.0，与大量巧合字段重叠 → 先打掉一点再扫更干净。
    y = beat(0.86)
    print("打到 opp=%.4f" % y, flush=True)
    if not (0.55 <= y <= 0.93):
        print("采样点不合适 %.4f" % y)
        return
    s1 = pair_scan(pid, y, "S1")

    if R.pid() != pid:
        print("pid 变了（%s → %s），地址作废" % (pid, R.pid()))
        return

    z = beat(y - 0.14)
    print("再打到 opp=%.4f" % z, flush=True)
    if not (0.10 <= z <= y - 0.05):
        print("第二采样点不合适 %.4f" % z)
        return
    s2 = pair_scan(pid, z, "S2")

    common = sorted(set(s1) & set(s2))
    print("\n交集 %d 个" % len(common), flush=True)
    for a in common[:40]:
        print("   %s  %.5f -> %.5f" % (a, s1[a], s2[a]), flush=True)

    if not common:
        print("交集为空：血量不是相邻 4 字节的 cur/max 对（下一轮扩大 stride 到 8/16/32）")
        return

    if len(common) <= 60:
        print("\n--watch 复核（这里应该看到随血条单调下降）", flush=True)
        rows = watch(pid, common, WATCH_ROUNDS, WATCH_MS)
        if rows:
            for i, a in enumerate(common):
                vals = [r[i] for r in rows if i < len(r)]
                if len(vals) >= 2 and vals[-1] < vals[0] * 0.999:
                    print("   ★ %s  %s" % (a, [round(v, 5) for v in vals]), flush=True)
                else:
                    print("     %s  %s" % (a, [round(v, 5) for v in vals]), flush=True)
    else:
        print("候选仍多（%d），用更大 stride 或加第三段扫描" % len(common))


if __name__ == "__main__":
    main()
