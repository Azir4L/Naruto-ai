"""关键假设检验 + 纯掉血轨迹法。

新假设（能一次性解释此前所有失败）：
    「复位/长按复位 = 重开一局」，Fighter 对象被销毁重建，
    所以 sample 得到的地址在复位后全部失效 —— refine-rel 恒 0 survivors
    不是判据错，是对象已经换了。

检验方法：
    sample 之后不复位，只继续掉血，看候选还能不能存活。

同时做纯掉血轨迹：打 40 秒，4Hz 采样，要求多次单调下降。
"""
import subprocess, time, os, sys, json

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hp_bar, relaunch as R

RESET = (1024, 88)
SKILL1 = (2064, 1264)
SKILL2 = (2024, 992)
SKILL3 = (2288, 904)
ATTACK = (2224, 1168)


def sh(cmd, timeout=600):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def itap(x, y):
    sh("input tap %d %d" % (x, y), timeout=20)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def lines_of(txt, *keys):
    return [l.strip() for l in txt.splitlines() if any(k in l for k in keys)]


def fmt(x):
    return "%.6f" % x


def test_reset_kills_object():
    """判断题：复位前后，同一批地址还有效吗？"""
    p = R.pid()
    itap(*RESET)
    time.sleep(1.5)
    itap(*SKILL1)
    time.sleep(1.7)
    x = opp()
    print("== 对象存活检验：先把血打到 %.4f" % x, flush=True)

    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --sample 1 --hz 2 "
           "--range %s,%s --out /data/local/tmp/t1.bin'"
           % (p, fmt(x - 0.006), fmt(x + 0.006)), timeout=500)
    print("  ", lines_of(r.stdout, "[cand]", "[stable]"), flush=True)

    # 不复位，继续打，只降不升
    itap(*SKILL3)
    time.sleep(1.9)
    y = opp()
    print("  继续打到 %.4f（不复位）" % y, flush=True)
    r2 = sh("su -c '/data/local/tmp/nrthunt --pid %s --refine-rel /data/local/tmp/t1.bin "
            "--rlo 0.0 --rhi %s'" % (p, fmt(y / x + 0.01)), timeout=500)
    print("  ", lines_of(r2.stdout, "survived"), flush=True)
    keep_nr = [l for l in r2.stdout.splitlines() if l.strip().startswith("{")]
    for l in keep_nr[:6]:
        print("   ", l.strip()[:160], flush=True)

    # 现在复位，看同样地址是否还读得出合理值
    addrs = []
    for l in keep_nr:
        for blk in l.strip().split("},{"):
            blk = blk.strip("[]{}")
            for kv in blk.split(","):
                if kv.startswith('"addr"'):
                    addrs.append(kv.split(":")[1].strip().strip('"'))
    if not addrs:
        print("  无候选，对象检验跳过", flush=True)
        return
    itap(*RESET)
    time.sleep(1.6)
    z = opp()
    w = sh("su -c '/data/local/tmp/nrthunt --pid %s --watch %s --rounds 3 --interval 300'"
           % (p, ",".join(addrs[:8])), timeout=300)
    print("  复位后 opp=%.4f，同样地址读数：" % z, flush=True)
    for l in w.stdout.splitlines():
        if l.strip().startswith("{"):
            print("   ", l.strip(), flush=True)


def traj():
    """纯掉血轨迹：40 秒持续输出，4Hz 采样，要求多次单调下降。"""
    p = R.pid()
    itap(*RESET)
    time.sleep(1.5)
    x = opp()
    print("\n== 轨迹法：起点 %.4f" % x, flush=True)
    if not (0.85 <= x <= 1.0):
        print("  起点不合适")
        return
    lo, hi = max(0.0, x - 0.75), min(1.0, x + 0.01)
    proc = subprocess.Popen(
        [ADB, "-s", S, "shell",
         "su -c '/data/local/tmp/nrthunt --pid %s --sample 40 --hz 4 "
         "--range %s,%s --out /data/local/tmp/traj.bin'"
         % (p, fmt(lo), fmt(hi))],
        stdout=subprocess.PIPE, text=True)
    time.sleep(3.0)
    t0 = time.time()
    while time.time() - t0 < 40:
        itap(*SKILL3)
        time.sleep(0.35)
        itap(*SKILL1)
        time.sleep(0.55)
        itap(*SKILL2)
        time.sleep(0.35)
        itap(*SKILL1)
        time.sleep(0.75)
        itap(*ATTACK)
        time.sleep(0.4)
    out = proc.communicate(timeout=200)[0]
    print("  ", lines_of(out, "[cand]", "[stable]", "[sample]"), flush=True)
    y = opp()
    print("  终点 %.4f（掉 %.4f）" % (y, x - y), flush=True)

    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --analyze /data/local/tmp/traj.bin "
           "--min-drop 0.02 --top 20'" % p, timeout=500)
    for l in r.stdout.splitlines():
        if l.strip().startswith("{") or "analyze" in l or "top" in l:
            print("  ", l.strip()[:200], flush=True)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "both"
    if what in ("both", "obj"):
        test_reset_kills_object()
    if what in ("both", "traj"):
        traj()
