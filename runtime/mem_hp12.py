"""端到端：重进训练场 → 用「复位回血」定位血量 → 立刻三重验证。

为什么合成一个脚本：上一轮 4 个候选刚捞到，游戏就被全量扫描挤崩、pid 变了，
地址全部作废。所以「定位 → 验证」必须一口气跑完，中间不能有人的干预，
也不能被别的进程打断。每一步都检查 pid，pid 一变就重来。

定位原理（已实测有效）：
  1. 把对手血打到 ~0.92
  2. sample float [0.914, 0.926]  → 2.7 万个地址
  3. 点顶栏「复位」让血回 1.0
  4. refine-rel 保留 now/base ∈ [1.02, 1.16]  → 只剩 4 个
  5. 这 4 个里，能跟着「打斗下降 / 停手不变 / 复位回满」的才是血量
"""
import subprocess, time, os, sys, json
import numpy as np
from PIL import Image

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
PKG = "com.tencent.KiHan"
ACT = "com.tencent.KiHan/com.tencent.KiHan.MainActivity"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hp_bar, relaunch as R


def sh(cmd, timeout=300):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def pid():
    out = R.su("pidof %s" % PKG).stdout.strip()
    return out.split()[0] if out else None


def itap(x, y):
    sh("input tap %d %d" % (x, y), timeout=20)


# 2026-11-02 校准：顶栏「复位」真实坐标是 (1024,88)。
# 之前的 700/620/560 @ y=52 全部点空，导致 refine-rel 永远拿不到 1.09 倍变化。
RESET = (1024, 88)
# 2026-11-02 校准：点 (2260,1200) 实测 opp 0.9115 -> 0.8009；(2340,1200) 反而打空
ATTACK = (2260, 1200)


def reset_hp():
    itap(*RESET)
    time.sleep(0.9)


def opp_bar():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def ctl(cmd):
    sh("su -c '/data/local/tmp/nrtctl \"%s\"'" % cmd, timeout=30)


def hunt_damage(target_drop=0.06, max_rounds=14):
    """走到能打中的位置再打。

    对手常常不在视野内（截图里只有我方），此时原地连点必然 0 伤害。
    所以沿 8 个方向各走一段再挥几下，掉够 target_drop 就停。
    """
    base = opp_bar()
    for r in range(max_rounds):
        d = r % 8
        ctl("move %d" % d)
        time.sleep(0.62)
        ctl("release")
        time.sleep(0.12)
        for _ in range(7):
            itap(ATTACK[0], ATTACK[1])
            time.sleep(0.15)
        v = opp_bar()
        if base - v >= target_drop:
            print("  掉血 ok: %.4f -> %.4f (dir=%d)" % (base, v, d), flush=True)
            return v
    return opp_bar()


def ensure_in_arena():
    """重登直到进到训练场；用血条可读性当判据（训练场顶部一定有对手血条）。"""
    for attempt in range(3):
        p = pid()
        if p is None:
            R.main()
            p = pid()
        if p is None:
            continue
        v = opp_bar()
        if 0.5 < v <= 1.01:
            print("已在训练场 pid=%s opp=%.4f" % (p, v), flush=True)
            return p
        print("不在训练场(opp=%.4f)，重登" % v, flush=True)
        R.main()
    return pid()


def sample(p, lo, hi, out="/data/local/tmp/hpa.bin"):
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --sample 1 --hz 2 "
           "--range %f,%f --out %s'" % (p, lo, hi, out), timeout=300)
    print("  ", [l for l in r.stdout.splitlines()
                 if "[cand]" in l or "[stable]" in l], flush=True)


def refine_rel(p, rlo, rhi, src="/data/local/tmp/hpa.bin"):
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --refine-rel %s "
           "--rlo %f --rhi %f'" % (p, src, rlo, rhi), timeout=300)
    addrs = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.startswith("{") and '"addr"' in line:
            for blk in line.split("},{"):
                blk = blk.strip("[]{}")
                try:
                    d = dict(kv.split(":") for kv in blk.split(","))
                    if "addr" in d:
                        addrs.append((d["addr"].strip('"'),
                                      float(d["base"]), float(d["v"])))
                except Exception:
                    pass
    print("  refined ->", addrs, flush=True)
    return addrs


def watch(p, addrs, rounds=20, interval=400):
    lst = ",".join(addrs)
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --watch %s "
           "--rounds %d --interval %d'" % (p, lst, rounds, interval))
    out = sh(cmd, timeout=300).stdout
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
    return rows


def brief(rows, tag):
    if not rows:
        print(tag, "无数据", flush=True)
        return None
    n = len(rows[0])
    print(tag, "rounds=%d" % len(rows), flush=True)
    for i in range(n):
        col = [r[i] for r in rows]
        print("    addr[%d] %s -> %s" % (i,
              " ".join("%.4f" % c for c in col[:3]),
              " ".join("%.4f" % c for c in col[-3:])), flush=True)
    return [[r[i] for r in rows] for i in range(n)]


def main():
    p = ensure_in_arena()
    if not p:
        print("进不去训练场")
        return

    # 1) 走到能打中的位置再打下去
    x = hunt_damage()
    print("低血 opp=%.4f" % x, flush=True)
    if x > 0.96:
        print("没打中，退出")
        return

    # 2) 采样
    sample(p, x - 0.006, x + 0.006)
    if pid() != p:
        print("pid 变了（%s -> %s），地址作废" % (p, pid()))
        return

    # 3) 复位（坐标 (1024,88) 已校准）
    reset_hp()
    y = opp_bar()
    print("复位后 opp=%.4f" % y, flush=True)
    ratio = y / x
    print("期望比例 %.4f" % ratio, flush=True)

    # 4) 比例筛选
    addrs = refine_rel(p, ratio * 0.97, ratio * 1.03)
    if not addrs:
        print("没有候选")
        return
    names = [a[0] for a in addrs]

    # 5) 三重验证
    brief(watch(p, names, rounds=5, interval=300), "A 静态(应不变)")

    proc_rows = None
    lst = ",".join(names)
    proc = subprocess.Popen(
        [ADB, "-s", S, "shell",
         "su -c '/data/local/tmp/nrthunt --pid %s --watch %s --rounds 24 --interval 400'"
         % (p, lst)], stdout=subprocess.PIPE, text=True)
    time.sleep(0.8)
    for i in range(20):
        itap(ATTACK[0], ATTACK[1])
        time.sleep(0.16)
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
    brief(rows, "B 打斗中(应下降)")

    reset_hp()
    brief(watch(p, names, rounds=6, interval=300), "C 复位后(应回 1.0)")


if __name__ == "__main__":
    main()
