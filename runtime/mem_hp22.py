"""阶段 1：用「改变敌人位置」保证命中，做成对结构扫描（--pair / --refine-pair）。

相比 mem_hp21 的改进：不再靠视觉追赶（对手经常不在视野，`nrt_ring.dist` 恒 None），
改用训练场面板的「改变敌人位置」把对手传送到身边 —— 实测每次 skill1 稳定 -0.0973。

流程（全程不复位，避免对象重建）：
  1. 复位 + 改变敌人位置（满血，敌人贴身）
  2. 打一发 skill1 → 血条 x
  3. --pair --ratio x±tol 全扫（int32 对 / float32 对，stride 可调）
  4. 再打几发 → 血条 y
  5. --refine-pair --rlo y-tol --rhi y+tol 收敛
  6. 候选够少就 --watch 复核（要看到比例随血条单调下降）

用法：
  py mem_hp22.py                 # stride 4, int32|f32
  py mem_hp22.py --stride 8
  py mem_hp22.py --f64           # Lua double 对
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
NO_REGEN = (1034, 286)        # 「禁止回复」—— 必须开启，否则木桩会回血（实测 0.8982 → 1.0000）
PANEL_CLOSE = (1344, 392)
RESET = (1024, 88)
SKILL1 = (2064, 1264)
BIN = "/data/local/tmp/pz.bin"

MAX_WATCH = 80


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


def summon(close=True):
    """面板 → 改变敌人位置 → 关面板。让对手贴到我方身边。"""
    tap(*PANEL_OPEN)
    time.sleep(1.3)
    tap(*SUMMON)
    time.sleep(1.5)
    if close:
        tap(*PANEL_CLOSE)
        time.sleep(1.1)


def _gold(im, x=1034, y=286):
    """「禁止回复」按钮金色占比：开启 ≈0.113，关闭 =0.000。"""
    p = im[y - 18:y + 18, x - 55:x + 55].astype(int)
    rr, gg, bb = p[:, :, 0], p[:, :, 1], p[:, :, 2]
    return float(((rr > 150) & (gg > 110) & (bb < 120) & ((rr - bb) > 60)).mean())


def ensure_no_regen():
    """幂等开启「禁止回复」。绝不能盲点 —— 它是开关，盲点会把它关掉，
    木桩随即回血，导致 refine 前血条自己涨回去（0.8982 -> 1.0000 的真因）。"""
    tap(*PANEL_OPEN)
    time.sleep(1.4)
    if _gold(R.grab()) < 0.03:
        tap(*NO_REGEN)
        time.sleep(1.3)
        log("  已开启禁止回复")
    else:
        log("  禁止回复已开启")
    tap(*PANEL_CLOSE)
    time.sleep(1.0)


def one_hit():
    """打一发 skill1，返回 (前, 后)。skill1 冷却约 1.5s。"""
    a = opp()
    tap(*SKILL1)
    time.sleep(1.5)
    return a, opp()


def hit_until(target, max_hits=8):
    """连续单发 skill1 直到血条 <= target。返回 (起点, 终点, 命中次数)。"""
    start = opp()
    hits = 0
    for _ in range(max_hits):
        a, b = one_hit()
        if a - b > 0.02:
            hits += 1
        else:
            summon()          # 没打中，说明敌人跑远了，拉回来
        if b <= target:
            return start, b, hits
        time.sleep(0.5)
    return start, opp(), hits


def run_nrt(pid, extra, timeout=900):
    cmd = "su -c '/data/local/tmp/nrthunt --pid %s %s'" % (pid, extra)
    r = sh(cmd, timeout=timeout)
    lines = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    for l in lines:
        if "[pair]" in l or "[nrt E]" in l or "survived" in l:
            log("    " + l)
    return lines


def addrs_of(lines):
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
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --watch %s --rounds %d "
           "--interval %d'" % (pid, ",".join(addrs), rounds, interval))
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
    ap.add_argument("--tol", type=float, default=0.006)
    a = ap.parse_args()

    pid = R.pid()
    log("pid=%s stride=%d f64=%s tol=%.3f" % (pid, a.stride, a.f64, a.tol))

    ensure_no_regen()
    tap(*RESET, wait=2.2)
    summon()
    x = opp()
    log("就位 opp=%.4f" % x)
    if x < 0.97:
        tap(*RESET, wait=2.2)
        summon()
        x = opp()
        log("再就位 opp=%.4f" % x)

    s, x, hits = hit_until(0.90)
    log("打到 %.4f -> %.4f（命中 %d 次）" % (s, x, hits))
    if not (0.55 <= x <= 0.94):
        log("采样点不合适 %.4f" % x)
        return

    mode = "--pair-f64" if a.f64 else "--pair"
    lo, hi = x - a.tol, x + a.tol
    log("\n[扫描] %s --ratio %.4f,%.4f --stride %d" % (mode, lo, hi, a.stride))
    t0 = time.time()
    run_nrt(pid, "%s --ratio %.4f,%.4f --stride %d --sample 1 --hz 2 --out %s"
                % (mode, lo, hi, a.stride, BIN))
    log("    耗时 %.1fs" % (time.time() - t0))

    if R.pid() != pid:
        log("pid 变了，地址作废")
        return

    cur, prev = BIN, x
    for rnd in range(1, 4):
        target = prev - 0.13
        if target < 0.15:
            break
        _, y, hits = hit_until(target)
        if not (0.02 < prev - y < 0.40):
            log("  第%d轮掉血异常 %.4f -> %.4f" % (rnd, prev, y))
            return
        lo2, hi2 = y - a.tol, y + a.tol
        nxt = "/data/local/tmp/pz%d.bin" % rnd
        log("\n[第%d轮] %.4f -> %.4f（%d 命中）收敛到 [%.4f,%.4f]"
            % (rnd, prev, y, hits, lo2, hi2))
        lines = run_nrt(pid, "--refine-pair %s --rlo %.4f --rhi %.4f --stride %d --out %s"
                             % (cur, lo2, hi2, a.stride, nxt))
        addrs = addrs_of(lines)
        prev = y
        if not addrs:
            log("  无候选")
            return
        log("  余 %d 个" % len(addrs))
        for ad in addrs[:10]:
            log("     %s" % ad)
        if len(addrs) <= MAX_WATCH:
            log("\n[watch] 复核 %d 个" % len(addrs))
            rows = watch(pid, addrs, 10, 400)
            if rows:
                for i, ad in enumerate(addrs):
                    vals = [r[i] for r in rows if i < len(r)]
                    star = len(vals) >= 3 and vals[-1] < vals[0] * 0.998
                    log("  %s %s  %s" % ("★" if star else " ", ad,
                                         [round(v, 5) for v in vals]))
            return
        cur = nxt
        time.sleep(0.4)

    log("收敛未完成，最后文件 %s" % cur)


if __name__ == "__main__":
    main()
