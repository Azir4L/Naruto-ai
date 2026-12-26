"""阶段 1：成对结构扫描（--pair / --refine-pair），绕开"不知道血量量纲"。

核心思路：
  血量必然是一对「当前值 / 最大值」，比例 = 血条比例。
  在整段 rw 里滑动 4 字节，对每个位置 A 读 v1=@A、v2=@A+stride，
  保留 v1/v2 落在血条比例窄带内的地址。int32 / float32 / f64 三种量纲都支持。

**全程绝不复位**（复位会重建对手对象，地址全部作废）：
  scan  = 血条 x 时收候选（--pair --ratio x±tol）
  beat  = 只点单发 skill1 把血压到 y（单发约 -0.10，叠技能会一次打到 0.58）
  refine= --refine-pair 现场重读 (A, A+stride) 重算比例，只留落在 y±tol 的

用法：
  py mem_hp21.py              # int32|float32 对，stride=4
  py mem_hp21.py --stride 8
  py mem_hp21.py --f64        # Lua 5.3 double 对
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

RESET = (1024, 88)
SKILL1 = (2064, 1264)
BIN = "/data/local/tmp/pa.bin"

TOL = 0.006          # 比例窄带半宽（越窄候选越少；0.025 会出 120 万候选）
MAX_WATCH = 80       # 候选 <= 这个数就 --watch 复核


def sh(cmd, timeout=900):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def itap(x, y, wait=0.0):
    sh("input tap %d %d" % (x, y), timeout=20)
    if wait:
        time.sleep(wait)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def log(msg):
    print(msg, flush=True)


def run_nrt(pid, extra, timeout=900):
    cmd = "su -c '/data/local/tmp/nrthunt --pid %s %s'" % (pid, extra)
    r = sh(cmd, timeout=timeout)
    lines = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    for l in lines:
        if "[pair]" in l or "[nrt E]" in l or "survived" in l:
            log("    " + l)
    return lines


def beat_to(target, tries=12):
    """只点单发 skill1 逐步压血。返回 (起点, 终点)。
    skill1 有约 1.5-2s 冷却，所以每次点完等 1.6s；冷却中点击不掉血，靠 tries 兜住。"""
    start = opp()
    prev = start
    for _ in range(tries):
        itap(*SKILL1)
        time.sleep(1.6)
        cur = opp()
        if cur <= target:
            return start, cur
        if abs(cur - prev) < 1e-4:
            time.sleep(1.0)          # 冷却中，再等一会
            itap(*SKILL1)
            time.sleep(1.6)
            cur = opp()
            if cur <= target:
                return start, cur
        prev = cur
    return start, opp()


def parse_survived(lines):
    """从 --refine-pair 的 JSON 行里抽出地址。"""
    out = []
    for l in lines:
        if not l.startswith("{"):
            continue
        try:
            d = json.loads(l)
        except Exception:
            continue
        if "addr" in d:
            out.append(d["addr"])
    return out


def watch(pid, addrs, rounds=8, interval=400):
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --watch %s "
           "--rounds %d --interval %d%s'"
           % (pid, ",".join(addrs), rounds, interval,
              " --i32" if False else ""))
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
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stride", type=int, default=4)
    ap.add_argument("--f64", action="store_true")
    ap.add_argument("--tol", type=float, default=TOL)
    a = ap.parse_args()

    pid = R.pid()
    log("pid=%s stride=%d f64=%s tol=%.3f" % (pid, a.stride, a.f64, a.tol))
    itap(*RESET, wait=2.0)
    time.sleep(0.6)
    x = opp()
    log("复位后 opp=%.4f" % x)
    if x < 0.97:
        itap(*RESET, wait=2.5)
        x = opp()
        log("再复位 opp=%.4f" % x)
    if x < 0.90:
        log("血条读不到满血（%.4f），退出" % x)
        return

    # 先打掉一截，避开满血 1.0 附近的海量巧合字段
    s0, x = beat_to(0.86)
    log("打到 %.4f -> %.4f" % (s0, x))
    if not (0.60 <= x <= 0.93):
        log("采样点不合适 %.4f" % x)
        return

    mode = "--pair-f64" if a.f64 else "--pair"
    lo, hi = x - a.tol, x + a.tol
    log("\n[扫描] %s --ratio %.4f,%.4f --stride %d  (全扫 2GB，约 15s)"
        % (mode, lo, hi, a.stride))
    t0 = time.time()
    run_nrt(pid, "%s --ratio %.4f,%.4f --stride %d --sample 1 --hz 2 "
                "--out %s" % (mode, lo, hi, a.stride, BIN))
    log("    耗时 %.1fs" % (time.time() - t0))

    if R.pid() != pid:
        log("pid 变了（%s -> %s），地址作废" % (pid, R.pid()))
        return

    cur_bin = BIN
    prev = x
    for rnd in range(1, 4):
        target = prev - 0.13
        if target < 0.15:
            break
        _, y = beat_to(target)
        if not (0.02 < prev - y < 0.40):
            log("  第%d轮掉血异常 %.4f -> %.4f（差 %.4f）" % (rnd, prev, y, prev - y))
            return
        lo2, hi2 = y - a.tol, y + a.tol
        nxt = "/data/local/tmp/pb%d.bin" % rnd
        log("\n[第%d轮] %.4f -> %.4f  收敛到比例 [%.4f,%.4f]" % (rnd, prev, y, lo2, hi2))
        lines = run_nrt(pid, "--refine-pair %s --rlo %.4f --rhi %.4f --stride %d "
                             "--out %s" % (cur_bin, lo2, hi2, a.stride, nxt))
        addrs = parse_survived(lines)
        prev = y
        if not addrs:
            log("  第%d轮无候选" % rnd)
            return
        log("  余 %d 个" % len(addrs))
        for ad in addrs[:12]:
            log("     %s" % ad)
        if len(addrs) <= MAX_WATCH:
            log("\n[watch] 复核 %d 个（应该看到随血条单调下降）" % len(addrs))
            rows = watch(pid, addrs, 8, 400)
            if rows:
                for i, ad in enumerate(addrs):
                    vals = [r[i] for r in rows if i < len(r)]
                    if len(vals) >= 3 and vals[-1] < vals[0] * 0.998:
                        log("   ★ %s  %s" % (ad, [round(v, 5) for v in vals]))
                    else:
                        log("     %s  %s" % (ad, [round(v, 5) for v in vals]))
            return
        cur_bin = nxt
        time.sleep(0.4)

    log("收敛未完成，最后文件 %s" % cur_bin)


if __name__ == "__main__":
    main()
