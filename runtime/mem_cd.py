#!/usr/bin/env python
"""
mem_cd.py —— 用内存值判技能冷却（不依赖任何视觉特征）

视觉判 CD 的两个死穴（`buttons()` 都踩过）：
  ① 技能特效盖住按钮 → 饱和度反弹 → 明明在 CD 却判成可用
  ② 头像类按钮常驻灰雾 → 写死阈值必然误判
所以改读内存：CD 在客户端一定是个随时间递减的 float。

流程（两段式，先把候选窄化到少数几个地址）：
  scan   ：触发一次技能 → 页级 hash 差分 → 取变化页里的 float 候选
           → 继续采样，只留「持续递减」的 → 打印前 N 个
  watch  ：盯住 scan 选出的地址，连续采样，打印波形 + 判定「该技能是否在 CD」
  verify ：对每个技能跑一次 scan+watch，输出 models/mem_cd.json

  py mem_cd.py scan  --pid 6129 --cmd "act1 10"
  py mem_cd.py watch --pid 6129 --addrs 0x40003334f968,0x713637cc64d8 --rounds 24
  py mem_cd.py verify --pid 6129 --btn 1,2,3
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ADB = os.environ.get("NRT_ADB", r"D:/MuMu Player 12/shell/adb.exe")
DEV = os.environ.get("NRT_DEV", "127.0.0.1:16416")
NRTCD = "/data/local/tmp/nrtcd"


def run(args, timeout=180):
    cmd = [ADB, "-s", DEV, "shell", "su -c " + json.dumps(" ".join(args))]
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    return r.stdout.decode("utf-8", "replace"), r.returncode


def parse_json_blocks(text):
    """nrtcd 的 JSON 可能跨多行；抓最外层 {...}"""
    out = []
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                out.append(text[start:i + 1])
                start = -1
    return out


def scan(pid, cmd, port=9701, delay_ms=200, rounds=4, interval=240,
         vmin=0.2, vmax=90.0, top=15):
    args = [NRTCD, "--pid", str(pid), "--trigger", "'%s'" % cmd,
            "--port", str(port),
            "--delay-ms", str(delay_ms), "--rounds", str(rounds),
            "--interval", str(interval), "--min", str(vmin),
            "--max", str(vmax), "--top", str(top)]
    text, rc = run(args)
    blocks = parse_json_blocks(text)
    for b in blocks:
        try:
            return json.loads(b), text
        except Exception:
            continue
    return None, text


def watch(pid, addrs, rounds=20, interval=240):
    args = [NRTCD, "--pid", str(pid), "--watch", ",".join(addrs),
            "--rounds", str(rounds), "--interval", str(interval)]
    text, rc = run(args)
    blocks = parse_json_blocks(text)
    for b in blocks:
        try:
            return json.loads(b), text
        except Exception:
            continue
    return None, text


def series_of(w, k):
    """从 watch 结果取第 k 个地址的 [(t_ms, value)]"""
    out = []
    for row in w["watch"]:
        out.append((row["t"], row["v"][k]))
    return out


def analyze(series):
    """
    [(t_ms, value)] → (是否像倒计时, 下降速率/秒, 描述)

    真 CD 的特征（同时满足才算）：
      · 用真实时间戳算斜率，不靠猜采样间隔
      · 斜率 ≈ -1.0 /秒（游戏里按秒走）
      · 单调不增，且终点严格小于起点
    """
    if len(series) < 5:
        return False, 0.0, "too-few"
    vals = [v for _, v in series]
    ts = [t for t, _ in series]
    if min(vals) < -0.001:
        return False, 0.0, "negatives"
    dt = (ts[-1] - ts[0]) / 1000.0
    if dt <= 0.05:
        return False, 0.0, "no-span"
    drops = sum(1 for i in range(1, len(vals)) if vals[i] <= vals[i - 1] + 1e-4)
    mono = drops / (len(vals) - 1)
    span = vals[0] - vals[-1]
    rate = span / dt
    ok = mono > 0.90 and 0.5 < rate < 2.0 and vals[0] > 1.0 and span > 0.8
    return ok, round(rate, 3), (
        f"mono={mono:.2f} rate={rate:.2f}/s span={span:.2f} "
        f"v0={vals[0]:.2f} vN={vals[-1]:.2f} dt={dt:.2f}s")


def cmd_scan(a):
    r, text = scan(a.pid, a.cmd, a.port, a.delay_ms, a.rounds, a.interval,
                   a.min, a.max, a.top)
    if r is None:
        print(text[-2000:])
        return
    print(f"changed_pages={r['changed_pages']}  candidates={r['candidates']}")
    for t in r["top"]:
        print(f"  {t['addr']}  v0={t['v0']:9.4f} → {t['v']:9.4f}  "
              f"hits={t['hits']}/{t['samples']}")
    print("\n下一步：py mem_cd.py watch --pid %d --addrs %s"
          % (a.pid, ",".join(t["addr"] for t in r["top"][:4])))


def cmd_watch(a):
    addrs = [s.strip() for s in a.addrs.split(",") if s.strip()]
    r, text = watch(a.pid, addrs, a.rounds, a.interval)
    if r is None:
        print(text[-2000:])
        return
    for k, addr in enumerate(addrs):
        ser = series_of(r, k)
        ok, rate, desc = analyze(ser)
        tag = "✓像冷却" if ok else " "
        print(f"{addr}  {tag} {desc}")
        print("   " + " ".join(f"{v:6.2f}" for _, v in ser[:26]))


def cmd_verify(a):
    """对每个技能跑一次 scan → 候选波形分析 → 选真正的 CD 地址"""
    out = {}
    for btn in [int(x) for x in a.btn.split(",")]:
        print(f"\n=== 技能按钮 {btn} (动作 {8 + btn}) ===")
        r, text = scan(a.pid, "act1 %d" % (8 + btn), a.port, 200, 4, 240,
                       0.2, 90.0, 10)
        if r is None:
            print("  扫描失败")
            continue
        addrs = [t["addr"] for t in r["top"][:8]]
        print(f"  候选 {len(addrs)} 个，观察波形…")
        w, _ = watch(a.pid, addrs, 20, 240)
        if w is None:
            continue
        best = None
        for k, addr in enumerate(addrs):
            ser = series_of(w, k)
            ok, rate, desc = analyze(ser)
            print(f"    {addr} {'✓' if ok else ' '} {desc}")
            if ok and (best is None or abs(rate - 1.0) < abs(best[2] - 1.0)):
                best = (addr, desc, rate)
        if best:
            out[str(btn)] = {"addr": best[0], "rate": best[2], "desc": best[1]}
        time.sleep(1.2)
    if out:
        p = os.path.join(HERE, "..", "models", "mem_cd.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print(f"\n写入 {p}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["scan", "watch", "verify"])
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--cmd", default="act1 10")
    ap.add_argument("--port", type=int, default=9701)
    ap.add_argument("--addrs", default="")
    ap.add_argument("--btn", default="1,2,3")
    ap.add_argument("--delay-ms", type=int, default=200)
    ap.add_argument("--rounds", type=int, default=4)
    ap.add_argument("--interval", type=int, default=240)
    ap.add_argument("--min", type=float, default=0.2)
    ap.add_argument("--max", type=float, default=90.0)
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args()

    if not a.pid:
        text, _ = run([NRTCD, "--pid", "1", "--probe"])
        m = re.search(r"pid=(\d+)", text)
        a.pid = int(m.group(1)) if m else 0
    if not a.pid:
        print("需要 --pid（用 adb shell pidof com.tencent.KiHan 取）")
        return

    {"scan": cmd_scan, "watch": cmd_watch, "verify": cmd_verify}[a.mode](a)


if __name__ == "__main__":
    main()
