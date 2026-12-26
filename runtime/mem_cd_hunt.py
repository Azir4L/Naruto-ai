#!/usr/bin/env python
"""
mem_cd_hunt.py —— 在不规则按键时序下，找出「跟着按键跳变」的内存地址

为什么上一版判据会失败：`0x7136c20f8678` 每 2.96 秒自动重置一次
（2.96→0.20→2.96，周期恒定），看起来完美符合「线性递减 + 回零」，
实际上是渲染/特效的循环计时器。只看波形永远分辨不出来。

真正的判据是**时序相关性**：
  · 在 t=0 和 t=5 秒各按一次技能（间隔故意不等）
  · 真 CD 变量：每次按键后 ~0.3s 内从一个低值跳到一个高值
  · 循环计时器：跳变时刻与按键无关

一次 watch 能同时盯 64 个地址，所以先从差分扫描里取前若干候选，
再在后台启动 watch、同时用另一条 adb 连接按键，最后离线打分。

  py mem_cd_hunt.py --btn 1
  py mem_cd_hunt.py --btn 1 --press-at 3.0,7.5,11.0 --top 40
"""
import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))

ADB = os.environ.get("NRT_ADB", r"D:/MuMu Player 12/shell/adb.exe")
DEV = os.environ.get("NRT_DEV", "127.0.0.1:16416")
NRTCD = "/data/local/tmp/nrtcd"
NRTCTL = "/data/local/tmp/nrtctl"


def shell(cmd, timeout=180):
    r = subprocess.run([ADB, "-s", DEV, "shell", "su -c " + json.dumps(cmd)],
                       capture_output=True, timeout=timeout)
    return r.stdout.decode("utf-8", "replace")


def blocks(text):
    out, depth, start = [], 0, -1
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


def json_first(text):
    for b in blocks(text):
        try:
            return json.loads(b)
        except Exception:
            continue
    return None


def get_pid():
    txt = shell("pidof com.tencent.KiHan")
    m = re.search(r"(\d+)", txt)
    return int(m.group(1)) if m else 0


def scan(pid, cmd, top=40, rounds=5, interval=240):
    # trigger 里带空格（"act1 9"），必须单引号包住，否则被 shell 拆成两个 argv，
    # nrtcd 会因为多出裸参数直接打印 usage。
    args = [NRTCD, "--pid", str(pid), "--trigger", "'%s'" % cmd,
            "--delay-ms", "180", "--rounds", str(rounds),
            "--interval", str(interval), "--min", "0.5", "--max", "90",
            "--top", str(top)]
    txt = shell(" ".join(args))
    r = json_first(txt)
    return (r or {}).get("top", []), txt


def watch_bg(pid, addrs, rounds, interval):
    """在后台跑 watch，返回 (Popen, 结果容器)"""
    args = [NRTCD, "--pid", str(pid), "--watch", ",".join(addrs),
            "--rounds", str(rounds), "--interval", str(interval)]
    p = subprocess.Popen([ADB, "-s", DEV, "shell",
                          "su -c " + json.dumps(" ".join(args))],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return p


def press(idx):
    shell(f"{NRTCTL} act1 {idx}")


def score(rows, addrs, press_times, eps_ms=650.0, min_rise=0.6):
    """
    给每个地址打「按键相关性」分。

    rows: [{"t": ms, "v": [..]}]（t 是相对 watch 起点的毫秒）
    判据：每次按键后的 eps_ms 窗口内必须出现「向上跳变 >= min_rise」；
          且按键窗口之外的总跳变量应当很小。
    """
    out = []
    n = len(addrs)
    ts = [r["t"] for r in rows]
    for k in range(n):
        vals = [r["v"][k] for r in rows]
        rises = []          # (t, delta)
        for i in range(1, len(vals)):
            d = vals[i] - vals[i - 1]
            if d > 0:
                rises.append((ts[i], d))
        hit = 0
        for pt in press_times:
            ok = any(abs(rt - pt) <= eps_ms and d >= min_rise for rt, d in rises)
            if ok:
                hit += 1
        outside = sum(d for rt, d in rises
                      if all(abs(rt - pt) > eps_ms for pt in press_times))
        inside = sum(d for rt, d in rises
                     if any(abs(rt - pt) <= eps_ms for pt in press_times))
        cov = hit / max(1, len(press_times))
        out.append(dict(addr=addrs[k], cover=round(cov, 2), hits=hit,
                        inside=round(inside, 2), outside=round(outside, 2),
                        vmin=round(min(vals), 2), vmax=round(max(vals), 2)))
    out.sort(key=lambda d: (-d["cover"], d["outside"], -d["inside"]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--btn", type=int, default=1)
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--press-at", default="4.0,9.0")
    ap.add_argument("--watch-secs", type=float, default=14.0)
    ap.add_argument("--interval", type=int, default=200)
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    pid = a.pid or get_pid()
    if not pid:
        print("取不到游戏 pid")
        return 1
    print(f"pid={pid}  主技能=act1 {8 + a.btn}")

    print(f"\n[1] 差分扫描，取前 {a.top} 个候选…")
    cand, raw = scan(pid, "act1 %d" % (8 + a.btn), a.top)
    if not cand:
        print(raw[-1500:])
        return 1
    addrs = [c["addr"] for c in cand]
    print(f"  候选 {len(addrs)} 个")

    press_at = [float(x) * 1000.0 for x in a.press_at.split(",")]
    rounds = int(a.watch_secs * 1000 / a.interval)
    print(f"\n[2] 后台 watch {a.watch_secs:.0f}s，在 {a.press_at} 秒处按键")
    p = watch_bg(pid, addrs, rounds, a.interval)
    t_start = time.time()

    def driver():
        for pt in press_at:
            wait = pt / 1000.0 - (time.time() - t_start)
            if wait > 0:
                time.sleep(wait)
            press(8 + a.btn)

    th = threading.Thread(target=driver, daemon=True)
    th.start()

    out, _ = p.communicate(timeout=a.watch_secs + 40)
    text = out.decode("utf-8", "replace")
    r = json_first(text)
    if not r:
        print("  watch 无结果")
        print(text[-1500:])
        return 1

    rows = r["watch"]
    print(f"  采到 {len(rows)} 帧")

    print("\n[3] 按键相关性打分")
    ranked = score(rows, addrs, press_at)
    for d in ranked[:10]:
        tag = "★" if d["cover"] >= 1.0 and d["outside"] < 1.0 else " "
        print(f"  {tag} {d['addr']}  覆盖 {d['hits']}/{len(press_at)}  "
              f"窗口内涨 {d['inside']:6.2f}  窗口外涨 {d['outside']:6.2f}  "
              f"值域 [{d['vmin']:.2f}, {d['vmax']:.2f}]")

    hits = [d for d in ranked if d["cover"] >= 1.0 and d["outside"] < 1.0]
    print(f"\n结论：{len(hits)} 个地址完全跟按键对齐")
    if hits:
        for i, d in enumerate(hits[:6]):
            k = addrs.index(d["addr"])
            seq = [row["v"][k] for row in rows]
            print(f"  {d['addr']}: " + " ".join(f"{v:5.2f}" for v in seq[:34]))
        path = a.out or os.path.join(HERE, "..", "models", "mem_cd.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        prev = {}
        if os.path.exists(path):
            try:
                prev = json.load(open(path, encoding="utf-8"))
            except Exception:
                prev = {}
        prev[str(a.btn)] = [d["addr"] for d in hits[:6]]
        json.dump(prev, open(path, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        print(f"\n写入 {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
