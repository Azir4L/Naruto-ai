"""阶段 1（f64 路线）：如果血量是 xLua 的 double，就用 double 值域 + 复位比例筛。

为什么试 f64：
  游戏带 libxlua.so，Lua 的 number 就是 C double。此前只扫过 float32 与 int32，
  唯一变量法给出 2~4 个候选全部通不过三重验证（它们在 float32 上恒为 0.99805），
  说明血量要么在 double 里，要么是「当前值 + 最大值」的整数对。

流程（和 float 版一致，只换量纲）：
  1. 打掉血 -> 读血条 X
  2. --f64 --sample --range [X-0.004, X+0.004]
  3. 点复位 (1024,88) 回 1.0
  4. --refine-rel 保留 now/base ≈ 1/X
  5. 三重验证
"""
import subprocess, time, os, sys, json

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hp_bar, relaunch as R

RESET = (1024, 88)
SKILL1 = (2064, 1264)
SKILL3 = (2288, 904)


def sh(cmd, timeout=300):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def itap(x, y):
    sh("input tap %d %d" % (x, y), timeout=20)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def gather(p, lo, hi, secs=1.0, hz=2, out="/data/local/tmp/hpf.bin"):
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --f64 --sample %s --hz %s "
           "--range %.6f,%.6f --out %s'" % (p, secs, hz, lo, hi, out), timeout=400)
    for line in r.stdout.splitlines():
        if "[cand]" in line or "[stable]" in line:
            print("   ", line.strip(), flush=True)


def refine(p, rlo, rhi, src="/data/local/tmp/hpf.bin"):
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --f64 --refine-rel %s "
           "--rlo %.6f --rhi %.6f'" % (p, src, rlo, rhi), timeout=400)
    txt = r.stdout
    for line in txt.splitlines():
        if "-> " in line and "survived" in line:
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


def watch(p, addrs, rounds=5, interval=300):
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --f64 --watch %s --rounds %d "
           "--interval %d'" % (p, ",".join(addrs), rounds, interval))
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


def show(tag, rows):
    if not rows:
        print(tag, "无数据", flush=True)
        return
    n = len(rows[0])
    for i in range(n):
        vals = [r[i] for r in rows]
        print("%s [%d] first=%.5f min=%.5f max=%.5f last=%.5f"
              % (tag, i, vals[0], min(vals), max(vals), vals[-1]), flush=True)


def main():
    p = R.pid()
    itap(*RESET)
    time.sleep(1.2)
    print("pid %s  复位后 opp=%.4f" % (p, opp()), flush=True)

    # 打到掉 ~8%
    itap(*SKILL1)
    time.sleep(1.6)
    itap(*SKILL3)
    time.sleep(1.8)
    x = opp()
    print("打到 %.4f（期望落在 0.87~0.95）" % x, flush=True)
    if not (0.80 <= x <= 0.96):
        print("值不合适，退出")
        return

    print("f64 sample [%.4f, %.4f]" % (x - 0.004, x + 0.004), flush=True)
    gather(p, x - 0.004, x + 0.004)
    if R.pid() != p:
        print("pid 变了，地址作废")
        return

    itap(*RESET)
    time.sleep(1.3)
    y = opp()
    print("复位后 %.4f  期望比例 %.4f" % (y, y / x), flush=True)
    if abs(y - 1.0) > 0.03:
        print("复位没生效，退出")
        return

    ratio = y / x
    cands = refine(p, ratio * 0.975, ratio * 1.025)
    print("候选 %d 个" % len(cands), flush=True)
    if not cands:
        return
    for c in cands[:20]:
        print("   ", c, flush=True)
    names = [c[0] for c in cands[:16]]

    show("A 静态", watch(p, names, 5, 300))

    proc = subprocess.Popen(
        [ADB, "-s", S, "shell",
         "su -c '/data/local/tmp/nrthunt --pid %s --f64 --watch %s --rounds 16 --interval 400'"
         % (p, ",".join(names))], stdout=subprocess.PIPE, text=True)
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
    print("B 打斗中 血条 %.4f -> %.4f" % (b0, b1), flush=True)
    show("  内存", rows)


if __name__ == "__main__":
    main()
