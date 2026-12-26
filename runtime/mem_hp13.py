"""阶段 1 收尾：用「技能掉血 + 复位回血」两个精确事件定位血量字段。

2026-11-02 校准（都不再是猜测）：
  复位按钮      (1024, 88)   -> opp 0.8009 回到 1.0000
  skill1 一技能 (2064,1264)  -> dmg 0.0973   (CD 约 1.2s)
  skill2 二技能 (2024, 992)  -> dmg 0.0531   (吃能量)
  skill3 三技能 (2288, 904)  -> dmg 0.1239   (CD 12s)
  普攻          (2224,1168)  -> 0 伤害（距离不够 / 不是普攻位）

定位判据（唯一变量法）：
  1. 血条打到 X
  2. sample float [X-0.006, X+0.006]
  3. 点复位让血回 1.0
  4. refine-rel 保留 now/base ≈ 1.0/X 的地址
  5. 三重验证：打斗降 / 停手不变 / 复位回满
"""
import subprocess, time, os, sys, json
import numpy as np

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hp_bar, relaunch as R

RESET = (1024, 88)
SKILL1 = (2064, 1264)
SKILL2 = (2024, 992)
SKILL3 = (2288, 904)


def sh(cmd, timeout=300):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def itap(x, y):
    sh("input tap %d %d" % (x, y), timeout=20)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def reset_hp():
    itap(*RESET)
    time.sleep(1.0)


def hurt(times=1, gap=1.5):
    """用技能打，确保真的掉血。返回掉血前后的血条值。"""
    b = opp()
    for _ in range(times):
        itap(*SKILL1)
        time.sleep(gap)
    return b, opp()


def sample(p, lo, hi, out="/data/local/tmp/hpb.bin"):
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --sample 1 --hz 2 "
           "--range %.6f,%.6f --out %s'" % (p, lo, hi, out), timeout=300)
    print("  ", [l.strip() for l in r.stdout.splitlines()
                 if "[cand]" in l or "[stable]" in l], flush=True)


def refine_rel(p, rlo, rhi, src="/data/local/tmp/hpb.bin"):
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --refine-rel %s "
           "--rlo %.6f --rhi %.6f'" % (p, src, rlo, rhi), timeout=300)
    print("  ", r.stdout.strip().splitlines()[-2:], flush=True)
    out = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if not (line.startswith("{") or line.startswith("[{")):
            continue
        for blk in line.strip("[]").split("},{"):
            blk = blk.strip("[]{}")
            try:
                d = dict(kv.split(":", 1) for kv in blk.split(","))
                if "addr" in d:
                    out.append((d["addr"].strip('"'), float(d["base"]), float(d["v"])))
            except Exception:
                pass
    return out


def watch(p, names, rounds=6, interval=300):
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --watch %s --rounds %d "
           "--interval %d'" % (p, ",".join(names), rounds, interval))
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


def col(rows):
    if not rows:
        return []
    return [[round(r[i], 4) for r in rows] for i in range(len(rows[0]))]


def main():
    p = R.pid()
    print("pid", p, "opp", round(opp(), 4), flush=True)

    reset_hp()
    b, a = hurt(1, 1.6)
    print("skill1: %.4f -> %.4f  dmg=%+.4f" % (b, a, b - a), flush=True)
    if b - a < 0.03:
        b, a = hurt(2, 1.6)
        print("再补两下: %.4f -> %.4f" % (b, a), flush=True)
    x = a
    if x > 0.97 or x < 0.05:
        print("掉血不理想 (%.4f)，退出" % x)
        return

    print("sample [%.4f, %.4f]" % (x - 0.006, x + 0.006), flush=True)
    sample(p, x - 0.006, x + 0.006)
    if R.pid() != p:
        print("pid 变了，地址作废")
        return

    reset_hp()
    y = opp()
    print("复位后 %.4f  期望比例 %.4f" % (y, y / x), flush=True)
    if abs(y - 1.0) > 0.03:
        print("复位没生效，退出")
        return

    ratio = y / x
    cands = refine_rel(p, ratio * 0.97, ratio * 1.03)
    print("候选 %d 个" % len(cands), flush=True)
    if not cands:
        return
    for c in cands:
        print("   ", c, flush=True)
    names = [c[0] for c in cands]

    print("A 静态", col(watch(p, names, 5, 300)), flush=True)

    proc = subprocess.Popen(
        [ADB, "-s", S, "shell",
         "su -c '/data/local/tmp/nrthunt --pid %s --watch %s --rounds 22 --interval 400'"
         % (p, ",".join(names))], stdout=subprocess.PIPE, text=True)
    time.sleep(0.8)
    itap(*SKILL1)
    time.sleep(1.4)
    itap(*SKILL1)
    time.sleep(1.4)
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
    print("B 打斗中", col(rows), flush=True)

    reset_hp()
    print("C 复位后", col(watch(p, names, 6, 300)), flush=True)


if __name__ == "__main__":
    main()
