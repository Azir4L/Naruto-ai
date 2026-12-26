#!/usr/bin/env python
"""用 nrtunity 的 Transform 扫描 + 差分找「我」和「敌人」的世界坐标。

原理（这是这个游戏唯一还站得住的路线）：
  Unity/il2cpp 里每个 GameObject 的 Transform 是连续存放的：
      Quaternion m_LocalRotation (4 float) + Vector3 m_LocalPosition (3)
      + Vector3 m_LocalScale (3) = 10 个 float
  判据：|q|≈1、scale≈1、|pos|<2000。
  全进程只有 ~6 万个这种窗口（扫描 1.2 s），比盲扫 float 少了三个数量级。

  然后用「动一下」做差分：只有真正跟着角色移动的 Transform 会变。

流程：
  1. 复位 → 静置，跑一次 --diff（gap 期间不动作）当**噪声地板**
  2. 复位 → 跑一次 --diff，gap 期间注入 E 方向移动 0.8 s
  3. 噪声地板里出现的地址全部剔除，剩下的就是「移动时会动」的 Transform
  4. 再对这些做「复位 → 传敌人」测试，区分 self / opp

用法：py pos_unity.py [--rounds 3]
"""
import os
import sys
import time
import json
import subprocess
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

ADB = os.environ.get("NRT_ADB", "D:/leidian/LDPlayer14/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "emulator-5554")
BIN = "/data/local/tmp/nrtunity"


def sh(cmd, timeout=120):
    p = subprocess.run([ADB, "-s", SERIAL, "shell", cmd],
                       capture_output=True, text=True, timeout=timeout)
    return p.stdout


def diff(pid, gap_ms=2500, min_d=0.5, max_d=400):
    """跑一次 --diff；返回 (hits, [ {addr,a,b,d} ])。"""
    cmd = "su -c '%s --pid %d --diff --gap-ms %d --min-d %.2f --max-d %.1f --limit 2000'" % (
        BIN, pid, gap_ms, min_d, max_d)
    p = subprocess.Popen([ADB, "-s", SERIAL, "shell", cmd],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    line = p.stdout.readline()
    if not line.startswith("READY"):
        # 有些版本先打日志；继续读
        for _ in range(5):
            line = p.stdout.readline()
            if line.startswith("READY"):
                break
    # 此刻 nrtunity 正在 gap 里睡，正是注入动作的窗口
    yield p


def run_diff(pid, during, gap_ms=2500, min_d=0.5, max_d=400):
    cmd = "su -c '%s --pid %d --diff --gap-ms %d --min-d %.2f --max-d %.1f --limit 3000'" % (
        BIN, pid, gap_ms, min_d, max_d)
    p = subprocess.Popen([ADB, "-s", SERIAL, "shell", cmd],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    ready = False
    while True:
        line = p.stdout.readline()
        if not line:
            break
        if line.startswith("READY"):
            ready = True
            break
    if not ready:
        out, err = p.communicate(timeout=180)
        raise SystemExit("nrtunity 没进入 diff 窗口: %s" % (err or out)[:300])

    during()          # ← 在 gap 里注动作

    out, err = p.communicate(timeout=180)
    res = None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith('{"moved"'):
            try:
                res = json.loads(line)
            except Exception:
                pass
    if res is None:
        raise SystemExit("diff 没有输出 JSON: %s" % (out or err)[:300])
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gap-ms", type=int, default=2500)
    ap.add_argument("--min-d", type=float, default=0.5)
    ap.add_argument("--max-d", type=float, default=400.0)
    args = ap.parse_args()

    pid = S._pid_int()
    act = ActClient()
    print("pid %d\n" % pid)

    def reset():
        R.tap(1024, 88)
        time.sleep(1.6)

    # ---------- 1. 噪声地板 ----------
    reset()
    r0 = run_diff(pid, lambda: time.sleep(args.gap_ms / 1000.0), args.gap_ms, args.min_d, args.max_d)
    noise = set(x["addr"] for x in r0["moved"])
    print("[地板] 静置 %d ms：hits=%d  候选=%d" % (args.gap_ms, r0["hits"], r0["a"]))

    # ---------- 2. 移动差分 ----------
    def moveE():
        act.send("act1 2")
        time.sleep(0.85)
        act.send("act1 8")
        time.sleep(max(0.0, args.gap_ms / 1000.0 - 1.0))

    reset()
    r1 = run_diff(pid, moveE, args.gap_ms, args.min_d, args.max_d)
    moved = r1["moved"]
    print("[移动] hits=%d  候选=%d" % (r1["hits"], r1["a"]))

    keep = [x for x in moved if x["addr"] not in noise]
    print("\n=== 剔除噪声后：%d 个（噪声里占了 %d 个）===" % (len(keep), len(moved) - len(keep)))

    # 按位移量降序
    keep.sort(key=lambda x: -x["d"])
    for x in keep[:40]:
        print("  %s  d=%8.3f   %s -> %s" % (x["addr"], x["d"],
                                            [round(v, 2) for v in x["a"]],
                                            [round(v, 2) for v in x["b"]]))

    # ---------- 3. 传敌人差分（区分 self / opp） ----------
    if keep:
        def tele():
            P.summon_enemy()
            time.sleep(max(0.0, args.gap_ms / 1000.0 - 1.2))

        reset()
        r2 = run_diff(pid, tele, args.gap_ms, args.min_d, args.max_d)
        tele_set = set(x["addr"] for x in r2["moved"] if x["addr"] not in noise)
        print("\n=== 传敌人后仍动的地址：%d 个 ===" % len(tele_set))
        print("   两者都动（很可能是 self 或相机）: %d" % len(tele_set & set(x["addr"] for x in keep)))
        for x in keep[:40]:
            tag = "传敌人也动" if x["addr"] in tele_set else "只在我移动时动"
            print("   %s  d=%7.3f  %s" % (x["addr"], x["d"], tag))

        with open(os.path.join(HERE, "..", "models", "pos_unity.json"), "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "noise": sorted(noise), "move": keep,
                       "teleport": sorted(tele_set)}, f, ensure_ascii=False, indent=1)
        print("\n已存 models/pos_unity.json")


if __name__ == "__main__":
    main()
