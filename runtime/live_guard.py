# -*- coding: utf-8 -*-
"""live_guard —— 「读游戏内存」的统一预算闸与过程年龄闸（2026-12-14 18:1x）

为什么要有这个模块
==================
2026-12-14 10:04 游戏侧 TP（libzyte.so）更新后，判据变严，今天量出来的实测
互相矛盾（DEAD_ENDS AW5 原表，pid 均为当日真机）：

| 实验                                   | opens | 读量     | 用时   | 结果 |
|----------------------------------------|-------|----------|--------|------|
| 31 opens（>=16MB 段各一个长 dd）        |  31   | 1673 MB  | ~5 s   | 活   |
| 300 opens 每段读 1 页                   | 300   |  1.2 MB  | 1.25 s | 死   |
| 16 opens 合并 1024 MB 块                |  16   | 1289 MB  | 30 s   | 活   |
| 48 opens 合并 384 MB 块                 |  48   |  255 MB  | 4.5 s  | 死   |
| grep_fd 全量原始段（open=1）            |   1   | 2686 MB  | 37 s   | 活   |
| grep_fd 分 6 档、档间 12 s              |   6   |  223 MB  | 40 s   | **死**（进程 uptime 176 s）|
| 心跳 1 open + 6x4KB @10Hz x300s         | 2384  | 24 KB/拍 | 300 s  | 活   |
| 只轮询 pid/focus，不读内存              |   0   |    0     | 300 s  | 活   |

单看 opens 不成立，单看字节也不成立。唯一能把上表全部解释通的模型是：

    risk ≈ f(短窗口内读事件数, 短窗口内字节数) x g(进程已运行时长)

最后两行是决定性对照：同样是 40 s / 223 MB，**新起的进程（uptime 176 s）死了，
跑了几十分钟的进程活了 5 分钟**。所以本模块做两件事：

1. **过程年龄闸**：进程 uptime < COOL_S 时，一律不碰 /proc/PID/mem（读 event 都不开）。
   这直接覆盖「冷启动后立刻采集 → 秒崩」和「崩了自动重启 → 新进程又秒崩」的死循环。
2. **预算账本**：把「每轮 / 每窗口 / 每天」的字节与 open 数记账，超预算就拒绝，
   并把账本落盘到 models/live_budget.json —— 崩了以后能知道「死之前一共读了多少」。

判据口径（判死别搞错，DEAD_ENDS AW6）
=====================================
* `dumpsys activity exit-info` 里 reason=5 (APP CRASH(NATIVE)) status=11 才是真崩；
  reason=10 subreason=21 是 relanuch 自己的 am force-stop；
  subreason=22 是 remove task。
* /data/tombstones 里 26 KB 那批 Cmdline: grep 是我自己的 grep 崩的，不是游戏。

对外 API
========
    proc_age(pid)                -> float 秒 | None
    may_read(pid, mb, kind)      -> (bool, why)
    note_read(pid, mb, opens, kind)
    alive(pid)                   -> dict(pid=, focus=, died=, reason=, ...)   (20 s 缓存)
    snapshot()                   -> 当前账本
    log_path()                   -> 账本文件路径
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import mem_dd as MD

# ---------------------------------------------------------------- 阈值
# 过程年龄闸：< COOL_S 秒的新进程不读内存。1800 = 30 min。
#   依据：死的那次 uptime 176 s；活的那几次 uptime 都在 10 min 以上。
#   取值刻意保守 —— 采集晚 30 min 开始，比崩一次（要 relaunch 3 min + 掉线）便宜。
COOL_S = float(os.environ.get("NRT_COOL_S", "1800"))

# tick 类（每拍几十 KB 的小读）单独一个更松的冷却闸。
#   依据：.tmp/_hzo.py 10 Hz x 300 s = 2384 拍 / 2384 opens 全程存活；
#   而全量扫描在新进程上 40 s / 223 MB 就死（AW5）。两类风险量级差 20 倍，
#   共用 1800 s 的闸会把「真实对局刚开局」这段最值钱的时间整个屏蔽掉 —— 那等于
#   为了防崩把采集关死。所以 tick 只挡「进程刚起 60 s 内」，避免开机瞬间抢内存。
COOL_TICK_S = float(os.environ.get("NRT_COOL_TICK_S", "60"))

# 单轮（一次 find_tier / 一次全量 grep_fd）字节上限
RUN_MB = float(os.environ.get("NRT_RUN_MB", "160"))

# 滑动窗口（默认 900 s）内的字节上限与 open 上限
WIN_S = float(os.environ.get("NRT_WIN_S", "900"))
WIN_MB = float(os.environ.get("NRT_WIN_MB", "260"))
WIN_OPENS = int(os.environ.get("NRT_WIN_OPENS", "60"))

# 实时采集（每拍小读）单独一档：每拍 ~24 KB，10 Hz 5 分钟也就 7 MB，但记账要看得到
TICK_MB = float(os.environ.get("NRT_TICK_MB", "80"))       # 窗口内 tick 类总字节上限
TICK_OPENS = int(os.environ.get("NRT_TICK_OPENS", "40000"))  # 窗口内 tick 类 open 上限

# 全天（按 pid 累计，不按日切）总字节上限：超过就明显是在虐待游戏了
DAY_MB = float(os.environ.get("NRT_DAY_MB", "1500"))

BUD = os.path.join(os.path.dirname(HERE), "models", "live_budget.json")

_L = {"pid": 0, "t0": 0.0, "win": [], "run_mb": 0.0, "tot_mb": 0.0,
      "tot_opens": 0, "blocked": 0, "last_save": 0.0}


def log_path():
    return BUD


def _load():
    try:
        with open(BUD, "r", encoding="utf-8") as f:
            d = json.load(f)
        if int(d.get("pid") or 0) == _cur():
            _L.update({"pid": d["pid"], "t0": float(d.get("t0") or 0),
                       "tot_mb": float(d.get("tot_mb") or 0),
                       "tot_opens": int(d.get("tot_opens") or 0),
                       "blocked": int(d.get("blocked") or 0)})
            _L["win"] = [[float(a), float(b), int(c)] for a, b, c in (d.get("win") or [])]
    except Exception:
        pass


def _save(force=False):
    now = time.time()
    if not force and (now - float(_L.get("last_save") or 0)) < 5.0:
        return
    _L["last_save"] = now
    try:
        os.makedirs(os.path.dirname(BUD), exist_ok=True)
        tmp = BUD + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"pid": _L["pid"], "t0": _L["t0"], "tot_mb": round(_L["tot_mb"], 2),
                       "tot_opens": _L["tot_opens"], "blocked": _L["blocked"],
                       "saved": now, "win": _L["win"][-200:]}, f, ensure_ascii=False)
        os.replace(tmp, BUD)
    except Exception:
        pass


def _cur():
    try:
        return int(MD.cur_pid() or 0)
    except Exception:
        return 0


def _reset(pid):
    _L.update({"pid": int(pid), "t0": time.time(), "win": [], "run_mb": 0.0,
               "tot_mb": 0.0, "tot_opens": 0, "blocked": 0})


_AGE = {"pid": 0, "t": 0.0, "v": None}


def proc_age(pid=None, max_age=15.0):
    """进程已运行多少秒（读 /proc/<pid>/stat 的 starttime，不碰 /proc/pid/mem）。

    ★ 15 s 缓存：tick() 每拍（10 Hz）都要问一次，一次 adb 往返 40 ms 太重。
      进程年龄本身变化极慢，15 s 粒度足够（闸门是 1800 s 量级）。
    """
    pid = int(pid or _cur() or 0)
    if not pid:
        return None
    now = time.time()
    if _AGE["pid"] == pid and (now - _AGE["t"]) < max_age and _AGE["v"] is not None:
        return float(_AGE["v"]) + (now - _AGE["t"])
    try:
        o = MD.sh_bytes("cat /proc/%d/stat; echo SEP; cat /proc/uptime" % pid, to=8)
        txt = o.decode("utf-8", "replace")
        txt = txt.replace("\r", "")
        stat, up = txt.split("SEP")[0].strip(), txt.split("SEP")[-1].strip()
        # comm 里可能带空格/括号，从最后一个 ')' 之后切
        tail = stat[stat.rindex(")") + 2:].split()
        starttime = float(tail[19])          # field 22
        # CLK_TCK 在 Android 上恒 100（已实测 getconf CLK_TCK = 100）
        started = starttime / 100.0
        now_up = float(up.split()[0])
        v = max(0.0, now_up - started)
        _AGE["pid"], _AGE["t"], _AGE["v"] = pid, now, v
        return v
    except Exception:
        return None


def _win_prune(now):
    cut = now - WIN_S
    _L["win"] = [w for w in _L["win"] if w[0] >= cut]


def _win_sum(kind=None):
    if kind == "tick":
        xs = [w for w in _L["win"] if w[1] == 1]
    elif kind == "scan":
        xs = [w for w in _L["win"] if w[1] == 0]
    else:
        xs = _L["win"]
    return sum(w[2] for w in xs), sum(w[3] for w in xs) if xs and len(xs[0]) > 3 else 0


def may_read(pid=None, mb=0.0, kind="scan", count=True):
    """能不能现在读 /proc/<pid>/mem。返回 (ok, why)。why 为空表示放行。

    count=False：只做探测、不累加 blocked 计数（给 10 Hz 的采集主循环用 ——
    否则冷却期一过，blocked 每秒涨 10 次，账本里全是噪声）。
    """
    pid = int(pid or _cur() or 0)
    if not pid:
        return False, "no-pid"
    if _L["pid"] != pid:
        _reset(pid)
        _load()
    now = time.time()
    _win_prune(now)
    age = proc_age(pid)
    def _no(why, save=False):
        if count:
            _L["blocked"] += 1
            if save:
                _save()
        return False, why

    cool = COOL_TICK_S if kind == "tick" else COOL_S
    if age is not None and age < cool:
        return _no("cool-down(进程只跑了 %.0f s，闸门 %.0f s)" % (age, cool), save=True)
    if kind == "scan":
        if mb > RUN_MB + 0.5:
            return _no("run-budget(本轮 %.1f MB > %.1f MB)" % (mb, RUN_MB))
        wmb, wop = _win_sum("scan")[:2]
        if wmb + mb > WIN_MB:
            return _no("window-budget(窗口已 %.1f MB，再加 %.1f 超 %.1f)" % (wmb, mb, WIN_MB), save=True)
        if wop + 20 > WIN_OPENS:
            return _no("window-opens(窗口已 %d opens)" % wop, save=True)
    elif kind == "tick":
        wmb = sum(w[2] for w in _L["win"] if w[1] == 1)
        if wmb + mb > TICK_MB:
            return _no("tick-budget(窗口已 %.1f MB > %.1f)" % (wmb, TICK_MB))
    # kind 其它值（"wait"）= 只查冷却与总量，不查窗口预算
    # tick 类小读是正常采集（10 Hz 连续读几个 MB/分钟），不参与「累计虐待」总闸；
    # 否则跑 ~12 h 累计 20 GB 后闸门会把采集器永久挡死（2026-12-15 22:49 实测 pid 2021
    # tot_mb=19999/20000，probe 全部失败、CD 面板无数据）。tick 的速率由窗口 TICK_MB 管。
    if kind != "tick" and _L["tot_mb"] + mb > DAY_MB:
        return _no("total-budget(该 pid 累计 %.0f MB > %.0f)" % (_L["tot_mb"], DAY_MB), save=True)
    return True, ""


def note_read(pid=None, mb=0.0, opens=1, kind="scan"):
    """记一笔账。kind: scan=全量扫描 / tick=实时采集的小读。"""
    pid = int(pid or _cur() or 0)
    if _L["pid"] != pid:
        _reset(pid)
    now = time.time()
    _L["win"].append([round(now, 1), 0 if kind == "scan" else 1, round(float(mb), 3), int(opens)])
    _L["tot_mb"] += float(mb)
    _L["tot_opens"] += int(opens)
    _save()


def snapshot():
    _win_prune(time.time())
    smb, sop = sum(w[2] for w in _L["win"] if w[1] == 0), sum(w[3] for w in _L["win"] if w[1] == 0)
    tmb = sum(w[2] for w in _L["win"] if w[1] == 1)
    return {"pid": _L["pid"], "age_s": proc_age(_L["pid"]) if _L["pid"] else None,
            "win_scan_mb": round(smb, 1), "win_scan_opens": sop, "win_tick_mb": round(tmb, 1),
            "tot_mb": round(_L["tot_mb"], 1), "tot_opens": _L["tot_opens"],
            "blocked": _L["blocked"], "run_mb": round(_L["run_mb"], 1),
            "limits": {"cool_s": COOL_S, "cool_tick_s": COOL_TICK_S,
                       "run_mb": RUN_MB, "win_s": WIN_S,
                       "win_mb": WIN_MB, "win_opens": WIN_OPENS,
                       "tick_mb": TICK_MB, "day_mb": DAY_MB}}


_A = {"t": 0.0, "v": None}


def alive(pid=None, max_age=20.0):
    """判活：pidof + mCurrentFocus + exit-info 的 reason（不读 /proc/pid/mem）。"""
    now = time.time()
    if _A["v"] is not None and (now - _A["t"]) < max_age:
        return _A["v"]
    pid = int(pid or _cur() or 0)
    out = {"pid": pid, "cur": 0, "focus": "", "died": False, "reason": "", "t": now}
    try:
        o = MD.sh_bytes("pidof com.tencent.KiHan; dumpsys window | grep -m1 mCurrentFocus", to=10)
        txt = o.decode("utf-8", "replace")
        lines = [x.strip() for x in txt.splitlines() if x.strip()]
        for ln in lines:
            if ln.isdigit():
                out["cur"] = int(ln)
            elif "mCurrentFocus" in ln:
                out["focus"] = ln
    except Exception:
        pass
    if out["cur"] == 0:
        out["died"] = True
        try:
            o = MD.sh_bytes(
                "dumpsys activity exit-info com.tencent.KiHan | grep -A3 ApplicationExitInfo | head -20",
                to=15)
            txt = o.decode("utf-8", "replace")
            for ln in txt.splitlines():
                if "reason=" in ln:
                    out["reason"] = ln.strip()[:160]
                    break
        except Exception:
            pass
    _A["t"], _A["v"] = now, out
    return out


def main():
    """命令行自检：py -u live_guard.py [pid]"""
    pid = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    if not pid:
        pid = _cur()
    print("adb  :", MD.ADB, MD.SERIAL)
    print("pid  :", pid)
    print("age  :", proc_age(pid), "s  (闸门 %.0f s)" % COOL_S)
    print("may  :", may_read(pid, 100.0, "scan"))
    print("alive:", alive(pid, max_age=0))
    print("snap :", json.dumps(snapshot(), ensure_ascii=False))
    print("budget file:", BUD)


if __name__ == "__main__":
    main()
