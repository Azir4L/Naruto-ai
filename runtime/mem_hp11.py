"""验证 mem_hp10 捞到的 4 个候选是否真的跟血量走。

判据（缺一不可）：
  1. 打斗中随血量下降
  2. 停手后保持不变（木桩不回血，已经实测过）
  3. 点复位后立刻回到 1.0

只有同时满足这三条，才能接进 nrt_obs.py 替换视觉血量。
"""
import subprocess, time, os, sys, json

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")

CAND = ["0x7893f12a0f50", "0x7893f12a0f54", "0x78944af5ad18", "0x7894700d1f44"]


def sh(cmd, timeout=300):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def pid():
    out = sh("su -c 'pidof com.tencent.KiHan'").stdout.strip()
    return out.split()[0] if out else None


def itap(x, y):
    sh("input tap %d %d" % (x, y), timeout=20)


def watch(p, rounds=24, interval=400):
    """前台跑完 watch，返回 [(t, [v...]), ...]。"""
    lst = ",".join(CAND)
    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --watch %s "
           "--rounds %d --interval %d'" % (p, lst, rounds, interval))
    out = sh(cmd, timeout=300).stdout
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if "v" in d:
            rows.append((d.get("t"), d["v"]))
    return rows


def show(tag, rows):
    if not rows:
        print(tag, "无数据")
        return
    print(tag, "n=%d" % len(rows))
    for t, v in rows[:: max(1, len(rows) // 6)]:
        print("   ", "  ".join("%.4f" % x for x in v))


def main():
    p = pid()
    print("pid", p, flush=True)

    # --- 1. 静态基线 ---
    rows = watch(p, rounds=5, interval=300)
    show("A 静态", rows)

    # --- 2. 打斗中（后台 watch + 主线程连打）---
    lst = ",".join(CAND)
    proc = subprocess.Popen(
        [ADB, "-s", S, "shell",
         "su -c '/data/local/tmp/nrthunt --pid %s --watch %s --rounds 26 --interval 400'"
         % (p, lst)],
        stdout=subprocess.PIPE, text=True)
    time.sleep(0.8)
    for i in range(22):
        itap(2340, 1200)
        time.sleep(0.16)
    out = proc.communicate(timeout=120)[0]
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
                if "v" in d:
                    rows.append((d.get("t"), d["v"]))
            except Exception:
                pass
    show("B 打斗中", rows)

    # --- 3. 复位后 ---
    for x in (700, 620, 560):
        itap(x, 52)
        time.sleep(0.3)
    time.sleep(1.0)
    rows = watch(p, rounds=6, interval=300)
    show("C 复位后", rows)


if __name__ == "__main__":
    main()
