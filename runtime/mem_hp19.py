"""阶段 1 正解 v2：不复位 + 以 y/x 为中心的窄带比例筛选。

v1 的 bug：rlo=(y/x)*0.995, rhi=1.02 → 未变化的字段（ratio≈1.0）全部通过，
1613172 只被筛掉 2%。正确做法是**以 y/x 为中心开窄带**，未变化字段被排除。

流程：
  1. 复位一次
  2. 打到 ~0.85，在 [0.85±0.004] 采样（比在 1.0 附近采样少几个数量级）
  3. 再打到下一档，refine 保留 ratio ∈ [r*0.97, r*1.03]，r = 新血/旧血
  4. 重复收敛到 < 24 个
  5. 全部 --watch 复核
全程绝不复位。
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


def beat_until(target, tries=6):
    """连续打，直到血降到 target 以下。返回 (前值, 后值)。
    单发 skill1 约 -0.10，不要叠技能，否则一次就掉到 0.58。"""
    prev = opp()
    for _ in range(tries):
        itap(*SKILL1)
        time.sleep(0.75)
        cur = opp()
        if cur < target - 0.01:
            return prev, cur
        prev = cur
        time.sleep(0.8)
    return prev, opp()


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
    itap(*RESET, wait=1.8)
    x = opp()
    print("起点 opp=%.4f pid=%s" % (x, p), flush=True)
    if x < 0.93:
        itap(*RESET, wait=2.2)
        x = opp()
        print("复位一次 opp=%.4f" % x, flush=True)

    # 先打到 0.86 附近再采样（1.0 附近候选太多）
    a0, a1 = beat_until(0.87)
    print("第一段 %.4f -> %.4f" % (a0, a1), flush=True)
    x = a1
    if not (0.30 <= x <= 0.93):
        print("采样点不合适 %.4f" % x)
        return

    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --sample 1 --hz 2 "
           "--range %s,%s --out /data/local/tmp/n1.bin'"
           % (p, "%.6f" % (x - 0.004), "%.6f" % (x + 0.004)), timeout=600)
    for l in r.stdout.splitlines():
        if "[cand]" in l or "[stable]" in l:
            print("  ", l.strip(), flush=True)
    if R.pid() != p:
        print("pid 变了")
        return

    cur = "/data/local/tmp/n1.bin"
    prev = x
    for rnd in range(1, 4):
        target = prev - 0.14
        if target < 0.08:
            break
        _, y = beat_until(target)
        if not (0.05 < prev - y < 0.30):
            print("  第%d轮掉血异常 %.4f -> %.4f" % (rnd, prev, y), flush=True)
            break
        ratio = y / prev
        rlo, rhi = ratio * 0.97, ratio * 1.03
        nxt = "/data/local/tmp/n%d.bin" % (rnd + 1)
        r = sh("su -c '/data/local/tmp/nrthunt --pid %s --refine-rel %s "
               "--rlo %.6f --rhi %.6f --out %s'"
               % (p, cur, rlo, rhi, nxt), timeout=600)
        for l in r.stdout.splitlines():
            if "survived" in l:
                print("  第%d轮 %.4f->%.4f ratio≈%.4f  %s"
                      % (rnd, prev, y, ratio, l.strip()), flush=True)
        cands = parse_addrs(r.stdout)
        prev = y
        if not cands:
            print("  无候选")
            return
        print("     前几条: %s" % [(c[0], round(c[1], 5), round(c[2], 5)) for c in cands[:5]],
              flush=True)
        if len(cands) <= 24:
            names = [c[0] for c in cands]
            print("  --watch 复核 %d 个" % len(names), flush=True)
            rows = watch(names, 5, 300)
            if rows:
                for i in range(len(rows[0])):
                    vals = [rr[i] for rr in rows]
                    print("    %s  %s" % (cands[i][0], [round(v, 5) for v in vals]), flush=True)
            return
        cur = nxt
        time.sleep(0.3)

    print("收敛未完成，最后文件 %s" % cur, flush=True)


if __name__ == "__main__":
    main()
