"""用「时间维度」替代「位置维度」筛选：成对扫描 + 30 秒持续掉血轨迹 + analyze。

为什么换这条路：
  --pair 在单个时刻只能给出 ~30 万候选（占 2GB 的 0.06%，位置过滤已到极限）。
  真正的血量字段会在 30 秒里随着掉血**单调下降**，巧合对则纹丝不动。
  所以不再加位置判据，改为采一条时间轨迹，用 --analyze 的「下降次数 + 掉幅」打分。

关键做法：
  nrthunt 在设备上后台跑采样（setsid + &），PC 侧同时不停点技能 —— 这样才能在采样
  窗口内制造掉血。之前前台跑采样时 PC 无法并行点击，采到的全是静止快照。

用法：py mem_hp24.py [--secs 30] [--stride 4] [--f64] [--tol 0.02]
"""
import argparse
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
SKILL2 = (2024, 992)
SKILL3 = (2288, 904)
BIN = "/data/local/tmp/an.bin"
LOG = "/data/local/tmp/an.log"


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


def _gold(im, x=1034, y=286):
    """「禁止回复」按钮的金色占比：开启 ≈0.113，关闭 =0.000。"""
    p = im[y - 18:y + 18, x - 55:x + 55].astype(int)
    r, g, b = p[:, :, 2], p[:, :, 1], p[:, :, 0]     # grab() 是 BGR 还是 RGB 都兜住
    for rr, gg, bb in ((p[:, :, 0], p[:, :, 1], p[:, :, 2]), (r, g, b)):
        v = float(((rr > 150) & (gg > 110) & (bb < 120) & ((rr - bb) > 60)).mean())
        if v > 0.03:
            return v
    return 0.0


def panel(action=None):
    """开面板 → 可选点一个按钮 → 关面板。"""
    tap(*PANEL_OPEN)
    time.sleep(1.4)
    if action:
        tap(*action)
        time.sleep(1.5)
    tap(*PANEL_CLOSE)
    time.sleep(1.0)


def ensure_no_regen():
    """幂等开启「禁止回复」。绝不能盲点 —— 它是个开关，盲点会把它关掉，
    木桩随即开始回血（这是 0.8982 自己涨回 1.0000 的真实原因）。"""
    tap(*PANEL_OPEN)
    time.sleep(1.4)
    im = R.grab()
    if _gold(im) < 0.03:
        tap(*NO_REGEN)
        time.sleep(1.3)
        log("  已开启禁止回复")
    else:
        log("  禁止回复已是开启状态")
    tap(*PANEL_CLOSE)
    time.sleep(1.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=float, default=30.0)
    ap.add_argument("--stride", type=int, default=4)
    ap.add_argument("--f64", action="store_true")
    ap.add_argument("--tol", type=float, default=0.02)
    a = ap.parse_args()

    pid = R.pid()
    log("pid=%s stride=%d f64=%s secs=%.0f tol=%.3f"
        % (pid, a.stride, a.f64, a.secs, a.tol))

    ensure_no_regen()
    tap(*RESET, wait=2.2)
    panel(SUMMON)
    x = opp()
    log("就位 opp=%.4f" % x)
    if x < 0.97:
        tap(*RESET, wait=2.2)
        panel(SUMMON)
        x = opp()

    tap(*SKILL1)
    time.sleep(1.6)
    x = opp()
    log("打一发后 opp=%.4f" % x)
    if not (0.55 <= x <= 0.95):
        log("采样点不合适 %.4f" % x)
        return

    mode = "--pair-f64" if a.f64 else "--pair"
    lo, hi = max(0.0, x - a.tol), min(1.0, x + a.tol)
    inner = ("%s --ratio %.4f,%.4f --stride %d --sample %.0f --hz 2 --out %s"
             % (mode, lo, hi, a.stride, a.secs, BIN))
    log("\n[后台采样 %.0fs] %s --ratio %.4f,%.4f --stride %d"
        % (a.secs, mode, lo, hi, a.stride))
    sh("su -c 'setsid /data/local/tmp/nrthunt --pid %s %s "
       "> %s 2>&1 &'" % (pid, inner, LOG))
    time.sleep(2.2)          # 等它建完候选表开始采样

    # 采样窗口内持续掉血：skill1 → skill2 → skill1 → skill3 循环
    seq = [SKILL1, SKILL2, SKILL1, SKILL3]
    t0 = time.time()
    n = 0
    while time.time() - t0 < a.secs + 2:
        tap(*seq[n % len(seq)])
        n += 1
        time.sleep(1.1)
    log("采样期间点击 %d 次，血条 %.4f" % (n, opp()))
    time.sleep(1.0)
    tail = sh("su -c 'cat %s'" % LOG).stdout
    for l in tail.splitlines():
        if "[pair]" in l or "[nrt E]" in l:
            log("    " + l.strip()[:200])

    log("\n[analyze] 找单调下降的对")
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --analyze %s "
           "--min-drop 0.03 --top 25'" % (pid, BIN), timeout=600)
    out = r.stdout.strip()
    log(out[:4000] if out else "(空)")


if __name__ == "__main__":
    main()
