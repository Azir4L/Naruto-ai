"""阶段 1 正解：全程不复位，只靠「持续掉血」多轮收敛。

此前所有失败的总根因（2026-11-02 实证）：
    复位 / 长按复位会重建对手对象，sample 得到的地址在复位后全部失效，
    所以「打到 x -> sample -> 复位回满 -> refine-rel(比例≈max/x)」恒返回 0 survivors。
    反证：不复位、继续掉血到 y，refine-rel 立刻从 35052 -> 75 个存活，
    其中 0x78935e663420  base=0.897459 -> v=0.772946，与血条 0.8982 -> 0.7699 吻合。

正确流程：
    1. 复位一次，把血拉满，拿到干净起点
    2. sample float [1.0-e, 1.0+e]
    3. 打掉一截 -> refine-rel 保留 now/base ∈ [y/x - tol, 1.0]
    4. 再打掉一截 -> 再 refine
    5. 直到候选 < 20，全部 --watch 复核
    中途绝不复位。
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


def itap(x, y, wait=0.0):
    sh("input tap %d %d" % (x, y), timeout=20)
    if wait:
        time.sleep(wait)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def parse_addrs(txt):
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
                try:
                    out.append((d["addr"].strip('"'), float(d["base"]), float(d["v"])))
                except Exception:
                    pass
    return out


def beat(n=1):
    """打一套，稳定掉血。返回掉血后读数。"""
    for _ in range(n):
        itap(*SKILL3)
        time.sleep(0.4)
        itap(*SKILL1)
        time.sleep(0.55)
        itap(*SKILL2)
        time.sleep(0.4)
        itap(*SKILL1)
        time.sleep(0.5)
        itap(*ATTACK)
        time.sleep(0.7)
    return opp()


def watch(addrs, rounds=5, interval=300):
    p = R.pid()
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --watch %s --rounds %d "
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


def main():
    p = R.pid()
    itap(*RESET, wait=1.6)
    x = opp()
    print("起点 opp=%.4f  pid=%s" % (x, p), flush=True)
    if x < 0.93:
        itap(*RESET, wait=2.0)
        x = opp()
        print("再复位一次 opp=%.4f" % x, flush=True)

    # 1) 在满血处采样
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --sample 1 --hz 2 "
           "--range %s,%s --out /data/local/tmp/s1.bin'"
           % (p, "%.6f" % (x - 0.004), "%.6f" % (x + 0.004)), timeout=600)
    for l in r.stdout.splitlines():
        if "[cand]" in l or "[stable]" in l:
            print("  ", l.strip(), flush=True)
    if R.pid() != p:
        print("pid 变了，重来")
        return

    cur = "/data/local/tmp/s1.bin"
    prev = x
    round_no = 0
    while round_no < 4:
        y = beat(1)
        round_no += 1
        if not (0.02 < prev - y < 0.35):
            print("  第%d轮掉血异常 %.4f -> %.4f，停" % (round_no, prev, y), flush=True)
            break
        rlo = (y / x) * 0.995
        rhi = 1.02
        nxt = "/data/local/tmp/s%d.bin" % (round_no + 1)
        r = sh("su -c '/data/local/tmp/nrthunt --pid %s --refine-rel %s "
               "--rlo %.6f --rhi %.6f --out %s'"
               % (p, cur, rlo, rhi, nxt), timeout=600)
        for l in r.stdout.splitlines():
            if "survived" in l:
                print("  第%d轮 血 %.4f->%.4f  %s" % (round_no, prev, y, l.strip()), flush=True)
        cands = parse_addrs(r.stdout)
        prev = y
        if not cands:
            print("  没有候选了")
            return
        for c in cands[:8]:
            print("     ", c, flush=True)
        if len(cands) <= 24:
            names = [c[0] for c in cands]
            print("  --watch 复核 %d 个地址" % len(names), flush=True)
            rows = watch(names, 5, 300)
            if rows:
                n = len(rows[0])
                for i in range(n):
                    vals = [r_[i] for r_ in rows]
                    print("    %s  %s" % (cands[i][0], [round(v, 5) for v in vals]), flush=True)
            return
        cur = nxt
        time.sleep(0.3)

    print("已跑完 %d 轮，最后候选文件 %s" % (round_no, cur), flush=True)


if __name__ == "__main__":
    main()
