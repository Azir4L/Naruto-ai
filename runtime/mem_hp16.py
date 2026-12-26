"""阶段 1：换「原始血量量纲」找血量字段。

已排除的量纲
  * float32 归一化 [0,1]      -> 唯一变量法候选全过不了三重验证
  * f64 归一化 [0,1]          -> 97 个候选，复位后 0 个存活
  * int32 == 3105960 (满血)   -> 只有 30 个 .so 常量池，不随血量变

剩下的可能：血量按**原始血量单位**存（3105960 附近），只是不是 int32 而是 float32，
或者 int32 但满血不是刚好 3105960。所以这里直接扫「原始单位的窄带」：

    H3: float32 ∈ [3105960*x*(1-e), 3105960*x*(1+e)]
    H4: int32   同区间

判据仍是唯一变量法：打到 x → sample → 复位回满 → refine-rel 得 max/x。
"""
import subprocess, time, os, sys, json

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hp_bar, relaunch as R

HP_FULL = 3105960.0
RESET = (1024, 88)
SKILL1 = (2064, 1264)
SKILL2 = (2024, 992)
SKILL3 = (2288, 904)


def sh(cmd, timeout=400):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def itap(x, y):
    sh("input tap %d %d" % (x, y), timeout=20)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def hunt(p, mode, lo, hi, tag):
    """mode: '' | '--i32' | '--f64'"""
    print("\n== %s  %s range=[%.1f, %.1f]" % (tag, mode or "float", lo, hi), flush=True)
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s %s --sample 1 --hz 2 "
           "--range %.4f,%.4f --out /data/local/tmp/h%s.bin'"
           % (p, mode, lo, hi, tag), timeout=500)
    n = 0
    for line in r.stdout.splitlines():
        if "[cand]" in line or "[stable]" in line:
            print("   ", line.strip(), flush=True)
            if "[stable]" in line:
                try:
                    n = int(line.strip().split("[stable]")[1].split()[0])
                except Exception:
                    pass
    return n


def refine(p, mode, rlo, rhi, tag):
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s %s --refine-rel /data/local/tmp/h%s.bin "
           "--rlo %.6f --rhi %.6f'" % (p, mode, tag, rlo, rhi), timeout=500)
    txt = r.stdout
    for line in txt.splitlines():
        if "survived" in line:
            print("   ", line.strip(), flush=True)
    out = []
    for line in txt.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        for blk in line.split("},{"):
            blk = blk.strip("[]{}")
            d = {}
            for kv in blk.split(","):
                if ":" not in kv:
                    continue
                k, v = kv.split(":", 1)
                d[k.strip().strip('"')] = v.strip()
            if "addr" in d:
                out.append((d["addr"].strip('"'), float(d["base"]), float(d["v"])))
    return out


def watch(p, mode, addrs, rounds=5, interval=300):
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s %s --watch %s --rounds %d "
           "--interval %d'" % (p, mode, ",".join(addrs), rounds, interval))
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


def one(mode, tag):
    p = R.pid()
    itap(*RESET)
    time.sleep(1.3)
    itap(*SKILL1)
    time.sleep(1.6)
    itap(*SKILL3)
    time.sleep(1.8)
    x = opp()
    print("\n[%s] pid=%s  打到 %.4f  原始量 %.0f" % (tag, p, x, HP_FULL * x), flush=True)
    if not (0.60 <= x <= 0.95):
        print("   血量不合适，跳过")
        return
    v = HP_FULL * x
    e = 0.004
    if not hunt(p, mode, v * (1 - e), v * (1 + e), tag):
        print("   无候选")
        return
    if R.pid() != p:
        print("   pid 变了")
        return
    itap(*RESET)
    time.sleep(1.4)
    y = opp()
    print("   复位后 %.4f 期望比例 %.4f" % (y, y / x), flush=True)
    if abs(y - 1.0) > 0.03:
        print("   复位没生效")
        return
    r = y / x
    cands = refine(p, mode, r * 0.98, r * 1.02, tag)
    print("   候选 %d 个" % len(cands), flush=True)
    for c in cands[:12]:
        print("     ", c, flush=True)
    if not cands:
        return
    names = [c[0] for c in cands[:12]]
    print("   A 静态", watch(p, mode, names, 4, 300), flush=True)
    proc = subprocess.Popen(
        [ADB, "-s", S, "shell",
         "su -c '/data/local/tmp/nrthunt --pid %s %s --watch %s --rounds 14 --interval 400'"
         % (p, mode, ",".join(names))], stdout=subprocess.PIPE, text=True)
    time.sleep(0.8)
    b0 = opp()
    itap(*SKILL1)
    time.sleep(1.6)
    itap(*SKILL3)
    time.sleep(1.8)
    b1 = opp()
    out = proc.communicate(timeout=150)[0]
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
    print("   B 打斗中 血条 %.4f -> %.4f" % (b0, b1), flush=True)
    for i in range(len(rows[0]) if rows else 0):
        vals = [r[i] for r in rows]
        print("     [%d] %s" % (i, [round(v, 3) for v in vals]), flush=True)


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "both"
    if which in ("both", "f32"):
        one("", "raw32")
    if which in ("both", "i32"):
        one("--i32", "rawi32")


if __name__ == "__main__":
    main()
