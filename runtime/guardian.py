#!/usr/bin/env python
"""
guardian.py —— 常驻守护进程：崩溃自愈 + 数据源自愈

为什么要有它：
    游戏在本机（雷电 + houdini ARM→x86 转译）平均 30~80 分钟崩一次，且 pid 一变
    所有绝对地址全废。人工重登 + 重建 4 项数据源要 5~10 分钟，训练期间根本来不及。

架构（关键约束：设备侧 nrtread 的 accept 是串行的，同一时刻只服务一条连接）：
    守护进程 **不自己开 nrtread 连接**，而是：
      1. 刷 `/api/state` 读面板状态（纯 HTTP，零占用）
      2. 发现异常 → `GET /api/yield?secs=N` 让面板释放连接
      3. 跑 `fixpanel.py --hp --orb --pos` 子进程修复
      4. `GET /api/resume` 让面板重新接管
    这样两者永不抢连接。

它在修什么：
    A. 进程没了 / pid 变了  → 重启 daemon → arena.ensure(soft) 回训练场 → fixpanel 重建
    B. 进程活着但数据源坏   → fixpanel 单项修
    C. 进程活着但卡在首页   → arena.ensure(soft=True)
    D. 面板挂了             → 重启面板
    E. nrtread/nrtact 死了  → 重启 daemon

用法：
    py -u guardian.py                 # 前台跑（Ctrl-C 退出）
    py -u guardian.py --once          # 只做一轮自检，不循环
    py -u guardian.py --no-repair     # 只监控不修
    start-guardian.cmd                # 后台常驻（无窗口）

状态：
    models/guardian.json    实时心跳
    models/crash_log.json   崩溃历史
    .cap/guardian.log       日志
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODELS = os.path.join(ROOT, "models")
CAP = os.path.join(ROOT, ".cap")
os.makedirs(MODELS, exist_ok=True)
os.makedirs(CAP, exist_ok=True)

sys.path.insert(0, HERE)
import relaunch as R                      # noqa: E402
import arena                              # noqa: E402

ADB = arena.ADB
SERIAL = arena.SERIAL
PKG = "com.tencent.KiHan"
DASH_PORT = int(os.environ.get("NRT_DASH_PORT", "8770"))
DASH = "http://127.0.0.1:%d" % DASH_PORT

PID_POLL = float(os.environ.get("NRT_GUARD_PIDPOLL", "4.0"))
STATE_POLL = float(os.environ.get("NRT_GUARD_STATEPOLL", "6.0"))
REPAIR_COOLDOWN = float(os.environ.get("NRT_GUARD_COOLDOWN", "70"))
YIELD_SECS = int(os.environ.get("NRT_GUARD_YIELD", "300"))

GUARD_JSON = os.path.join(MODELS, "guardian.json")
CRASH_JSON = os.path.join(MODELS, "crash_log.json")
LOG = os.path.join(CAP, "guardian.log")

# ---------------------------------------------------------------- houdini 崩溃升级
# 2026-11-04 定性（见 docs/CRASH_ROOTCAUSE.md）：
#   崩溃不是读内存导致的，是 ARM→x86 转译层在 libtersafe.so（腾讯反作弊）里
#   解引用空指针；x86 侧栈固定是 je_free/je_large_dalloc → libtcb.so → houdini
#   JIT 区。游戏 uptime 会从 1600s 掉到 60s 再掉到 0s —— 转译缓存被污染的典型
#   节奏。清 /data/misc/temp + 重启模拟器能重置。
LDCONSOLE = os.environ.get("NRT_LDCONSOLE", r"D:/leidian/LDPlayer14/ldconsole.exe")
LD_INDEX = int(os.environ.get("NRT_LD_INDEX", "0"))
HOUDINI_CACHE = ("/data/misc/temp/lib64", "/data/misc/temp/lib")
CRASH_WINDOW = float(os.environ.get("NRT_GUARD_CRASHWIN", "1500"))   # 25 分钟窗口
CRASH_BURST = int(os.environ.get("NRT_GUARD_BURST", "3"))            # 窗口内崩 3 次升级
EMU_COOLDOWN = float(os.environ.get("NRT_GUARD_EMUCOOL", "900"))     # 15 分钟最多重启一次

_loglock = threading.Lock()


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with _loglock:
        try:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def _rotate_log(max_lines=4000):
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        if len(lines) > max_lines:
            with open(LOG, "w", encoding="utf-8") as f:
                f.writelines(lines[-max_lines // 2:])
    except Exception:
        pass


# ---------------------------------------------------------------- 设备侧
def pidof():
    """当前游戏 pid（0 = 没起来）"""
    try:
        out = R.sh("pidof %s" % PKG).stdout.strip()
        return int(out.split()[0]) if out else 0
    except Exception:
        return 0


def _daemon_pid(name):
    try:
        out = R.su("pidof -x %s" % name).stdout.strip()
        return int(out.split()[0]) if out else 0
    except Exception:
        return 0


def daemons_alive():
    return _daemon_pid("nrtread") > 0 and _daemon_pid("nrtact") > 0


def restart_daemons(p):
    """重启 nrtact / nrtread 并重建三个 forward。返回是否成功。"""
    log("[guard] 重启 daemon → pid %s" % p)
    try:
        R.su("chmod 755 /data/local/tmp/nrtact /data/local/tmp/nrtread")
        R.su("pkill -x nrtact; pkill -x nrtread; sleep 0.5")
        R.su("setsid /data/local/tmp/nrtact --tcp 9701 </dev/null "
             ">/data/local/tmp/act.log 2>&1 &")
        R.su("setsid /data/local/tmp/nrtread --tcp 9703 --pid %d </dev/null "
             ">/data/local/tmp/read.log 2>&1 &" % p)
        time.sleep(1.4)
        for port in ("9701", "9703", "9702"):
            subprocess.run([ADB, "-s", SERIAL, "forward",
                            "tcp:%s" % port, "tcp:%s" % port], capture_output=True)
        time.sleep(0.5)
        return daemons_alive()
    except Exception as e:
        log("[guard] 重启 daemon 失败: %r" % (e,))
        return False


def launcher_present():
    """游戏是否在前台（掉到桌面时拉回来）"""
    try:
        f = R.focus()
        return PKG in f
    except Exception:
        return False


def refocus():
    log("[guard] 拉回前台")
    try:
        R.su("am start -n %s/%s.MainActivity" % (PKG, PKG))
        time.sleep(2.0)
    except Exception:
        pass


# ---------------------------------------------------------------- 面板 HTTP
def _get(path, timeout=4.0):
    try:
        with urllib.request.urlopen(DASH + path, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:
        return None


def dash_state(timeout=4.0):
    txt = _get("/api/state", timeout)
    if not txt:
        return None
    try:
        return json.loads(txt)
    except Exception:
        return None


def dash_alive():
    return dash_state(2.5) is not None


def dash_yield(secs=YIELD_SECS):
    return _get("/api/yield?secs=%d" % secs, 5.0) is not None


def dash_resume():
    return _get("/api/resume", 4.0) is not None


def start_dashboard():
    """把面板拉起来（独立进程，写到 .cap/dash.log）"""
    log("[guard] 启动面板 :%d" % DASH_PORT)
    try:
        creation = 0x00000008 if os.name == "nt" else 0   # DETACHED_PROCESS
        with open(os.path.join(CAP, "dash.log"), "ab") as out:
            subprocess.Popen(
                [sys.executable, "-u", os.path.join(HERE, "dashboard.py"),
                 "--port", str(DASH_PORT), "--hz", "20"],
                cwd=HERE, stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                creationflags=creation, close_fds=True)
    except Exception as e:
        log("[guard] 启动面板失败: %r" % (e,))
        return False
    for _ in range(20):
        time.sleep(0.5)
        if dash_alive():
            return True
    return False


# ---------------------------------------------------------------- 修复
def run_fixpanel(want=("hp", "orb", "pos"), timeout=600):
    """跑 fixpanel 子进程修数据源。调用方必须已经 dash_yield()。"""
    args = [sys.executable, "-u", os.path.join(HERE, "fixpanel.py")]
    for w in want:
        args.append("--" + w)
    log("[guard] fixpanel %s …" % ",".join(want))
    t0 = time.time()
    try:
        p = subprocess.run(args, cwd=HERE, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        tail = [ln for ln in (p.stdout or "").strip().splitlines()
                if ln.startswith("[fix] 结果") or "OK" in ln or "FAIL" in ln]
        for ln in tail[-4:]:
            log("        " + ln.strip())
        log("[guard] fixpanel 结束 %.1fs rc=%s" % (time.time() - t0, p.returncode))
        return p.returncode == 0
    except subprocess.TimeoutExpired:
        log("[guard] fixpanel 超时 %.0fs" % (time.time() - t0))
        return False
    except Exception as e:
        log("[guard] fixpanel 异常 %r" % (e,))
        return False


def check_state(st):
    """从面板 state 判断哪几项坏了。返回要修的列表。"""
    if not st:
        return []
    # 面板主动让位（idle / yield）时各项都是 null，那不是坏了，是它把连接
    # 交给别人了。以前不判这一条，守护进程会把「null」当成坏了，于是每轮都
    # 去修一遍，反而和面板抢连接。
    if st.get("idle") or (st.get("yield") or 0) > 0:
        return []
    bad = []
    if not st.get("pos_ok"):
        bad.append("pos")
    hs, ho = st.get("hp_self"), st.get("hp_opp")
    if hs is None or ho is None or (hs == 0 and ho == 0):
        bad.append("hp")
    if st.get("orbs_self") is None:
        bad.append("orb")
    return bad


# ---------------------------------------------------------------- 崩溃记录
def load_json(p, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(p, obj):
    tmp = p + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except Exception:
        pass


def note_crash(old_pid, new_pid, reason):
    hist = load_json(CRASH_JSON, {"events": []})
    ev = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "old": old_pid,
          "new": new_pid, "reason": reason}
    hist["events"].append(ev)
    hist["events"] = hist["events"][-200:]
    save_json(CRASH_JSON, hist)
    log("[guard] ★ 记录崩溃 #%d: pid %s → %s (%s)"
        % (len(hist["events"]), old_pid, new_pid, reason))


def crash_burst(window=CRASH_WINDOW):
    """最近 window 秒内的崩溃次数（读 crash_log.json 的时间戳）"""
    hist = load_json(CRASH_JSON, {"events": []})
    cut = time.time() - window
    n = 0
    for ev in hist.get("events", []):
        try:
            t = time.mktime(time.strptime(ev["t"], "%Y-%m-%d %H:%M:%S"))
        except Exception:
            continue
        if t >= cut:
            n += 1
    return n


def clear_houdini_cache():
    """清 ARM→x86 转译缓存。转译产物损坏是崩溃的直接来源。"""
    for d in HOUDINI_CACHE:
        try:
            R.su("rm -rf %s/*" % d)
        except Exception as e:
            log("[guard] 清 %s 失败 %r" % (d, e))
    left = (R.su("ls /data/misc/temp/lib64 2>/dev/null | wc -l").stdout or "").strip()
    log("[guard] houdini 缓存已清（残留条目 %s）" % (left or "?"))


def restart_emulator(wait_boot=180):
    """重启 LDPlayer 实例。返回新 pid（失败 0）。"""
    if not os.path.exists(LDCONSOLE):
        log("[guard] 找不到 ldconsole.exe: %s" % LDCONSOLE)
        return 0
    log("[guard] ★ 重启模拟器（%s quit/launch index=%d）" % (LDCONSOLE, LD_INDEX))
    try:
        subprocess.run([LDCONSOLE, "quit", "--index", str(LD_INDEX)],
                       capture_output=True, timeout=120)
        time.sleep(8)
        subprocess.run([LDCONSOLE, "launch", "--index", str(LD_INDEX)],
                       capture_output=True, timeout=120)
    except Exception as e:
        log("[guard] ldconsole 调用失败 %r" % (e,))
        return 0

    # 等开机
    t0 = time.time()
    while time.time() - t0 < wait_boot:
        v = (R.sh("getprop sys.boot_completed").stdout or "").strip()
        if v == "1":
            break
        time.sleep(5)
    log("[guard] 开机完成用时 %.0fs" % (time.time() - t0))
    time.sleep(10)

    # 清一次缓存（重启后是空的，保险）
    clear_houdini_cache()
    R.su("am start -n %s/%s.MainActivity" % (PKG, PKG))
    for _ in range(24):
        time.sleep(10)
        p = pidof()
        if p:
            log("[guard] 模拟器重启后游戏 pid=%s" % p)
            return p
    return 0


# ---------------------------------------------------------------- 主循环
class Guardian:
    def __init__(self, repair=True, run_dash=True):
        self.repair = repair
        self.run_dash = run_dash
        self.pid = 0
        self.started = time.time()
        self.last_repair = 0.0
        self.last_emu = 0.0
        self.repairs = 0
        self.crashes = 0
        self.emu_restarts = 0
        self.fixes = {"pos": 0, "hp": 0, "orb": 0}
        self.fail_streak = {"pos": 0, "hp": 0, "orb": 0}
        self.state = "init"
        self.last_note = ""

    def beat(self, extra=None):
        rec = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "t": round(time.time() - self.started, 1),
            "pid": self.pid,
            "state": self.state,
            "crashes": self.crashes,
            "repairs": self.repairs,
            "emu_restarts": self.emu_restarts,
            "burst": crash_burst(),
            "fail_streak": self.fail_streak,
            "fixes": self.fixes,
            "dashboard": dash_alive() if extra != "skip" else None,
            "note": self.last_note,
        }
        save_json(GUARD_JSON, rec)
        return rec

    # -------------------------------------------------- 单轮
    def tick(self):
        p = pidof()

        # —— A. pid 变了 / 没了 ——
        if p != self.pid:
            reason = "died" if p == 0 else ("restart" if self.pid else "first")
            if self.pid and p != self.pid:
                self.crashes += 1
                note_crash(self.pid, p, reason)
            self.pid = p
            self.state = "pid:" + reason
            self.last_note = "%s -> %s" % (reason, p)

            if not self.repair:
                self.beat()
                return

            self.recover(reason)
            self.beat()
            return

        # —— 游戏没起来 ——
        if p == 0:
            self.state = "down"
            if self.repair and time.time() - self.last_repair > REPAIR_COOLDOWN:
                self.last_repair = time.time()
                log("[guard] 游戏不在，尝试 arena.ensure(full) …")
                self.last_note = "arena full relaunch"
                try:
                    np_ = arena.ensure(soft=False, verbose=True)
                    if np_:
                        self.pid = np_
                        restart_daemons(np_)
                        self.pid_repaired(np_, "full relaunch")
                        # **必须重建数据源**（2026-11-04 修）：新进程里所有绝对地址
                        # 全部作废，旧版这里直接 return，面板会一直显示 -12345 却
                        # 因为 pos_ok 没校验而看不出来。
                        self.do_repair(["hp", "orb", "pos"], force=True)
                        self.state = "recovered"
                except Exception as e:
                    log("[guard] arena.ensure 异常 %r" % (e,))
            self.beat()
            return

        # —— B. 前台丢失 ——
        if not launcher_present():
            self.state = "background"
            if self.repair:
                refocus()
            self.beat()
            return

        # —— C. daemon 死了 ——
        if not daemons_alive():
            self.state = "daemon-down"
            if self.repair:
                restart_daemons(p)
                self.last_note = "daemons restarted"
                # daemon 重启后连接全断，面板必须重连
                time.sleep(0.5)
            self.beat()
            return

        # —— D. 面板死了 ——
        if self.run_dash and not dash_alive():
            self.state = "dash-down"
            if self.repair:
                start_dashboard()
                self.last_note = "dashboard restarted"
            self.beat()
            return

        # —— E. 数据源坏了 ——
        st = dash_state()
        bad = check_state(st)
        if bad:
            self.state = "bad:" + ",".join(bad)
            # 同一项连续修不好就退避：pos 目前定位算法还没跑通，每 70 s 重试一次
            # 等于每分钟白烧 40 s + 反复走路干扰画面。指数退避到 1 小时封顶。
            streak = max(self.fail_streak.get(w, 0) for w in bad)
            wait = REPAIR_COOLDOWN * (2 ** min(streak, 6))
            wait = min(wait, 3600.0)
            if self.repair and time.time() - self.last_repair > wait:
                self.last_repair = time.time()
                self.do_repair(bad)
            self.beat()
            return

        self.state = "ok"
        self.last_note = ""
        self.beat()

    def pid_repaired(self, p, why):
        log("[guard] pid %s 就位（%s）" % (p, why))
        self.last_note = why

    def recover(self, reason):
        """pid 变了之后的完整恢复链"""
        p = self.pid
        log("[guard] 恢复流程开始（%s, pid=%s）" % (reason, p))

        # —— 升级判定：短时间内反复崩 = houdini 转译缓存污染 ——
        # 只重登游戏是没用的：缓存里坏掉的翻译产物还在，下一次跑到同一段代码
        # 就再崩（实测 uptime 1600s→136s→0s）。必须清缓存并重启模拟器。
        burst = crash_burst()
        if (burst >= CRASH_BURST
                and time.time() - self.last_emu > EMU_COOLDOWN):
            log("[guard] ★ %d 分钟内崩了 %d 次 → 清 houdini 缓存 + 重启模拟器"
                % (int(CRASH_WINDOW / 60), burst))
            self.last_emu = time.time()
            np_ = restart_emulator()
            if np_:
                self.emu_restarts += 1
                self.pid = np_
                self.pid_repaired(np_, "emulator restarted")
                restart_daemons(np_)
                try:
                    arena.ensure(soft=True, verbose=True)
                except Exception as e:
                    log("[guard] arena.ensure(soft) 异常 %r" % (e,))
                self.do_repair(["hp", "orb", "pos"], force=True)
                if self.run_dash and not dash_alive():
                    start_dashboard()
                return
            log("[guard] 模拟器重启失败，退回普通重登")

        if p == 0:
            # 进程没了：走完整重登
            log("[guard] 进程不存在 → arena.ensure(full)")
            try:
                np_ = arena.ensure(soft=False, verbose=True)
            except Exception as e:
                log("[guard] arena.ensure 异常 %r" % (e,))
                np_ = 0
            if np_:
                self.pid = np_
                self.pid_repaired(np_, "full relaunch")
            else:
                log("[guard] 重登失败，等下一轮")
                return
        else:
            # 进程换了（崩溃后系统/我们重启的）：daemon + 软导航
            restart_daemons(p)
            if not launcher_present():
                refocus()
            try:
                arena.ensure(soft=True, verbose=True)
            except Exception as e:
                log("[guard] arena.ensure(soft) 异常 %r" % (e,))

        # 数据源整体重建（地址全废）
        self.do_repair(["hp", "orb", "pos"], force=True)

        # 面板重启（它持有旧 pid 的 state）
        if self.run_dash:
            if not dash_alive():
                start_dashboard()

    def do_repair(self, want, force=False):
        if not self.dash_alive_safe():
            pass
        log("[guard] 修复 %s" % ",".join(want))
        yielded = dash_yield()
        if yielded:
            time.sleep(1.0)          # 让面板真把连接放掉
        ok = run_fixpanel(tuple(want))
        self.repairs += 1
        for w in want:
            self.fixes[w] = self.fixes.get(w, 0) + 1
        # 成功后清零退避计数，失败则 +1（tick 里按 streak 指数退避）
        if ok:
            for w in want:
                self.fail_streak[w] = 0
        else:
            for w in want:
                self.fail_streak[w] = self.fail_streak.get(w, 0) + 1
        if yielded:
            dash_resume()
        # 坐标地址变了，面板进程里 pos_live 的模块级常量还是旧的 → 必须重启面板
        # 才会重新 _bootstrap()。hp/orb 每次读都查 json，不用重启。
        if ok and "pos" in want and self.run_dash:
            self.restart_dash()
        self.last_note = "repair %s -> %s" % (",".join(want), "ok" if ok else "fail")
        return ok

    def restart_dash(self):
        """杀掉旧面板再拉起（地址变更后必须重来一遍 bootstrap）。"""
        log("[guard] 重启面板（地址已变，需重新 bootstrap）")
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process -Filter \"name='python.exe'\" | "
                 "Where-Object { $_.CommandLine -like '*dashboard*' } | "
                 "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                capture_output=True, timeout=25)
        except Exception as e:
            log("[guard] 杀面板异常 %r" % (e,))
        time.sleep(1.5)
        start_dashboard()

    def dash_alive_safe(self):
        try:
            return dash_alive()
        except Exception:
            return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="只跑一轮")
    ap.add_argument("--no-repair", action="store_true", help="只监控不修")
    ap.add_argument("--no-dash", action="store_true", help="不管面板")
    ap.add_argument("--stat", action="store_true", help="打印当前心跳后退出")
    a = ap.parse_args()

    if a.stat:
        print(json.dumps(load_json(GUARD_JSON, {}), ensure_ascii=False, indent=1))
        return 0

    _rotate_log()
    log("=" * 60)
    log("[guard] 启动  pid_poll=%.1fs state_poll=%.1fs cooldown=%.0fs repair=%s"
        % (PID_POLL, STATE_POLL, REPAIR_COOLDOWN, not a.no_repair))

    g = Guardian(repair=not a.no_repair, run_dash=not a.no_dash)
    g.pid = pidof()
    log("[guard] 初始 pid=%s daemons=%s dash=%s"
        % (g.pid, daemons_alive(), dash_alive()))
    if g.pid == 0 and not a.no_repair:
        log("[guard] 游戏未运行，交给恢复链")

    if a.once:
        g.tick()
        print(json.dumps(load_json(GUARD_JSON, {}), ensure_ascii=False, indent=1))
        return 0

    last_state = 0.0
    try:
        while True:
            now = time.time()
            need = (now - last_state) >= STATE_POLL
            # pid 每轮必查（便宜），状态项限速
            if need:
                last_state = now
                g.tick()
            else:
                p = pidof()
                if p != g.pid:
                    g.tick()
            time.sleep(PID_POLL)
    except KeyboardInterrupt:
        log("[guard] 手动停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
