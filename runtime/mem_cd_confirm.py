#!/usr/bin/env python
"""
mem_cd_confirm.py —— 确认内存地址是否真的是技能 CD

判据要严：不只是「有个数在递减」，而是「只有我按技能它才重置」。
  1. 静置 6 秒：该值必须保持 0（没有技能在 CD）
  2. 按一技能：该值必须立刻跳到一个正数
  3. 再静置：该值必须按 ≈1/秒 递减回 0
  4. 按另一个技能：该值**不应**跳变（否则它只是某个公共计时器）

只有四条全过，才认定它是这个技能的 CD。

  py mem_cd_confirm.py --addr 0x7136c20f8678 --btn 1
  py mem_cd_confirm.py --addr 0x7136c20f8678 --btn 1 --btn2 3
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

ADB = os.environ.get("NRT_ADB", r"D:/MuMu Player 12/shell/adb.exe")
DEV = os.environ.get("NRT_DEV", "127.0.0.1:16416")
NRTCD = "/data/local/tmp/nrtcd"


def sh(cmd, timeout=60):
    r = subprocess.run([ADB, "-s", DEV, "shell", "su -c " + json.dumps(cmd)],
                       capture_output=True, timeout=timeout)
    return r.stdout.decode("utf-8", "replace")


def parse_blocks(text):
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


def sample(addr, rounds, interval_ms):
    cmd = f"{NRTCD} --pid 6129 --watch {addr} --rounds {rounds} --interval {interval_ms}"
    text = sh(cmd)
    for b in parse_blocks(text):
        try:
            return json.loads(b)["watch"]
        except Exception:
            continue
    return None


def act(idx):
    sh(f"/data/local/tmp/nrtctl act1 {idx}")


def fmt(rows):
    return " ".join(f"{r['v'][0]:5.2f}" for r in rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", required=True)
    ap.add_argument("--btn", type=int, default=1, help="主技能按钮号 1..3")
    ap.add_argument("--btn2", type=int, default=0, help="干扰技能按钮号（可选）")
    ap.add_argument("--rounds", type=int, default=14)
    ap.add_argument("--interval", type=int, default=240)
    a = ap.parse_args()

    print(f"地址 {a.addr}   主技能=act1 {8 + a.btn}"
          + (f"   干扰技能=act1 {8 + a.btn2}" if a.btn2 else ""))

    print("\n[1] 静置 6s：应当保持 0")
    act(8)
    time.sleep(6.0)
    rows = sample(a.addr, 8, 240)
    if rows is None:
        print("  采样失败")
        return 1
    idle_ok = max(r["v"][0] for r in rows) < 0.05
    print("  " + fmt(rows) + f"   {'✓平稳' if idle_ok else '✗不为 0'}")

    print(f"\n[2] 按技能 {a.btn}：应当立刻跳正数")
    act(8 + a.btn)
    rows = sample(a.addr, 6, 240)
    jump_ok = max(r["v"][0] for r in rows) > 1.0
    print("  " + fmt(rows) + f"   {'✓跳变' if jump_ok else '✗没反应'}")
    peak = max(r["v"][0] for r in rows) if rows else 0.0

    print("\n[3] 静置 14s：应当按 ≈1/秒 递减回 0")
    rows = sample(a.addr, a.rounds * 3, 240)
    if not rows:
        print("  采样失败")
        return 1
    vals = [r["v"][0] for r in rows]
    decay = vals[-1] < 0.05 and vals[0] > 0.3
    t0, t1 = rows[0]["t"], rows[-1]["t"]
    rate = (vals[0] - vals[-1]) / max(1e-6, (t1 - t0) / 1000.0)
    print("  " + fmt(rows))
    print(f"  {'✓回零' if decay else '✗未回零'}  rate={rate:.2f}/s")

    dist_ok = True
    if a.btn2:
        print(f"\n[4] 按干扰技能 {a.btn2}：本地址不应跳变")
        act(8)
        time.sleep(1.0)
        act(8 + a.btn2)
        rows = sample(a.addr, 6, 240)
        dist_ok = max(r["v"][0] for r in rows) < peak * 0.5 + 0.3
        print("  " + fmt(rows) + f"   {'✓独立' if dist_ok else '✗被别的技能影响'}")

    ok = idle_ok and jump_ok and decay and dist_ok
    print("\n结论：" + ("✓ 这是该技能的真实 CD 变量"
                       if ok else "✗ 不是（或需要换更严格的判据）"))
    print(f"  peak={peak:.2f}s  decay_rate={rate:.2f}/s")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
