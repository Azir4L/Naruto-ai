# -*- coding: utf-8 -*-
"""设备读内存的安全护栏（防游戏被 TP 杀掉）。

═════════════════════════════════════════════════════════════════════════
为什么需要它
═════════════════════════════════════════════════════════════════════════
2026-11-16 一天之内游戏崩了两次，两次都是我们自己在连续大块读
`/proc/<pid>/mem` 之后。logcat 的铁证（`adb logcat -b events -d`）：

    11-16 13:16:10.047 am_proc_died: [0,2497,com.tencent.KiHan,0,2]

    F/libc(2497): Fatal signal 11 (SIGSEGV), code 1 (SEGV_MAPERR),
                  fault addr 0x4000206a5980 in tid 13910 (Thread-81), pid 2497
    Process uptime: 1308s
    #00-#02 /system/vendor/lib64/libhoudini.so
    #03     /data/misc/temp/lib64/x86_64/libzyte.so
    #04     libhoudini.so

崩在 `libzyte.so`（腾讯的 native 保护层）里，不是在游戏业务代码里。

═════════════════════════════════════════════════════════════════════════
实测出来的安全/危险边界（本机 雷电 9 / x86_64 / 1.80.80.8）
═════════════════════════════════════════════════════════════════════════
    操作                                  读量        耗时      结果
    prog/locate2.py（sig9 形态指纹）      2180 MB    80.8 s    ✔ 跑过 3 次全成功
    prog/probe_hp_loose.py                小          2 s       ✔
    nrt_state.read() 的 orb 定位           ~130 MB    46 s      ✔
    addr_live.ensure() 全量扫+反查        1299 MB    87 s       ✘ 崩（2497）
    ui_component.locate()                 2622 MB    22 s       ✘ 崩（2497）
    ui_component.locate()                 2622 MB    53 s       ✘ 崩
    .tmp/uc_diag2.py 扫 pm 候选           1007 MB    ~50 s      ✘ 崩

★ 结论：**总读量不是唯一因素，读的是哪一段才是**。
  - `locate2.py` 读的是 rw 段的**连续小分块**（每块 8 MB，走 nrtread `B` 协议
    的 256 KB 上限切片），2180 MB 也能跑完；
  - 崩的三次都触到了**大段的整块读**（`process_vm_readv` / `toybox dd` 一次
    拉几十 MB），libzyte 对这种访问形态敏感。

所以本模块的护栏不是「简单总量闸」，而是三条：
  1. **单次块上限** `MAX_CHUNK`（默认 8 MB）——超过就拒；
  2. **单次调用累计上限** `MAX_CALL`（默认 640 MB）——超过就拒，
     由 `assert_safe()` 的同一次调用计数器累计判定（见 `begin_call()`）；
  3. **窗口速率** `WIN_S / WIN_MAX`（默认 120 s / 1500 MB）——超了**直接拒**；
  另加两条现场检查：调用前 `game_alive()`（三态：True/False/None=adb 探测失败），
  调用后 `check(pid)`（先查 events buffer 的新增崩溃，再比 pid）。

═════════════════════════════════════════════════════════════════════════
用法
═════════════════════════════════════════════════════════════════════════
    import devguard as G

    G.assert_safe(8 << 20, why="locate2 chunk")   # 单块读之前
    ...读...
    G.spend(8 << 20)                              # 读之后记账
    G.check(pid)                                  # 一段扫完检查游戏还在不在

或在整段扫描前后包一层（★ 注意 allow_big）：

    # 小于 512 MB 的扫描：默认 allow_big=False，直接可用
    with G.guarded(pid, est_mb=200, why="locate_small"):
        ...扫描...

    # ≥ 512 MB 的大扫：**必须显式写 allow_big=True**，否则 __enter__ 抛 Unsafe
    with G.guarded(pid, est_mb=900, why="orb_mem.locate", allow_big=True):
        ...扫描...

★ 2026-11-16 语义变更（code-audit D3/D4）：`allow_big` 默认值由 True 改成
False。旧行为是「est_mb 超预算不会中止，只打印警告并记录」，于是唯一的接线段
（`orb_mem.locate` 的 900 MB）拿到默认 True 后，那道 `est_mb >= 512` 的硬闸
**永不触发**。现在：≥ 512 MB 的大扫必须由调用方把 `allow_big=True` 写出来
（这是一个显式的「我知道这是大扫」决定），并且窗口累计超 `WIN_MAX` 时
`__enter__` 直接抛 `Unsafe`，不再 sleep 8 s 后照读。
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATE = os.path.join(ROOT, "models", "devguard.json")

# ★ 2026-11-17 MuMu 迁移：原来写死 LDPlayer14 + emulator-5554，在 MuMu 上
#   adb 能启动但序列号指向一台不存在的设备 ⇒ _sh() 全部返回 ok=False ⇒
#   game_alive() 变 None ⇒ orb_mem._scan_allowed() 拿到 (False, "游戏不在（pid 0）")
#   ⇒ 奥义点扫描被永久闸死、理由文案还是错的。改走统一解析（env 仍最高优先）。
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from adb_path import find_adb, find_serial  # noqa: E402

ADB = find_adb()
SERIAL = find_serial()
PKG = "com.tencent.KiHan"

MB = 1024 * 1024

# ── 预算（本机实测标定，见模块 docstring 的表） ───────────────────────────
MAX_CHUNK = 8 * MB          # 单次读块上限
MAX_CALL = 640 * MB         # 单次受控调用上限（超过请自己分批）
WIN_S = 120.0               # 速率窗口
WIN_MAX = 1500 * MB         # 窗口内累计上限
COOLDOWN_S = 8.0            # 触到 WIN_MAX 后的建议静默时长（只用于文案）
BIG_MB = 512.0              # 「大扫」门槛：est_mb >= 此值必须显式 allow_big=True


class Unsafe(Exception):
    """读量超预算 / 游戏已崩 —— 调用方必须停下，不要重试。"""


# ── 状态（跨进程持久化：monitor / hb_live / 各脚本共享同一份账本） ────────
def _load():
    try:
        with open(STATE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            return {"win": [], "total": 0, "calls": 0}
        d.setdefault("win", [])
        d.setdefault("total", 0)
        d.setdefault("calls", 0)
        return d
    except Exception:
        return {"win": [], "total": 0, "calls": 0}


def _save(d):
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        tmp = STATE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, STATE)
    except Exception:
        pass


def _now():
    return time.time()


def _prune(d, t=None):
    t = t or _now()
    d["win"] = [x for x in d["win"] if t - float(x[0]) <= WIN_S]
    return d


# ── 记账 ──────────────────────────────────────────────────────────────────
def spend(nbytes, why=""):
    """记一笔读量。返回窗口内累计字节数。"""
    n = int(nbytes)
    d = _prune(_load())
    d["win"].append([round(_now(), 3), n])
    d["total"] = int(d.get("total", 0)) + n
    d["calls"] = int(d.get("calls", 0)) + 1
    d["last_why"] = why
    _save(d)
    return sum(int(x[1]) for x in d["win"])


def win_used():
    d = _prune(_load())
    return sum(int(x[1]) for x in d["win"])


def since_last_scan(scan_mb_floor=BIG_MB):
    """距离上一次「大扫」过去了多少秒。None = 从没扫过（或只扫过小量）。

    ★ code-audit D5：旧版形参 `scan_mb_floor` 在函数体里一次都没用，
      签名在骗调用方；而 mark_big() 那边另有一处硬编码 512。现在两处统一到
      `BIG_MB`，形参真的参与判定：上次大扫的 est_mb 小于门槛 ⇒ 视为没扫过。
    """
    d = _load()
    last = d.get("last_big") or 0
    if not last:
        return None
    if float(d.get("last_big_mb") or 0.0) < float(scan_mb_floor):
        return None
    return max(0.0, _now() - float(last))


def mark_big(est_mb, why=""):
    d = _load()
    d["last_big"] = round(_now(), 3)
    d["last_big_mb"] = float(est_mb)
    d["last_big_why"] = why
    _save(d)


def reset():
    _save({"win": [], "total": 0, "calls": 0})


# ── 现场检查 ──────────────────────────────────────────────────────────────
def _sh(cmd, timeout=20):
    """跑一条 shell 命令，返回 (ok, text)。

    ★ code-audit D6：旧版是 `except Exception: return ""`，于是 adb 起不来
      （服务端崩溃、设备掉线、adb.exe 路径错）与「命令成功但没有输出」返回
      同一个空串，下游 game_pid() 判 0 ⇒ game_alive() False ⇒ assert_safe()
      抛「游戏进程不在」，把基础设施故障误报成游戏状态。现在把「探测是否
      成功」和「探测结果是什么」分开返回，由调用方决定怎么降级。
    """
    try:
        r = subprocess.run([ADB, "-s", SERIAL, "shell", cmd],
                           capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        if os.environ.get("LD_GUARD_DEBUG", ""):
            print("[guard] adb 探测失败 %r（%s）" % (e, cmd), flush=True)
        return False, ""
    if r.returncode != 0:
        if os.environ.get("LD_GUARD_DEBUG", ""):
            print("[guard] adb 返回码 %s（%s）：%s"
                  % (r.returncode, cmd, (r.stderr or "").strip()[:200]), flush=True)
        return False, (r.stdout or "").strip()
    return True, (r.stdout or "").strip()


def _game_pid_ex():
    """(ok, pid)。ok=False ⇒ 无法探测（adb 故障），pid 无意义。"""
    ok, out = _sh("pidof %s" % PKG)
    if not ok:
        return False, 0
    if not out:
        return True, 0          # 探测成功、进程确实不在
    for tok in out.split():
        try:
            return True, int(tok)
        except Exception:
            continue
    return False, 0             # 输出无法解析，等同探测失败


def game_pid():
    """游戏 pid；0 = 不在或探测失败（要区分请用 _game_pid_ex / game_alive）。"""
    return _game_pid_ex()[1]


def game_alive():
    """三态：True=在跑 / False=确认不在 / None=无法探测（adb 故障）。

    ★ code-audit D6：旧版 `return game_pid() > 0` 只有两态，把 adb 故障折叠成
      「游戏没跑」。调用方必须显式处理 None（拿不准时按「不许读」处理）。
    """
    ok, pid = _game_pid_ex()
    if not ok:
        return None
    return pid > 0


def crashed_since(pid, minutes=15):
    """events buffer 里这个 pid 的崩溃/死亡记录。返回 [(ts, tag, line)]。"""
    try:
        r = subprocess.run([ADB, "-s", SERIAL, "logcat", "-b", "events", "-d",
                            "-t", "%d" % max(200, int(minutes * 60 * 3))],
                           capture_output=True, text=True, timeout=40)
        text = r.stdout or ""
    except Exception:
        return []
    hits = []
    needle = ",%d," % int(pid)
    for line in text.splitlines():
        if "am_crash" in line or "am_proc_died" in line or "am_anr" in line:
            if needle in line:
                ts = line.strip().split()[0] if line.strip() else ""
                tag = ("am_crash" if "am_crash" in line
                       else "am_anr" if "am_anr" in line else "am_proc_died")
                hits.append((ts, tag, line.strip()))
    return hits


def verdict(pid=None):
    """一行体检结论：{"alive","probe_ok","pid","win_mb","crashes"}。

    ★ `alive` 是三态：True / False / None（None = adb 探测失败，无法判断）。
      旧版是 `bool(p)`，adb 故障时 pid=0 ⇒ alive=False，与「游戏确实没跑」
      不可区分。消费方（orb_mem._scan_allowed）用 `if not v.get("alive")`
      拒绝，None 同样被拒 —— fail-closed 方向不变。
    """
    if pid:
        probe_ok, p = True, int(pid)
    else:
        probe_ok, p = _game_pid_ex()
    if not probe_ok:
        alive = None
    else:
        alive = p > 0
    return {
        "alive": alive,
        "probe_ok": probe_ok,
        "pid": p,
        "win_mb": round(win_used() / MB, 1),
        "since_last_scan_s": (None if since_last_scan() is None
                              else round(since_last_scan(), 1)),
        "crashes": crashed_since(p) if p else [],
    }


# ── 闸门 ──────────────────────────────────────────────────────────────────
# 「单次调用」累加器：同一段扫描里的多次 assert_safe 累加，超过 MAX_CALL 就拒。
# 旧版只有一个 `if n > MAX_CALL`，而 MAX_CALL(640 MB) > MAX_CHUNK(8 MB)，
# 那个分支数学上不可达（code-audit D2）。现在改成真正的累计判定。
_CALL = {"t0": 0.0, "used": 0, "why": "", "cap": MAX_CALL}
CALL_IDLE_S = 120.0         # 距上次 assert_safe 超过这么久就视为新的一次调用


def begin_call(why="", cap=None):
    """显式开始一次「受控调用」，重置单调用累加器。

    cap=None 或 cap<=0 ⇒ 用 MAX_CALL；guarded() 进场时传的是「本次预估总量」
    （est_mb），因此块级 assert_safe 累加超过这次声明就会拒。
    """
    c = int(cap) if cap else 0
    _CALL.update({"t0": _now(), "used": 0, "why": why,
                  "cap": c if c > 0 else MAX_CALL})
    return why


def call_used():
    """当前这次调用已累计的字节数（超过 CALL_IDLE_S 闲置则视为 0）。"""
    if not _CALL["t0"] or _now() - _CALL["t0"] > CALL_IDLE_S:
        return 0
    return int(_CALL["used"])


def assert_safe(nbytes, why=""):
    """单块/单调用前的准入检查。超限抛 Unsafe。

    ★ code-audit D2：第二条阈值原来拿同一个 `n` 和 MAX_CALL 比，而
      MAX_CALL(640 MB) > MAX_CHUNK(8 MB)，永远被上一条拦下 —— 死代码。
      现在改成**累计**：同一段扫描里连续调用会累加，累计超 MAX_CALL 才拒，
      因此「一次 900 MB 的扫描分 113 个 8 MB 块」会在第 80 块被拦。
    ★ 每次调用会刷新 _CALL.t0（CALL_IDLE_S 内的调用算同一次）。
    """
    n = int(nbytes)
    if n > MAX_CHUNK:
        raise Unsafe("单块 %d B > MAX_CHUNK %d B（%s）—— 拆成 8 MB 以下再读"
                     % (n, MAX_CHUNK, why))
    if _CALL["t0"] and _now() - _CALL["t0"] <= CALL_IDLE_S:
        acc = int(_CALL["used"]) + n
        _CALL["used"] = acc
        _CALL["why"] = why or _CALL["why"]
    else:
        acc = n
        _CALL.update({"t0": _now(), "used": n, "why": why})
    cap = int(_CALL.get("cap") or MAX_CALL)
    if acc > cap:
        raise Unsafe("单调用累计 %d B > 上限 %d B（%s）—— 分批或先 reset()"
                     % (acc, cap, why))
    used = win_used()
    if used + n > WIN_MAX:
        raise Unsafe("窗口内已读 %.0f MB + 本次 %.0f MB > %d MB（%s）"
                     "—— 等 %.0f s 或重启读进程"
                     % (used / MB, n / MB, WIN_MAX // MB, why, COOLDOWN_S))
    alive = game_alive()
    if alive is None:
        raise Unsafe("无法确认游戏状态（adb 探测失败，%s）—— 先修 adb 再读" % why)
    if not alive:
        raise Unsafe("游戏进程不在（%s）—— 先重启游戏再读" % why)


def assert_scan(est_mb, why="", allow_big=False):
    """**整段扫描**前的准入：大扫授权 → 窗口 → 游戏存活。超限抛 Unsafe。

    与 assert_safe() 的分工（★ 旧版没有这个区分，导致「想接线也没法接」）：
      * assert_safe(nbytes)  —— 「单块」准入，含 `n <= MAX_CHUNK(8 MB)`；
        给逐块自己读的调用方用。
      * assert_scan(est_mb)  —— 「整段」准入，不检查单块（整段本来就不该
        和 8 MB 比）。给 guarded() 与 orb_mem.locate 这种「声明总量、
        内部按自己的块大小切」的调用方用。
    历史事实：orb_locate.py:37 `CHUNK_MB = 24`，块就是 24 MB > MAX_CHUNK，
    所以把整段总量塞进 assert_safe() 会被「单块过大」误拒 —— 那不是一个
    闸，是一个 bug。两者的边界在这里写清楚。
    """
    mb = float(est_mb)
    if mb >= BIG_MB and not allow_big:
        raise Unsafe("大扫被禁（%s，%.0f MB ≥ %.0f MB）—— 若确属受控大扫，"
                     "请显式传 allow_big=True" % (why, mb, BIG_MB))
    used = win_used()
    if used + mb * MB > WIN_MAX:
        raise Unsafe("窗口内已读 %.0f MB + 本次预估 %.0f MB > %d MB（%s）"
                     "—— 等 %.0f s 或重启读进程"
                     % (used / MB, mb, WIN_MAX // MB, why, COOLDOWN_S))
    alive = game_alive()
    if alive is None:
        raise Unsafe("无法确认游戏状态（adb 探测失败，%s）—— 先修 adb 再读" % why)
    if not alive:
        raise Unsafe("游戏进程不在（%s）—— 先重启游戏再读" % why)
    return True


def _crash_sig(hits):
    """把 crashed_since() 的结果压成可比较的签名集合（ts+tag+行首）。"""
    return set((h[0], h[1], h[2][:96]) for h in hits)


def check(pid, why="", baseline=None):
    """一段扫完之后：有没有新崩溃 + 游戏还在不在。返回 True/False。

    ★ code-audit D1：旧版先 `p = game_pid(); if p and p == int(pid): return True`，
      于是**只要 pid 没变就提前返回 True，crashed_since() 永远不执行** ——
      可本模块 docstring（:43）承诺「调用后 crashed_since(pid)」。
      后果：读内存把游戏读崩、系统/加速器立刻用**同一个 pid** 重开时，
      am_crash 明明在 events buffer 里，却判「一切正常」；而
      orb_mem._scan_allowed() 的崩溃史闸门读的正是 verdict()["crashes"]，
      这条链就这样断了。
      现在：**先查崩溃日志**（按 baseline 只认新增），再比 pid。
      baseline=None 表示「不区分新旧，有任何记录都算失败」（旧调用方语义）。
    """
    pid = int(pid)
    hits = crashed_since(pid)
    if baseline is None:
        new = hits
    else:
        sig = _crash_sig(baseline)
        new = [h for h in hits if (h[0], h[1], h[2][:96]) not in sig]
    p = game_pid()
    if new:
        print("[guard] ✘ 该 pid 有崩溃记录（%s，pid=%s%s）"
              % (why, pid, "" if not p else "，当前存活"), flush=True)
        for ts, tag, line in new[:6]:
            print("        %s %s %s" % (ts, tag, line[:160]), flush=True)
        return False
    if p and p == pid:
        return True
    print("[guard] ✘ 游戏 pid 变了（%s）：老 pid=%s 新 pid=%s"
          % (why, pid, p or "无"), flush=True)
    if not hits:
        print("        events buffer 里没有该 pid 的 am_crash / am_proc_died；"
              "换 `adb logcat -d | grep 'Fatal signal'` 找 main buffer",
              flush=True)
    return False


class guarded(object):
    """上下文管理器：进场检查 → 出场体检 + 记大扫。

    ★ code-audit D3/D4（2026-11-16 语义变更）：
      1) `allow_big` 默认值 True → **False**。旧默认让唯一接线段
         （orb_mem.locate 的 900 MB）拿到 True，于是 `est_mb >= BIG_MB` 那道
         硬闸永不触发 —— 功能默认在它唯一的使用点失效。现在「放行大扫」必须
         由调用方显式写 `allow_big=True`（见 runtime/orb_mem.py:179）。
      2) 窗口累计超 WIN_MAX：旧版只 print + sleep(COOLDOWN_S) 然后照读；
         现在**直接 raise Unsafe**（sleep 后再读并不降低风险，只是延迟）。
      3) 进场即调 `assert_safe(单块预算)` 的等价检查：用 est_mb 与窗口/累计
         对齐，让 assert_safe() 这条「只有文档、零调用」的闸真正接上线。
    """

    def __init__(self, pid=None, est_mb=0.0, why="", allow_big=False):
        self.why = why
        self.est_mb = float(est_mb)
        self.allow_big = allow_big
        self.pid = int(pid) if pid else 0
        self.t0 = 0.0
        self.baseline = None

    def __enter__(self):
        ok, p = _game_pid_ex()
        if not ok:
            raise Unsafe("无法确认游戏状态（adb 探测失败，%s）—— 先修 adb 再读"
                         % self.why)
        self.pid = self.pid or p
        if not self.pid or not p:
            raise Unsafe("游戏没在跑（%s）" % self.why)
        if self.pid != p:
            raise Unsafe("pid 不符（%s）：传入 %s，实际 %s"
                         % (self.why, self.pid, p))
        # 大扫授权 + 窗口闸 + 存活：与 orb_mem 里 with 之前那次调用是同一个函数，
        # 保证「进场」和「预检」不可能判据漂移（D3/D4）。
        assert_scan(self.est_mb, self.why, allow_big=self.allow_big)
        # 重置「单调用」累加器，让块级 assert_safe() 的 MAX_CALL 判据覆盖
        # 「这次扫描整体」而不是只有单块（D2 的接线）。
        # ★ est_mb 是「整段扫描的预估总量」，assert_safe 的 n 是「单块字节」，
        #   两者单位不同，不能直接混算。所以这里把本次调用的 cap 设成
        #   「本次预估总量」：块级 assert_safe 累加超过自己声明的 est_mb 就拒
        #   —— 这才是「单调用上限」该管的东西（旧版拿同一个 n 和 640 MB 比，
        #   数学上不可达，见 D2）。
        begin_call(self.why, cap=int(max(0.0, self.est_mb) * MB))
        self.baseline = crashed_since(self.pid)
        self.t0 = _now()
        return self

    def __exit__(self, exc_type, exc, tb):
        dt = _now() - self.t0
        if self.est_mb >= BIG_MB:
            mark_big(self.est_mb, self.why)
        alive = game_alive()
        print("[guard] %s 用时 %.1f s，预估 %.0f MB；游戏 %s"
              % (self.why or "?", dt, self.est_mb,
                 "存活 ✔" if alive else ("已退出 ✘" if alive is False
                                         else "状态未知（adb 探测失败）?")),
              flush=True)
        if exc_type is None:
            # D1：check() 现在先查新增崩溃再比 pid；baseline 只认本次新增。
            if not check(self.pid, self.why, baseline=self.baseline):
                raise Unsafe("%s 结束体检未通过：该 pid 有新崩溃记录或游戏已不在"
                             "（见上方 [guard] 输出）" % (self.why or "?",))
        return False


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        print("\n可用：verdict | reset | pid | crash [pid] | budget")
        return 0
    cmd = argv[0]
    if cmd == "verdict":
        v = verdict()
        print(json.dumps(v, ensure_ascii=False, indent=2))
        if v["alive"] is None:
            print("[guard] adb 探测失败：无法判断游戏是否在跑（alive=None）",
                  file=sys.stderr)
            return 2
        return 0 if v["alive"] else 1
    if cmd == "reset":
        reset()
        print("[guard] 账本已清零")
        return 0
    if cmd == "pid":
        print(game_pid())
        return 0
    if cmd == "crash":
        p = int(argv[1]) if len(argv) > 1 else game_pid()
        hits = crashed_since(p)
        if not hits:
            print("[guard] pid %s 在 events buffer 里没有崩溃记录" % p)
            return 0
        for ts, tag, line in hits:
            print("%s %-14s %s" % (ts, tag, line))
        return 1
    if cmd == "budget":
        d = _prune(_load())
        print("窗口 %.0f s 内：%.1f MB / %d MB"
              % (WIN_S, win_used() / MB, WIN_MAX // MB))
        print("累计：%.1f MB / %d 次；上次大扫 %s s 前（%s MB，%s）"
              % (int(d.get("total", 0)) / MB, int(d.get("calls", 0)),
                 "None" if since_last_scan() is None
                 else "%.0f" % since_last_scan(),
                 d.get("last_big_mb", "?"), d.get("last_big_why", "?")))
        print("单调用累加器：%d / %d B（why=%s）"
              % (call_used(), int(_CALL.get("cap") or MAX_CALL),
                 _CALL.get("why") or "-"))
        return 0
    print("未知子命令：%s" % cmd)
    return 2


if __name__ == "__main__":
    sys.exit(main())
