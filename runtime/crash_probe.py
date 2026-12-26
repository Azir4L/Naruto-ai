#!/usr/bin/env python
"""crash_probe.py —— 分段隔离「谁在把游戏搞崩」。

现状：logcat crash buffer 里两次崩溃的栈完全一样 ——
    #00 je_large_dalloc+29  libc.so
    #01 je_free+1967        libc.so
    #02 libtcb.so                       ← 腾讯的保护组件
    #03 <anonymous:40006014b000>
signal 11 SEGV_MAPERR, fault addr 0x0（空指针 free）。

要分清是「我们读内存读崩的」「uinput 注入崩的」还是「游戏自己崩的」，
只能分段做对照。本脚本按阶段跑，每个阶段持续 T 秒，每 5 秒记一次
pid / 前台 / crash buffer 行数，最后给出「哪一段开始产生新的崩溃」。

用法：
    py crash_probe.py --phase idle   --secs 120
    py crash_probe.py --phase move   --secs 120
    py crash_probe.py --phase read   --secs 120
    py crash_probe.py --phase scan   --secs 120
    py crash_probe.py --all
"""
import os
import sys
import time
import json
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ADB = os.environ.get("NRT_ADB", "D:/leidian/LDPlayer14/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "emulator-5554")
OUT = os.path.join(HERE, "..", ".cap", "crash_probe.jsonl")


def sh(cmd, timeout=20):
    import subprocess
    try:
        r = subprocess.run([ADB, "-s", SERIAL, "shell", cmd],
                           capture_output=True, text=True, timeout=timeout)
        return r.stdout or ""
    except Exception:
        return ""


def su(cmd, timeout=25):
    return sh("su -c '%s'" % cmd.replace("'", "'\\''"), timeout=timeout)


def pid():
    s = sh("pidof com.tencent.KiHan").strip()
    try:
        return int(s.split()[0])
    except Exception:
        return 0


def focus():
    s = sh("dumpsys window | grep mCurrentFocus").strip()
    return s.split("u0 ")[-1].strip() if "u0 " in s else s


def crash_count():
    """只统计 **游戏自己** 的崩溃。

    踩过的坑：`logcat -b crash` 里也会混进 grep / toybox 之类小进程的 SIGSEGV，
    直接数 `Fatal signal` 会把它们算进去（实测 22:11:26 那条就是 grep 崩的）。
    这里按 `Cmdline: com.tencent.KiHan` 的 DEBUG 块来数。
    """
    out = su("logcat -d -b crash 2>&1")
    n = 0
    for line in out.splitlines():
        if "Cmdline: com.tencent.KiHan" in line:
            n += 1
    return n


def last_game_crash():
    out = su("logcat -d -b crash 2>&1")
    lines = out.splitlines()
    for i in range(len(lines) - 1, -1, -1):
        if "Cmdline: com.tencent.KiHan" in lines[i]:
            blk = lines[max(0, i - 14): i + 14]
            return "\n".join(l.split("F DEBUG :", 1)[-1].strip() for l in blk)
    return ""


def tick(tag, secs, action=None):
    """每 5 秒采样一次；action() 在每个采样间隙被调用。"""
    rows = []
    t0 = time.time()
    n0 = crash_count()
    i = 0
    while time.time() - t0 < secs:
        if action:
            try:
                action(i)
            except Exception as e:
                rows.append({"t": round(time.time() - t0, 1), "err": str(e)[:80]})
        i += 1
        p = pid()
        f = focus()
        rows.append({"t": round(time.time() - t0, 1), "pid": p,
                     "alive": bool(p and "KiHan" in f), "focus": f[:60]})
        time.sleep(5)
    n1 = crash_count()
    return {"tag": tag, "secs": secs, "new_crashes": n1 - n0, "rows": rows}


def phase_idle(i):
    pass


def phase_move(i):
    """只发 uinput 方向，不读任何内存。"""
    from nrtnet import ActClient
    try:
        act = ActClient()
        act.send("move %d" % (i % 8))
        time.sleep(0.6)
        act.send("release")
    except Exception:
        pass


def phase_read(i):
    """只做轻量内存读（血量两个 int32），不做大范围扫描。"""
    import nrt_state as S
    try:
        S.read(validate=False, with_orbs=False)
    except Exception:
        pass


def phase_scan(i):
    """重活：读一段 32 MB 匿名 rw。"""
    import nrt_state as S
    import relaunch as R
    try:
        p = S._pid_int()
        if not p:
            return
        rd = S.reader()
        txt = R.su("cat /proc/%d/maps" % p).stdout or ""
        for line in txt.splitlines():
            parts = line.split()
            if len(parts) < 2 or "rw" not in parts[1][:2]:
                continue
            lo, hi = [int(x, 16) for x in parts[0].split("-")]
            if (hi - lo) >= 32 * 1024 * 1024:
                rd.read_block(lo, 32 * 1024 * 1024)
                break
    except Exception:
        pass


PHASES = {"idle": phase_idle, "move": phase_move,
          "read": phase_read, "scan": phase_scan}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="idle", choices=list(PHASES))
    ap.add_argument("--secs", type=int, default=120)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    todo = [("idle", 120), ("move", 120), ("read", 120), ("scan", 120)] if a.all \
        else [(a.phase, a.secs)]

    print("[probe] 起始 pid=%s focus=%s crashes=%d"
          % (pid(), focus()[:50], crash_count()))
    results = []
    with open(OUT, "a", encoding="utf-8") as f:
        for tag, secs in todo:
            r = tick(tag, secs, PHASES[tag])
            results.append(r)
            for row in r["rows"]:
                f.write(json.dumps(dict(phase=tag, **row), ensure_ascii=False) + "\n")
            print("[probe] %-6s 新增崩溃 %d  pid序列 %s"
                  % (tag, r["new_crashes"],
                     [x.get("pid") for x in r["rows"] if "pid" in x]))
            if r["new_crashes"]:
                print("[probe] ↑ 这一段开始产生崩溃")
                break
    print("[probe] 明细写入 %s" % OUT)


if __name__ == "__main__":
    main()
