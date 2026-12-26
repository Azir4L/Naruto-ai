"""用「掉血的绝对幅度」筛内存地址 —— 比筛值域精确得多。

背景：此前一整天的内存扫描全部失败，真正的根因是坐标映射错了（MuMu 的 rot90
被套到了雷电上），导致攻击全部落空、hp 从来没变过。现在攻击能真实掉血，
所以用「两快照之间某地址下降了 dmin~dmax」这个条件来筛。

血量可能的存储形态与对应的掉血幅度：
- 0~1 归一化 float：0.9784 → 0.9568，跌 0.0216
- 原始 int32：3038871 → 2971777，跌 67094
- 千分比/百分比：977 → 956，跌 21

所以 float 与 int32 两套阈值都跑一遍。
"""
import subprocess, time, sys, os, json, re

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
TMP = "/data/local/tmp"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar
import hunt2 as H

ADDR_RE = re.compile(r"^\s*(0x[0-9a-fA-F]+)\s*:\s*(-?[\d.eE+-]+)\s*->\s*(-?[\d.eE+-]+)")


def pid():
    r = subprocess.run([ADB, "-s", S, "shell", "su -c 'pidof com.tencent.KiHan'"],
                       capture_output=True, text=True, timeout=20)
    return r.stdout.strip().split()[0]


def hunt(*args, timeout=180):
    cmd = "su -c '/data/local/tmp/nrthunt %s'" % " ".join(args)
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def parse_top(out):
    hits = []
    for ln in out.splitlines():
        m = ADDR_RE.match(ln)
        if m:
            hits.append((m.group(1), float(m.group(2)), float(m.group(3))))
    return hits


def drop_scan(tag, extra, gap_ms=2600):
    """跑一次 --drop，同时在 gap 里猛打，让血量真的掉下来。"""
    p = pid()
    args = ["--pid", p, "--drop", "--gap-ms", str(gap_ms),
            "--all-rw", "--throttle-ms", "2"] + extra
    proc = subprocess.Popen(
        [ADB, "-s", S, "shell", "su -c '/data/local/tmp/nrthunt %s'" % " ".join(args)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    # 快照 A 大约要 3~5 秒（1.9GB，限速 8MB/块）
    time.sleep(6.0)
    h0 = H.hp()
    for _ in range(4):
        H.walk(2 if _ % 2 == 0 else 6, 0.35)
        H.swings(6)
    h1 = H.hp()
    out = proc.stdout.read()
    proc.wait()
    print(f"\n=== {tag} ===  hp {h0:.4f} -> {h1:.4f}  (掉 {h0-h1:+.4f})", flush=True)
    n = len([1 for ln in out.splitlines() if ln.strip().startswith("0x")])
    print(f"原始命中行 {n}", flush=True)
    hits = parse_top(out)
    print(f"解析到 {len(hits)} 条：", flush=True)
    for a, v0, v1 in hits[:12]:
        print(f"  {a}  {v0:.6g} -> {v1:.6g}", flush=True)
    return hits


def main():
    # 1) float 0~1 归一化血条
    f_hits = drop_scan("float ratio", ["--dmin", "0.008", "--dmax", "0.08",
                                       "--vlo", "0.4", "--vhi", "1.0"])
    # 2) int32 原始血量（跌 3 万 ~ 30 万）
    i_hits = drop_scan("int32 raw", ["--i32", "--dmin", "30000", "--dmax", "300000",
                                     "--vlo", "1500000", "--vhi", "3200000"])
    res = {"float": [[a, v0, v1] for a, v0, v1 in f_hits],
           "int32": [[a, v0, v1] for a, v0, v1 in i_hits]}
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "..", "models", "hp_drop_hits.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("\n写入 models/hp_drop_hits.json", flush=True)


if __name__ == "__main__":
    main()
