"""用「血量周期性回满」当筛选信号 —— 这是比比例收敛强得多的判据。

现象（实测）：连通 skill1 打木桩时，血条会在 3~4 次命中后自己跳回 1.0000，
不是因为回血（「禁止回复」已开，静置 25s 血量不动），而是某种重置。

这个「跳回」是一个极强的筛选信号：
  打血后 scan  → 大量 (cur/max ≈ 0.89) 的巧合对
  等它跳回满血后 refine-pair --rlo 0.995 --rhi 1.0
  → 只有真正的血量字段会跟着跳到 1.0，巧合对不会动

如果跳回时对象被重建（地址失效），refine 会返回 0 或者读数全变；
如果是数值变化，我们就能一次收敛到个位数。

用法：py mem_hp23.py [--stride 4] [--f64]
"""
import argparse
import json
import os
import subprocess
import sys
import time

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hp_bar
import relaunch as R

PANEL_OPEN = (72, 504)
SUMMON = (1096, 496)
NO_REGEN = (1034, 286)
PANEL_CLOSE = (1344, 392)
RESET = (1024, 88)
SKILL1 = (2064, 1264)
BIN = "/data/local/tmp/r1.bin"


def sh(cmd, timeout=900):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def tap(x, y, wait=0.0):
    sh("input tap %d %d" % (x, y), timeout=20)
    if wait:
        time.sleep(wait)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def log(m):
    print(m, flush=True)


def panel(action=None):
    tap(*PANEL_OPEN)
    time.sleep(1.3)
    if action:
        tap(*action)
        time.sleep(1.4)
    tap(*PANEL_CLOSE)
    time.sleep(1.0)


def summon():
    panel(SUMMON)


def run_nrt(pid, extra, timeout=900, keep_lines=False):
    cmd = "su -c '/data/local/tmp/nrthunt --pid %s %s'" % (pid, extra)
    r = sh(cmd, timeout=timeout)
    lines = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    for l in lines:
        if "[pair]" in l or "[refine" in l or "[nrt E]" in l:
            log("    " + l[:220])
    return lines


def addrs_of(lines):
    out = []
    for l in lines:
        if not l.startswith("{"):
            continue
        for blk in l.split("},{"):
            blk = blk.strip("[]{}")
            d = {}
            for kv in blk.split(","):
                if ":" not in kv:
                    continue
                k, v = kv.split(":", 1)
                d[k.strip().strip('"')] = v.strip()
            if "addr" in d:
                out.append(d["addr"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stride", type=int, default=4)
    ap.add_argument("--f64", action="store_true")
    ap.add_argument("--tol", type=float, default=0.006)
    a = ap.parse_args()

    pid = R.pid()
    log("pid=%s stride=%d f64=%s" % (pid, a.stride, a.f64))

    panel(NO_REGEN)                  # 关掉回血，避免干扰
    tap(*RESET, wait=2.2)
    summon()
    x = opp()
    log("就位 opp=%.4f" % x)
    if x < 0.97:
        tap(*RESET, wait=2.2)
        summon()
        x = opp()

    # 打一发，取不是满血的采样点
    tap(*SKILL1)
    time.sleep(1.6)
    x = opp()
    log("打一发后 opp=%.4f" % x)
    if not (0.60 <= x <= 0.95):
        log("采样点不合适 %.4f" % x)
        return

    mode = "--pair-f64" if a.f64 else "--pair"
    lo, hi = x - a.tol, x + a.tol
    log("\n[scan] %s --ratio %.4f,%.4f --stride %d" % (mode, lo, hi, a.stride))
    run_nrt(pid, "%s --ratio %.4f,%.4f --stride %d --sample 0.5 --hz 2 --out %s"
                % (mode, lo, hi, a.stride, BIN))

    if R.pid() != pid:
        log("pid 变了，作废")
        return

    # 反复打，直到血条自己跳回满血
    log("\n[打血] 等血条自己跳回 1.0000")
    jumped = False
    prev = x
    for i in range(10):
        tap(*SKILL1)
        time.sleep(1.6)
        cur = opp()
        log("  hit%d %.4f -> %.4f" % (i, prev, cur))
        if cur > prev + 0.05:
            log("  ★ 跳回了：%.4f -> %.4f" % (prev, cur))
            jumped = True
            break
        prev = cur
        if cur < 0.35:
            log("  掉太低了，放弃")
            return
    if not jumped:
        log("没有观察到跳回")
        return

    time.sleep(0.8)
    final = opp()
    log("\n跳回后 opp=%.4f，用 --refine-pair 找跟随跳到 1.0 的地址" % final)
    lines = run_nrt(pid, "--refine-pair %s --rlo 0.985 --rhi 1.0 --stride %d "
                         "--out /data/local/tmp/r2.bin" % (BIN, a.stride))
    addrs = addrs_of(lines)
    log("余 %d 个" % len(addrs))
    for ad in addrs[:30]:
        log("   %s" % ad)
    if not addrs:
        log("\n0 个 → 说明跳回时对象被重建了（地址全部失效），这条路走不通")
        return
    if len(addrs) <= 120:
        log("\n[watch] 复核 %d 个" % len(addrs))
        cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --watch %s --rounds 10 "
               "--interval 400'" % (pid, ",".join(addrs)))
        rows = []
        for line in sh(cmd, timeout=400).stdout.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    d = json.loads(line)
                    if "v" in d:
                        rows.append(d["v"])
                except Exception:
                    pass
        if rows:
            for i, ad in enumerate(addrs):
                vals = [r[i] for r in rows if i < len(r)]
                star = len(vals) >= 3 and max(vals) - min(vals) > 1e-4
                log("  %s %s  %s" % ("★" if star else " ", ad,
                                     [round(v, 5) for v in vals]))


if __name__ == "__main__":
    main()
