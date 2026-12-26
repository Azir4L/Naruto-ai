"""mem_hp30 —— 轨迹法找我方血量（血条当真值，Python 侧算相关）

对手血量是靠「就地比例链」找到的。我方血量同样在每秒都在变，
但一次 refine 只截取一个时刻，噪声太大。这里改成：

1. 开「敌人攻击」让我方血量持续下降；
2. 设备侧后台 `--pair --sample 10 --hz 3` 采样 30 轮（pair 文件里存的是 cur/max 比例）；
3. PC 侧每 0.25 秒读一次血条，形成时间序列；
4. 拉回 bin，按轮次对齐，算每个地址的 ratio 序列与血条序列的相关系数。

真血量的相关系数应接近 +1.0，且 mean|diff| < 0.02。
"""
import os
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar  # noqa: E402
import relaunch as R  # noqa: E402
import mem_hp26 as H  # noqa: E402

CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")
BIN = "/data/local/tmp/traj.bin"
RESET = (1024, 88)


def parse_pair(path):
    d = open(path, "rb").read()
    magic, count, rounds, hz = struct.unpack("<IIII", d[:16])
    print("  hdr magic=0x%08x count=%d rounds=%d hz=%d" % (magic, count, rounds, hz))
    off = 16
    addrs = struct.unpack("<%dQ" % count, d[off:off + 8 * count])
    off += 8 * count
    series = []
    for r in range(rounds):
        t = struct.unpack("<Q", d[off:off + 8])[0]
        off += 8
        vals = struct.unpack("<%df" % count, d[off:off + 4 * count])
        off += 4 * count
        series.append((t, vals))
    print("  解析 %d 轮，剩余字节 %d" % (len(series), len(d) - off))
    return list(addrs), series


def main():
    print("pid=%s" % H.pid())
    H.enemy_attack(False)
    R.tap(*RESET)
    time.sleep(2.0)
    print("复位 self=%.4f" % H.bar_self())

    # 先打掉一点，避免在满血附近采样（候选爆炸）
    H.enemy_attack(True, wait=2.2)
    H.enemy_attack(False)
    time.sleep(0.5)
    x = H.bar_self()
    print("起始 self=%.4f" % x)
    lo, hi = max(0.03, x - 0.10), min(0.99, x + 0.10)

    print("[1] 后台 pair 采样 30 轮 @3Hz，同时开敌人攻击")
    cmd = ("setsid /data/local/tmp/nrthunt --pid %s --pair --stride 8 "
           "--ratio %.4f,%.4f --pair-max 200000,4000000 "
           "--sample 10 --hz 3 --out %s </dev/null >/data/local/tmp/traj.log 2>&1 &"
           % (H.pid(), lo, hi, BIN))
    H.sh(cmd)
    time.sleep(0.5)

    H.enemy_attack(True)
    bars = []
    t0 = time.time()
    while time.time() - t0 < 11.5:
        bars.append((time.time() - t0, H.bar_self()))
        time.sleep(0.25)
    H.enemy_attack(False)
    print("  血条序列 %d 点：%.4f -> %.4f" % (len(bars), bars[0][1], bars[-1][1]))
    print(H.sh("tail -6 /data/local/tmp/traj.log"))

    print("[2] 拉回")
    os.makedirs(CAP, exist_ok=True)
    dst = os.path.join(CAP, "traj.bin")
    subprocess.run([H.ADB, "-s", H.SERIAL, "pull", BIN, dst], capture_output=True, text=True)
    addrs, series = parse_pair(dst)
    print("  候选 %d 个 / %d 轮" % (len(addrs), len(series)))

    print("[3] 相关性分析")
    import statistics
    import math
    bt = [t for t, _ in bars]
    bv = [v for _, v in bars]
    mb = statistics.mean(bv)
    vb = sum((v - mb) ** 2 for v in bv)
    best = []
    for i in range(len(addrs)):
        vs = [series[r][1][i] for r in range(len(series))]
        st = [(series[r][0] / 1000.0, vs[r]) for r in range(len(series))]
        # 采样按比例插值到血条时间轴（t 是设备 ms，用相对时刻匹配）
        t_start = st[0][0]
        aligned = []
        for r, (t, v) in enumerate(st):
            rel = r * (1.0 / 3)
            j = min(range(len(bt)), key=lambda k: abs(bt[k] - rel))
            aligned.append((bv[j], v))
        xs = [a for a, _ in aligned]
        ys = [b for _, b in aligned]
        mx = statistics.mean(xs)
        my = statistics.mean(ys)
        cov = sum((a - mx) * (b - my) for a, b in aligned)
        vx = sum((a - mx) ** 2 for a in xs)
        vy = sum((b - my) ** 2 for b in ys)
        if vx <= 0 or vy <= 0:
            continue
        corr = cov / math.sqrt(vx * vy)
        mdiff = statistics.mean(abs(b - a) for a, b in aligned)
        if corr > 0.90 and mdiff < 0.03:
            best.append((corr, -mdiff, addrs[i], ys[0], ys[-1], mdiff))
    best.sort(reverse=True)
    print("  通过阈值 %d 个" % len(best))
    for corr, _, a, v0, v1, md in best[:15]:
        print("    0x%x  corr=%+.4f  %.4f -> %.4f  mean|diff|=%.4f" % (a, corr, v0, v1, md))


if __name__ == "__main__":
    main()
