"""mem_hp3.py —— 血量定位：用「血条视觉比例」当锚点做两段值域扫描。

流程（Cheat Engine 的经典两步法，但锚点来自截图而不是猜测）：
  1. 截图 → 量出血条比例 h0（例如 hp_opp = 0.8922）
  2. 全内存搜 float ∈ [h0-eps, h0+eps]，得到第一级候选
  3. 攻击对手，让它掉血
  4. 截图 → 量出 h1；只保留「值落在 [h1-eps, h1+eps] 且确实下降了」的地址
  5. 反复 3-4 两轮，"没变的"和"变错方向的"全部淘汰

关键点：**锚点必须来自画面**。之前用 3105960 满血常数失败，是因为
血量在内存里不是那个整数（那是 UI 显示的取整值或 .so 常量池）。

用法：
  py mem_hp3.py --pid 22963 --rounds 3
  py mem_hp3.py --pid 22963 --watch ADDR1,ADDR2
"""
import argparse
import json
import os
import re
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import hp_bar  # noqa: E402

ADB = os.environ.get("NRT_ADB", "D:/MuMu Player 12/shell/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "127.0.0.1:16416")
BIN = "/data/local/tmp/hp3.bin"
CACHE = os.path.join(HERE, "..", "models", "mem_hp.json")
SHOT = os.path.join(HERE, "..", ".cap", "_hp3.png")


def adb(*args, timeout=240):
    p = subprocess.run([ADB, "-s", SERIAL] + list(args), capture_output=True,
                       text=True, timeout=timeout, errors="replace")
    return p.returncode, p.stdout, p.stderr


def su(cmd, timeout=360):
    return adb("shell", "su -c '%s'" % cmd.replace("'", "'\"'\"'"), timeout=timeout)


def pid_of():
    rc, out, _ = su("pidof com.tencent.KiHan")
    m = re.search(r"\d+", out or "")
    return int(m.group(0)) if m else None


def shot():
    """截一张图并量出血条比例。"""
    rc, _, _ = adb("exec-out", "screencap", "-p", timeout=90)
    # exec-out 输出是二进制，capture_output + text 会破坏它 → 改用重定向
    out = subprocess.run([ADB, "-s", SERIAL, "exec-out", "screencap", "-p"],
                         capture_output=True, timeout=90).stdout
    with open(SHOT, "wb") as f:
        f.write(out)
    return hp_bar.measure(SHOT)


def nrtctl(msg):
    return su('/data/local/tmp/nrtctl "%s"' % msg)


def blocks(text):
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def scan_range(pid, lo, hi, eps):
    """扫 float ∈ [lo-eps, hi+eps]，返回地址列表（从 bin 的地址表读）。"""
    vlo = int(round((lo - eps) * 1e6))
    vhi = int(round((hi + eps) * 1e6))
    rc, out, err = su("/data/local/tmp/nrthunt --pid %d --drop --gap-ms 1 "
                      "--dmin 0 --dmax 0 --vlo %d --vhi %d --all-rw "
                      "--throttle-ms 2 --chunk-mb 4" % (pid, vlo, vhi))
    text = (out or "") + (err or "")
    n = 0
    for b in blocks(text):
        if "hits" in b:
            n = b["hits"]
            break
    return n, text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--eps", type=float, default=0.006)
    ap.add_argument("--watch", default=None)
    args = ap.parse_args()

    pid = args.pid or pid_of()
    if not pid:
        print("找不到游戏进程")
        return 1

    if args.watch:
        rc, out, err = su("/data/local/tmp/nrthunt --pid %d --watch %s "
                          "--rounds 10 --interval 600" % (pid, args.watch))
        print(out)
        return 0

    for r in range(args.rounds):
        m = shot()
        print("[round %d] 血条 hp_self=%.4f hp_opp=%.4f" % (r, m["hp_self"], m["hp_opp"]))
        if r == 0:
            continue
        # 打一套
        nrtctl("act1 2")
        time.sleep(1.0)
        for a in (9, 9, 10, 9, 17, 9, 9, 12):
            nrtctl("act1 %d" % a)
            time.sleep(0.3)
        time.sleep(1.2)
        m2 = shot()
        print("[round %d] 攻击后 hp_self=%.4f hp_opp=%.4f  (Δhp_opp=%+.4f)"
              % (r, m2["hp_self"], m2["hp_opp"], m2["hp_opp"] - m["hp_opp"]))

    return 0


if __name__ == "__main__":
    sys.exit(main())
