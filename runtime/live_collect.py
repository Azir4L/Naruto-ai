# -*- coding: utf-8 -*-
"""常驻对局采集器（v1）——「开着就不管」的日常语料来源。

设计目标（用户 2026-12-13 18:45 明确要求）：
  · 双击一次，后台常挂；自动判断「是否在对局内」，不在对局就零开销待机
  · 进对局自动开录，一局录完自动存盘，文件名带时间戳
  · 采集频率目标 10 Hz（STATE §48.3：内存读能力 15~20 Hz，之前只有 2.75 Hz 是脚本每拍 build 造成）

与 pvp_record.py(v10) 的关键差别：
  1) **build 只在 pms 变化时做一次**，每拍只调 frame()（v10 每拍都靠 sleep 0.2 控速，实际 3 Hz）
  2) 有「待机 / 进局 / 录制 / 收尾」四态机，不在对局时不读内存、不写盘
  3) 一局一个文件 + 结尾 meta，中途崩溃只丢当前行
  4) 单实例锁（命名互斥体），重复双击不会开出第二个采集器

用法：
  py -u runtime\\live_collect.py                # 常驻，自动等对局
  py -u runtime\\live_collect.py --hz 10        # 目标帧率
  py -u runtime\\live_collect.py --tag replay   # 录回放（文件名带 replay）
"""
import os, sys, json, time, argparse, traceback, subprocess

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)

import adb_path
if not os.environ.get("NRT_ADB"):
    os.environ["NRT_ADB"] = adb_path.find_adb()
os.environ.setdefault("NRT_SERIAL", "emulator-5554")

import cd_live as CL
import duel_ready as DR
import live_guard as LG
import live_read as LR
import live_valid as LV
import obs_ninja as ONJ
import obs_sub as OS
import live_input as LI

VER = "collect-1.0"
OUTDIR = os.path.join(_ROOT, ".cap", "live")
IDLE_POLL = 0.5          # 待机探测间隔（秒）
PID_TTL = 2.0            # 多久复查一次进程 pid
# 2026-12-24：设备侧 nrtread 静默消失时采集器不会报错、只会一直 idle（tabs=0）。
# 每隔 HEAL_CHECK_TTL 秒用 adb pidof 轻量自检一次，不在了就自动重启 daemon。
HEAL_CHECK_TTL = float(os.environ.get("NRT_HEAL_TTL", "15.0"))
TAB_TTL = float(os.environ.get("NRT_TAB_TTL", "3.0"))  # 录制中多久复查一次 fighter table（发现换人/结束）；★ 0.5→3.0 降 probe 读量
END_QUIET = 25.0         # 连续多久拿不到有效拍就判定这一局结束
FRAME_FREEZE_SEC = 2.0  # 引擎帧号连续多久不前进判定静态链已冻结（不写行）
# ★ 2026-12-15 18:20：原来 6.0s 会把同一局在“回合切换/加载/VS 过场”处切碎
#   （实测换人过场可冻结 ~19s，旧日志出现 68s/96s/115s 片段，每段 rd 从 1 重数）。
#   放宽到 25s，跨过换人过场；真正结算/退出仍会在 25s 后收尾。
STALL_FRAME = 2.0        # （保留）帧值不动多久视为卡死
MAX_SESSION = 1800.0     # 单局最长录制秒数（防跑飞）

STOPFILE = os.path.join(_ROOT, ".cap", "live", "STOP")
STATUS_FILE = os.path.join(_ROOT, "models", "live_status.json")

# P2-10：每拍 frame() 的真实读量由 DdReader._fetch 按 4KB 页聚合后 note_read 记账
# （实测一次 frame 两笔 0.070 + 0.137 = 0.207 MB / 2 opens）。旧的 TICK_EST_MB=0.5
# 估算与实测不符且已无调用点，删除，避免账本口径再漂移。

T0 = time.time()
_LOGF = None


def _write_status(data):
    """原子写 models/live_status.json（P2-9）：失败不影响采集。"""
    try:
        p = STATUS_FILE
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, p)
    except Exception:
        pass


def _open_log():
    global _LOGF
    try:
        os.makedirs(OUTDIR, exist_ok=True)
        p = os.path.join(OUTDIR, "collect-%s.log" % time.strftime("%Y%m%d"))
        _LOGF = open(p, "a", encoding="utf-8")
        _LOGF.write("\n===== %s  pid=%d  %s =====\n"
                    % (time.strftime("%Y-%m-%d %H:%M:%S"), os.getpid(), VER))
        _LOGF.flush()
    except Exception:
        _LOGF = None


def log(msg):
    line = "[%7.1f] %s" % (time.time() - T0, msg)
    print(line, flush=True)
    if _LOGF is not None:
        try:
            _LOGF.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
            _LOGF.flush()
        except Exception:
            pass


_FG = {"t": 0.0, "v": None}


def game_foreground(max_age=2.0):
    """游戏是否在前台。缓存 max_age 秒，成本 ~40 ms（走非 su 的 adb shell，实测
    39-41 ms；过 nrt_state.sh() 的 su -c 会翻倍到 89-91 ms）。

    ★ 2026-12-14 11:4x 崩溃归因：游戏退到桌面/停在 MSDN 登录页时，内存里仍留着
      上局的空壳 fighter table，采集器会误判「进局了」并白扫；同时那正是
      libzyte 保护组件最脆的时候。待机态先判前台再 probe，省掉这两件事。
    """
    now = time.time()
    if _FG["v"] is not None and (now - _FG["t"]) < max_age:
        return _FG["v"]
    v = True
    try:
        import subprocess
        r = subprocess.run([adb_path.find_adb(), "-s", os.environ.get("NRT_SERIAL", "emulator-5554"),
                            "shell", "dumpsys window | grep -m1 mCurrentFocus"],
                           capture_output=True, text=True, timeout=6)
        out = (r.stdout or "")
        v = "com.tencent.KiHan" in out
    except Exception:
        v = True     # 判不了就放行，宁可多扫也不要漏录
    _FG["t"] = now
    _FG["v"] = v
    return v


def _mutex(tag="naruto-live-collect"):
    """单实例锁。返回句柄；已有实例时返回 None。"""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.CreateMutexW(None, False, "Global\\" + tag)
        if k.GetLastError() == 183:      # ERROR_ALREADY_EXISTS
            return None
        return h
    except Exception:
        return True                      # 非 Windows 或不支持时放行


# ★ 2026-12-13 23:0x 加：按忍者分训的前提是**知道每一局用的是哪个忍者**。
#   resID 在 actor+0x80（il2cpp String，obs_ninja.A_RESID），一局只读一次（~30 ms）。
#   老语料没有这一列，靠下面 _fp_ninja() 的 CD 指纹兜底。
NINJA_NAMES = {}
try:
    with open(os.path.join(_ROOT, "models", "ninja_names.json"), encoding="utf-8") as _fn:
        NINJA_NAMES = json.load(_fn)
except Exception:
    NINJA_NAMES = {}


def ninja_name(resid):
    """resID -> 中文名。查不到返回 None（不是空串，便于下游区分）。"""
    if not resid:
        return None
    return NINJA_NAMES.get(str(resid).split("_")[0])


def fp_ninja(cds_dict, cdo_dict=None):
    """我方 CD 总时长组合的稳定指纹（老语料无 resID 时的忍者替身）。

    依据：同一忍者的 7 个技能 CD 总时长是固定组合；换忍者/换秘卷就会变。
    实测 11 局语料里 5 局同指纹，其余各不同（见 STATE §56）。
    """
    sig = {}
    for k in sorted((cds_dict or {})):
        v = cds_dict.get(k)
        if isinstance(v, (list, tuple)) and len(v) >= 2 and v[1]:
            sig[k] = int(v[1])
    if not sig:
        return None
    h = 0
    for k in sorted(sig):
        h = (h * 131 + ord(k[0]) * 7 + sig[k]) & 0xFFFFFFFF
    return "fp:%08x" % h


def cds(d):
    o = {}
    for k, v in (d or {}).items():
        if isinstance(v, dict):
            o[k] = [v.get("left"), v.get("total"), 1 if v.get("ready") else 0]
    return o


_SCAN_OK = {"t": 0.0, "v": True, "why": ""}


def _scan_allowed():
    """现在能不能催一轮全量扫描。

    ★ 2026-12-14 18:2x（闪退第十三期）：probe() 每拍（10 Hz）都跑，原来无条件
      调 DR.request_scan() => _SCAN_WANT 恒 set => _scan_loop 的 ev.wait 立刻返回 =>
      扫描线程占空比 100%。这是「日常采集.cmd 一开就崩」的直接放大器（DEAD_ENDS AV3）。
      _scan_loop 里 25 s 硬间隔只是第二道闸，第一道必须在这里 —— 探针本身也要
      问 live_guard，否则冷却期内 request_scan 就是白催。
      count=False：10 Hz 的探测不该把 blocked 计数刷成噪声。
    """
    # ★ 3 s 缓存：probe() 是 10 Hz，而 may_read 内部要 pidof（一次 adb 往返 ~40 ms）。
    #   不缓存就是 40% 的 adb 占空比 —— 那本身就是一种「异常行为」。
    #   扫描需求的最小间隔由 _scan_loop 的 SCAN_MIN_GAP(25 s) 兜底，3 s 缓存绰绰有余。
    now = time.time()
    if (now - _SCAN_OK["t"]) < 3.0:
        return bool(_SCAN_OK["v"])
    try:
        ok, _why = LG.may_read(0, 0.0, "scan", count=False)
        _SCAN_OK.update({"t": now, "v": bool(ok), "why": _why or ""})
        return bool(ok)
    except Exception:
        _SCAN_OK.update({"t": now, "v": True, "why": "guard-exc"})
        return True


def probe(c):
    """零扫描：静态链拿 scene + 双方 PlayerModel。返回 (pms, [])。

    不再催扫描线程，也不看 fighter table。pms 带 how='static'。
    """
    try:
        import static_chain as SC
        r = SC.locate(pid=getattr(c, "pid", None), c=c)
    except Exception:
        r = None
    if not r:
        return None, []
    pms = dict(r["pms"]); pms["how"] = "static"; pms["scene"] = int(r["scene"])
    return pms, []


class Collector(object):
    def __init__(self, args):
        self.a = args
        self.pid = 0
        self.c = None
        self.t_pid = 0.0
        self.f = None
        self.pms = None
        self.pmkey = None
        self.tab_t = 0.0
        self.tabs = []
        self.fh = None
        self.out = None
        self.n = 0
        self.t_sess = 0.0
        self.last_frame = None
        self.t_frame_change = 0.0
        self.quiet = 0.0
        self.tab_lost = 0.0
        self.sess_ok = 0
        self.sess_bad = 0
        self.pms_changes = 0
        self.rebuilds = 0
        self.sessions = 0
        self.dp = 0            # 决策点（aid 跳变到可映射动作）
        self.prev_aid = None
        self.rd = 1            # 回合序号（决斗场一局 3 回合，frame 会归零重整）
        # ★ 2026-12-13 23:0x：忍者身份（按忍者分开训练的前提）
        self.resid = [None, None]     # [self, opp] 的 resID
        self.ninja_fp = None          # 我方 CD 指纹（老语料的兜底身份）
        self.scroll_sid = [0, 0]      # [self, opp] 携带秘卷 skillID
        self.summon_sid = [0, 0]      # [self, opp] 携带通灵 skillID
        # ★ 2026-12-13 20:4x：probe 耗时统计（慢拍归因，见 DEAD_ENDS AP 节）
        self.probe_ms = []
        self.probe_n = 0
        self.probe_slow = 0
        # ★ 2026-12-14 18:2x：live_guard 拦截计数（不等于崩溃，只说明被预算挡住）
        self.tick_blocked = 0
        self.gate_skips = 0
        # ★ 2026-12-14 18:3x：rebuild 连败退避（防「表丢了以后每拍 rebuild」雪崩）
        self.rebuild_fail = 0
        self.t_rebuild_cool = 0.0
        # ★ 2026-12-24：待机期设备侧 nrtread 存活自检（heal_daemons 以前从未被调用）
        self._daemon_chk = 0.0
        self._daemon_pid = 0
        self._heal_cool = 0.0
        self._heal_fail = 0
        # ★ 2026-12-14 18:3x：obs43 的 8 维子技能位要从「上一拍」的行算（防泄漏），
        #   所以必须记住刚写完的那一行。None 表示还没拍过（第一拍写 8 个 0）。
        self.prev_row = None
        # P1-6：obs_spec 的 no_hit 跨拍状态（每局重置，显式传入，不碰 pvp_record 全局）
        self.hit_state = {}
        # ★ 2026-12-14 20:3x（闪退第十四期）：整局持有一个 /proc/pid/mem fd（1 次 open/局）
        self._fd_rd = None
        # ★ 2026-12-14 22:2x（P0-4）：真人键鼠侧车记录器（keydown/keyup + 长按时长）
        self.inp = None
        # ★ P2-9：状态文件（每 2 s 刷一次；状态切换强制刷）
        self.t_status = 0.0
        self.last_status_state = None
        self.last_status_reason = ""
        self.last_probe = {}
        self.last_closed = None
        self.t_last_row = 0.0
        # ★ 2026-12-15 12:0x：实时 HP 兜底 —— fighter table 偏移跨场景会失效，
        #   HUD 血条像素采样作为非 table 时的实时来源（row.hpsrc 标记 hud）。
        self._hud_val = None
        self._hud_stop = None
        self._hud_thr = None
        os.makedirs(OUTDIR, exist_ok=True)

    def write_status(self, state, force=False, **extra):
        """写 models/live_status.json：pid/how/cop/tabs/是否开录/最后拍时间。"""
        now = time.time()
        if not force and (now - self.t_status) < 2.0 and state == self.last_status_state:
            return
        self.t_status = now
        self.last_status_state = state
        tabs = DR._COPBUF.get("tabs") or []
        data = {
            "updated": round(now, 3),
            "updated_local": time.strftime("%Y-%m-%d %H:%M:%S"),
            "state": state,
            "collector_pid": os.getpid(),
            "game_pid": self.pid,
            "how": DR._COPBUF.get("how"),
            "cop": len(DR._COPBUF.get("cop") or []),
            "tabs": len(tabs),
            "recording": bool(self.fh is not None),
            "session": os.path.basename(self.out) if self.out else None,
            "rows": self.n,
            "last_row_t": (round(self.t_last_row - self.t_sess, 2) if (self.fh and self.t_sess) else None),
            "last_row_age": (round(now - self.t_last_row, 2) if self.t_last_row else None),
            "last_reason": self.last_status_reason,
            "probe": self.last_probe,
            "input": ({"enabled": bool(self.inp.enabled), "reason": self.inp.reason}
                      if self.inp is not None else None),
            "last_closed": self.last_closed,
        }
        try:
            sg = LG.snapshot()
            data["guard"] = {"scan_mb": round(sg.get("win_scan_mb", 0), 1),
                             "opens": sg.get("win_scan_opens"),
                             "blocked": sg.get("blocked")}
        except Exception:
            pass
        data.update(extra)
        _write_status(data)

    def _hold_fd(self, rd):
        """整局持有同一个 fd：scope 挂住后 _fetch_fd 不再 close，跨帧复用。"""
        try:
            if rd is None or not hasattr(rd, 'fd_scope'):
                return
            if self._fd_rd is rd:
                return
            self._release_fd()
            rd.fd_scope()
            self._fd_rd = rd
        except Exception:
            self._fd_rd = None

    def _release_fd(self):
        try:
            if self._fd_rd is not None:
                self._fd_rd.fd_release()
        except Exception:
            pass
        self._fd_rd = None

    def _hud_start(self):
        self._hud_stop_hud()
        self._hud_val = None
        # ★ 2026-12-15 16:40：用户要求关闭实时血量显示——HUD 兜底每次整屏 RAW 抓取，
        #   即使 1.2s 一次仍会拖慢模拟器。默认不再启动 hud_hp 线程；只有显式设置
        #   NRT_HUD_HP=1 才启用。行里的 hp 退回 table/tss 原值。
        # 2026-12-15 19:2x：主机侧 PrintWindow 截 RenderWindow ~30ms/帧（不走 adb），
        #   默认启用；NRT_HUD_HP=0 可关。UI 仍只在 table 来源时显示血量。
        if os.environ.get("NRT_HUD_HP", "1") == "0":
            self._hud_thr = None
            return
        hud_period = 0.5
        ev = __import__('threading').Event()
        self._hud_stop = ev
        def loop():
            while not ev.is_set():
                t0 = time.time()
                try:
                    import hostshot as HS
                    s, o = HS.hp()
                    if s is not None and o is not None:
                        self._hud_val = (time.time(), float(s), float(o))
                except Exception:
                    pass
                ev.wait(max(0.05, hud_period - (time.time() - t0)))
        th = __import__('threading').Thread(target=loop, name='hud_hp', daemon=True)
        self._hud_thr = th
        th.start()

    def _hud_stop_hud(self):
        try:
            if self._hud_stop is not None:
                self._hud_stop.set()
        except Exception:
            pass
        self._hud_stop = None
        self._hud_thr = None

    # ---------- 进程 / 扫描线程 ----------
    def sync_pid(self, force=False):
        if not force and (time.time() - self.t_pid) < PID_TTL and self.pid:
            return self.pid
        self.t_pid = time.time()
        try:
            p = DR._pid()
        except Exception:
            p = 0
        if p != self.pid:
            if p:
                log("[pid] %s -> %d" % (self.pid or "0", p))
            else:
                log("[pid] 游戏进程消失")
            try:
                CL._CACHE.clear()
            except Exception:
                pass
            self._release_fd()
            try:
                LR.set_pms(None)
                LR._LR.pop("c", None)
            except Exception:
                pass
            self.pid = p
            self.c = CL.CD(pid=p) if p else None
            # 待机期也挂住同一个 fd（idle probe 每 0.5 s 4 次 fetch，否则每次 open/close）
            self._hold_fd(getattr(self.c, 'rd', None) if self.c else None)
            self.f = None
            self.pms = None
            self.pmkey = None
            self.static_cache = {}
        return self.pid

    def heal_daemons(self):
        """设备侧 nrtread 自愈（2026-12-24 接入；以前定义了从未被调用）。

        默认通道 NRT_CHANNEL=dd 时采集器走 mem_dd_reader（不依赖 nrtread），但
        nrt_state 等旧调用方/回退通道 NRT_CHANNEL=rpc 仍依赖设备侧常驻 `nrtread --tcp 9703 --pid <游戏pid>`。
        2026-12-24 19:2x 实测：nrtread 静默消失 + adb forward 丢失后，采集器全程 idle、
        不报任何错（probe pms=False tabs=0）——所以这里要主动检查它是否还在，不在就拉起。

        返回 True 表示 nrtread 活着且 pid 对；False 表示没救回来（调用方会按冷却重试）。
        探测只用 adb shell（非 su，pidof + 读 /data/local/tmp/read.log 首行），不碰游戏内存。
        """
        try:
            adb = adb_path.find_adb()
            serial = os.environ.get("NRT_SERIAL", "emulator-5554")
            def _mk(argv, timeout=5.0):
                try:
                    r = subprocess.run([adb, "-s", serial] + list(argv), capture_output=True, text=True, timeout=timeout)
                    return r
                except Exception:
                    return None
            def _sh(cmd, timeout=5.0):
                r = _mk(["shell", cmd], timeout=timeout)
                return ((getattr(r, "stdout", "") or "").strip()) if r is not None else ""
            pids = _sh("pidof nrtread").split()
            pid_ok = False
            if pids:
                line = _sh("cat /data/local/tmp/read.log 2>/dev/null | head -1")
                pid_ok = ("pid=%d" % int(self.pid)) in line
            if not pids or not pid_ok:
                log("[守护] 设备侧 nrtread %s，重启" % ("pid 不符" if pids else "不在了"))
                # 与手工修复 19:27 的实测一致：as root，setsid 脱离 adb shell 的 SIGHUP。
                cmd = ("chmod 755 /data/local/tmp/nrtread; "
                       "pkill -x nrtread; sleep 0.3; "
                       "setsid /data/local/tmp/nrtread --tcp 9703 --pid %d </dev/null >/data/local/tmp/read.log 2>&1 &" % int(self.pid))
                _mk(["shell", "su -c '%s'" % cmd.replace("'", "'\\''")], timeout=10.0)
                time.sleep(1.0)
                _mk(["forward", "tcp:9703", "tcp:9703"], timeout=8.0)
                pids = _sh("pidof nrtread").split()
                line = _sh("cat /data/local/tmp/read.log 2>/dev/null | head -1")
                pid_ok = bool(pids) and ("pid=%d" % int(self.pid)) in line
                log("[守护] nrtread 重启 %s pids=%s read.log=%r" % ("成功" if pid_ok else "失败", pids, line[:80]))
            # 旧通道（NRT_CHANNEL=rpc）共享 reader 还指着旧 pid/死连接的话丢掉，下次 open 会重建。
            try:
                import nrtread as NR
                if NR._SHARED.get("reader") is not None:
                    try:
                        NR.reset_reader()
                    except Exception:
                        pass
            except Exception:
                pass
            self._daemon_pid = int(self.pid)
            return pid_ok
        except Exception as e:
            log("[守护] 失败 %r" % (e,))
            return False

    def check_daemons(self):
        """待机期轻量看门（2026-12-24）：每 HEAL_CHECK_TTL 秒确认 nrtread 还在、pid 对得上。

        只在待机分支调用（不在 10 Hz 录制 tick 里），失败后按指数退避（15s→最多 120s），
        成功清零。可用环境变量 NRT_HEAL_TTL 调检查周期，NRT_HEAL_TTL=0 关闭。
        """
        if HEAL_CHECK_TTL <= 0:
            return True
        now = time.time()
        if (now - getattr(self, "_daemon_chk", 0.0)) < HEAL_CHECK_TTL:
            return True
        if getattr(self, "_heal_fail", 0) and now < getattr(self, "_heal_cool", 0.0):
            return False
        self._daemon_chk = now
        ok = self.heal_daemons()
        if ok:
            self._heal_fail = 0
            self._heal_cool = 0.0
        else:
            self._heal_fail = getattr(self, "_heal_fail", 0) + 1
            wait = min(120.0, HEAL_CHECK_TTL * (2 ** min(self._heal_fail - 1, 3)))
            self._heal_cool = now + wait
            log("[守护] nrtread 自愈失败（连败 %d），%.0f s 后再试" % (self._heal_fail, wait))
        return ok

    # ---------- 会话 ----------
    def open_session(self, pms):
        ts = time.strftime("%Y%m%d-%H%M%S")
        name = "live-%s-%s.jsonl" % (ts, self.a.tag) if self.a.tag != "live" else "live-%s.jsonl" % ts
        self.out = os.path.join(OUTDIR, name)
        self.fh = open(self.out, "w", encoding="utf-8")
        self.t_sess = time.time()
        self._hud_start()
        self.n = 0
        self.sess_ok = self.sess_bad = 0
        self.dp = 0
        self.prev_aid = None
        self.prev_row = None
        self.hit_state = {}
        self.rd = 1
        # ★ 2026-12-14 23:xx 修：resID 由 ensure_chain（本函数之前）读好；这里绝不能清零！
        #   原来这行把刚读到的 self.resid 擦成 [None,None]，导致所有 live 行 ninja=[null,null]，
        #   新语料只能退到 CD 指纹分类（6 类），resID 身份永远丢失。
        self.ninja_fp = None
        self.last_frame = None
        self.t_frame_change = time.time()
        self._frame_frozen = False
        self.t_last_good = time.time()
        # ★ P0-4：与采集同一 t0 起键鼠记录（找不到窗口/键位表时自动降级，不影响采集）
        self._stop_input("会话重开")
        try:
            self.inp = LI.InputRecorder(self.out, t0=self.t_sess, hz=250, log=log)
            if self.inp.enabled:
                log("[输入] 侧车开录 keymap=%d 源=%s  hwnd=%#x"
                    % (len(self.inp.keymap), self.inp.ksrc, self.inp.hwnd))
            else:
                log("[输入] 侧车未启用：%s" % (self.inp.reason or "unknown"))
        except Exception as _e:
            self.inp = None
            log("[输入] 侧车启动异常 %r" % (_e,))
        meta = {"_meta": VER, "start": ts, "tag": self.a.tag, "hz": self.a.hz,
                "input": ({"enabled": bool(self.inp.enabled), "reason": self.inp.reason,
                           "file": os.path.basename(self.inp.out)}
                          if self.inp is not None else {"enabled": False, "reason": "init-failed"}),
                "pid": self.pid, "pms": {"self": pms["self"], "opp": pms["opp"]},
                "how": pms.get("how"), "python": sys.version.split()[0],
                # 忍者身份：resID 来自 actor+0x80，读不到时由 CD 指纹兜底
                "ninja": {"self": self.resid[0], "opp": self.resid[1]},
                "ninja_name": {"self": ninja_name(self.resid[0]),
                               "opp": ninja_name(self.resid[1])},
                "ninja_fp": self.ninja_fp}
        meta["scroll_sid"] = list(self.scroll_sid)
        meta["summon_sid"] = list(self.summon_sid)
        self.fh.write(json.dumps(meta, ensure_ascii=False) + "\n")
        self.fh.flush()
        self.sessions += 1
        log("[★ 开录] %s  self=%#x opp=%#x  %s"
            % (os.path.basename(self.out), pms["self"], pms["opp"], pms.get("how") or ""))
        self.last_status_reason = ""
        self.write_status("recording", force=True)

    def _stop_input(self, why):
        rec = getattr(self, "inp", None)
        if rec is None:
            return None
        self.inp = None
        try:
            sm = rec.stop(close_reason=why)
        except Exception as e:
            sm = {"enabled": False, "reason": "stop-exc: %r" % (e,)}
        if sm.get("enabled"):
            log("[输入] 侧车落盘 %s  键 %d 动作 %d 鼠标 %d 长按 %d"
                % (os.path.basename(sm.get("out") or ""), sm.get("keys", 0),
                   sm.get("actions", 0), sm.get("clicks", 0), sm.get("long_presses", 0)))
        return sm

    def close_session(self, why):
        if not self.fh:
            return
        self._hud_stop_hud()
        # 保留持久 fd 跨局复用（pid 变化时 sync_pid 负责释放）
        _inp_sum = self._stop_input(why)
        dur = time.time() - self.t_sess
        hz = self.n / dur if dur > 0 else 0.0
        tail = {"_end": why, "secs": round(dur, 2), "rows": self.n,
                "hz": round(hz, 2), "ok": self.sess_ok, "bad": self.sess_bad,
                "decision_points": self.dp, "pms_changes": self.pms_changes,
                "rebuilds": self.rebuilds,
                "probe_n": self.probe_n, "probe_slow": self.probe_slow,
                "probe_ms_p50": (round(sorted(self.probe_ms)[len(self.probe_ms) // 2], 1)
                                 if self.probe_ms else None),
                "probe_ms_max": (round(max(self.probe_ms), 1) if self.probe_ms else None),
                "ninja": {"self": self.resid[0], "opp": self.resid[1]},
                "ninja_name": {"self": ninja_name(self.resid[0]),
                               "opp": ninja_name(self.resid[1])},
                "ninja_fp": self.ninja_fp}
        if _inp_sum is not None:
            tail["input"] = {k: _inp_sum.get(k) for k in
                             ("enabled", "reason", "file", "out", "keys", "clicks",
                              "moves", "actions", "long_presses", "long_press_s") if k in _inp_sum}
            if tail["input"].get("out"):
                tail["input"]["file"] = os.path.basename(tail["input"].pop("out"))
        try:
            self.fh.write(json.dumps(tail, ensure_ascii=False) + "\n")
            self.fh.close()
        except Exception:
            pass
        idx = os.path.join(OUTDIR, "index.jsonl")
        try:
            with open(idx, "a", encoding="utf-8") as fi:
                fi.write(json.dumps(dict(tail, file=os.path.basename(self.out),
                                         start=time.strftime("%Y-%m-%d %H:%M:%S",
                                                             time.localtime(self.t_sess))),
                                    ensure_ascii=False) + "\n")
        except Exception:
            pass
        if self.n == 0 or self.sess_ok == 0:
            log("[⚠ 未开录/空局] %s 结束但有效拍=%d（%s）—— 本局没有可用语料"
                % (os.path.basename(self.out), self.sess_ok, why))
        log("[■ 收尾] %s  %s  %.1f s  %d 拍  %.2f Hz  有效 %d / 假活 %d  决策点 %d  换pms %d"
            % (os.path.basename(self.out), why, dur, self.n, hz,
               self.sess_ok, self.sess_bad, self.dp, self.pms_changes))
        self.last_closed = {"file": os.path.basename(self.out), "why": why,
                            "secs": round(dur, 1), "rows": self.n,
                            "ok": self.sess_ok, "hz": round(hz, 2)}
        self.fh = None
        self.out = None
        self.write_status("idle", force=True)

    # ---------- 建链 ----------
    def ensure_chain(self, pms=None):
        """保证 self.f 与 pms 可用；失败返回 False。"""
        if self.f is not None and self.pms is not None:
            if pms is None or self.pmkey == (pms["self"], pms["opp"]):
                return True
            self.f = None
            self.pms = None
            self.pmkey = None
        if pms is None:
            try:
                pms, tabs = probe(self.c)
            except Exception as e:
                log("[probe] %r" % (e,))
                return False
            self.tabs = tabs
            self.tab_t = time.time()
        if not pms:
            return False
        try:
            f = __import__("live_fast").Fast(self.pid)
            tb = time.time()
            f.build(verbose=False, pms=pms, scene=pms.get("scene"))
        except Exception as e:
            log("[build] 失败 %r" % (e,))
            return False
        # ★ 2026-12-13 20:22 修：这里原来写 pmkey=None，导致 tick 里 k != None
        #   永远成立 -> 每拍都 rebuild(0.65 s) -> 实测只有 0.94 Hz（目标 10 Hz）。
        self.f, self.pms, self.pmkey = f, pms, (pms["self"], pms["opp"])
        LR.set_pms(pms, scene=pms.get("scene"))
        self._hold_fd(f.rd)
        # ★ 2026-12-13 23:0x：一局只读一次我方/对方 resID（actor+0x80，il2cpp String，~30 ms）。
        #   失败不致命：ninja 为 None，下游按 CD 指纹分组。
        try:
            _act = {"self": f.T["self"]["actor"], "opp": f.T["opp"]["actor"]}
            # force=True：换回合/回放时 actor 地址可能被新角色复用，不能沿用 _RESID 旧缓存
            _rs = ONJ.warm_from(f.rd, _act, verbose=False, force=True)
            self.resid = [(_rs[0] if _rs else None), (_rs[1] if _rs else None)]
        except Exception as _e:
            self.resid = [None, None]
            log("[ninja] resID 读失败 %r" % (_e,))
        # 秘卷/通灵身份（aid=40/41 的 SkillModel+0x1c），失败不致命；落进每一拍行
        try:
            import obs_scroll as _OSC, obs_summon as _OSM
            _ss = _OSC.warm(f.rd, pms, verbose=False, force=True)
            self.scroll_sid = [int(_ss[0] or 0), int(_ss[1] or 0)]
        except Exception as _e:
            self.scroll_sid = [0, 0]
            log("[item] scroll sid 读失败 %r" % (_e,))
        try:
            import obs_summon as _OSM
            _sm = _OSM.warm(f.rd, pms, verbose=False, force=True)
            self.summon_sid = [int(_sm[0] or 0), int(_sm[1] or 0)]
        except Exception as _e:
            self.summon_sid = [0, 0]
            log("[item] summon sid 读失败 %r" % (_e,))
        log("[build] %.2f s  self=%#x opp=%#x  ninja=%s vs %s"
            % (time.time() - tb, pms["self"], pms["opp"],
               ninja_name(self.resid[0]) or self.resid[0],
               ninja_name(self.resid[1]) or self.resid[1]))
        log("[item] scroll_sid=%s summon_sid=%s" % (self.scroll_sid, self.summon_sid))
        return True

    def discard_chain(self, why):
        log("[待机] " + why)
        # 保留 _hold_fd 的持久 fd：idle probe 若无 fd 每次要 2 s；pid 变化时 sync_pid 会释放
        self.f = None
        self.pms = None
        self.pmkey = None
        self.scroll_sid = [0, 0]
        self.summon_sid = [0, 0]
        try:
            LR.set_pms(None)
            LR._LR.pop("c", None)
        except Exception:
            pass

    def _sig(self, fr):
        S, O = fr.get("self") or {}, fr.get("opp") or {}
        return (S.get("hp"), O.get("hp"), str(S.get("pos")), str(O.get("pos")),
                S.get("aid"), O.get("aid"), S.get("atk"), O.get("atk"),
                str((S.get("cd") or {}).get("attack")))

    def confirm_live(self, secs=3.0):
        """连续采样，任一状态量发生变化才算「在对局中」。"""
        t0 = time.time()
        base = None
        while time.time() - t0 < secs:
            try:
                fr = self.f.frame()
            except Exception:
                return False
            if not isinstance(fr, dict) or fr.get("ok") is False:
                return False
            ok, _ = LV.check(fr)
            if not ok:
                return False
            s = self._sig(fr)
            if base is None:
                base = s
            elif s != base:
                return True
            time.sleep(0.2)
        return False

    def rebuild(self, why):
        # ★★ 2026-12-14 18:3x（闪退第十三期）：rebuild 连败必须退避。
        #   旧行为：一局结束/表丢了以后 tick 每拍都会 rebuild，而 rebuild 内部
        #   是「10 次 ensure_chain + sleep 0.3」，每次 ensure_chain 都调 probe
        #   —— 10 Hz 下等于每秒几十次 adb 往返 + 几十次小读，游戏没崩也先被拖死。
        #   退避按连败次数指数放大（5/10/20/40/60 s 封顶），一命中就清零。
        _now = time.time()
        if self.t_rebuild_cool and _now < self.t_rebuild_cool:
            return False
        self.rebuilds += 1
        try:
            CL._CACHE.clear()
        except Exception:
            pass
        try:
            LR.set_pms(None)
            LR._LR.pop("c", None)
        except Exception:
            pass
        self.f = None
        self.pms = None
        self.pmkey = None
        for _ in range(10):
            if self.ensure_chain():
                log("[rebuild] %s OK" % why)
                self.rebuild_fail = 0
                self.t_rebuild_cool = 0.0
                return True
            time.sleep(0.3)
        self.rebuild_fail += 1
        _wait = min(60.0, 5.0 * (2 ** min(self.rebuild_fail - 1, 4)))
        self.t_rebuild_cool = time.time() + _wait
        log("[rebuild] %s 失败（3 s），退避 %.0f s（连败 %d）"
            % (why, _wait, self.rebuild_fail))
        return False

    # ---------- 主循环 ----------
    def run(self):
        log("%s 启动  目标 %.1f Hz  输出 %s" % (VER, self.a.hz, OUTDIR))
        try:
            DR.set_logger(log)      # ★ 16 期：扫描线程日志进 collect-*.log
        except Exception:
            pass
        _battle = {"t": 0.0, "on": False, "fail": 0, "t_loc": 0.0, "n_loc": 0}
        idle_logged = False
        t_beat = time.time()
        t_alive = time.time()      # ★ 看护：定期确认游戏还活着（不读内存）
        n_idle_polls = 0
        while True:
            if not self.sync_pid():
                if not idle_logged:
                    log("[待机] 没找到游戏进程，等它起来…")
                    idle_logged = True
                self.write_status("no_game")
                time.sleep(2.0)
                continue
            idle_logged = False
            # ★★ 2026-12-14 18:2x（闪退第十三期）：60 s 一次的存活看护。
            #   全都走 pidof/dumpsys（不碰 /proc/mem），代价 ~50 ms。
            #   目的：崩了要当场看见 reason，而不是等用户发现游戏没了来问。
            if (time.time() - t_alive) > 60:
                t_alive = time.time()
                try:
                    _av = LG.alive(self.pid, max_age=0)
                    if _av.get("died"):
                        log("[看护] ⚠ 游戏进程不在了！%s" % (_av.get("reason") or ""))
                        log("[看护] 预算账本：%s" % json.dumps(LG.snapshot(), ensure_ascii=False))
                    elif _av.get("focus") and "KiHan" not in str(_av.get("focus")):
                        pass    # 不在前台是正常态（待机分支已单独处理）
                except Exception:
                    pass
            if os.path.exists(STOPFILE):
                log("[停] 检测到 STOP 文件，收工。")
                try:
                    os.remove(STOPFILE)
                except Exception:
                    pass
                return

            if self.fh is None:
                # ★ 2026-12-24：待机期看住设备侧 nrtread（死了自动拉起，15s→120s 退避）
                try:
                    self.check_daemons()
                except Exception:
                    pass
                # ---- 待机：只做一次便宜的「是否在对局」探测 ----
                # ★ 2026-12-14 11:4x：不在前台就先别扫（省掉对保护组件的刺激）。
                #   前台判定本身 40 ms / 2 s 缓存，比一轮扫描 1.9 s 便宜得多。
                if not game_foreground():
                    if (time.time() - t_beat) > 60:
                        log("[待机] 游戏不在前台，暂停扫描（已守 %d 分钟）"
                            % int((time.time() - T0) // 60))
                        t_beat = time.time()
                    DR.pause_scanner(True)
                    self.write_status("idle_bg")
                    time.sleep(IDLE_POLL)
                    continue
                DR.pause_scanner(False)
                pms, tabs = probe(self.c)
                n_idle_polls += 1
                self.last_probe = {"t": round(time.time(), 2), "pms": bool(pms),
                                   "tabs": len(tabs or []),
                                   "how": DR._COPBUF.get("how"),
                                   "cop": len(DR._COPBUF.get("cop") or [])}
                if not pms:
                    self.last_status_reason = ""
                    self.write_status("idle")
                    if (time.time() - t_beat) > 60:
                        _g = "?"
                        try:
                            _s = LG.snapshot()
                            _g = "预算 scan %.0f/%.0f MB  opens %d/%d  blocked %d" % (
                                _s["win_scan_mb"], _s["limits"]["win_mb"],
                                _s["win_scan_opens"], _s["limits"]["win_opens"], _s["blocked"])
                        except Exception:
                            pass
                        log("[待机] 已守 %d 分钟，%d 次探测，未进对局；最近 tabs=%d  how=%s  [%s]"
                            % (int((time.time() - T0) // 60), n_idle_polls, len(tabs or []),
                               DR._COPBUF.get("how"), _g))
                        self.last_probe["guard"] = _g
                        t_beat = time.time()
                    time.sleep(IDLE_POLL)
                    continue
                self.pms = pms
                self.pmkey = (pms["self"], pms["opp"])
                if not self.ensure_chain(pms):
                    self.last_status_reason = "chain_fail"
                    self.write_status("idle_chainfail")
                    time.sleep(0.5)
                    continue
                # ★ 开录前必须自证「真的在打」：主城/结算页也会留两张带 pm 的表，
                #   但那里 hp/pos/aid/CD 全都不动（§47 v8 实测 42 拍全冻结）。
                # ★ 2026-12-14 P2-9 优化：冻结时保留已建好的链路，不再每 3 s 重建
                #   （旧代码 discard → probe → build 0.9 s，训练场待机占空比 ~30%）。
                if not self.confirm_live():
                    _new_why = "idle_frozen"
                    if self.last_status_reason != _new_why:
                        log("[⚠ 未开录] 检测到表但状态全冻结（可能不在对局中/结算页）")
                    self.last_status_reason = _new_why
                    self.write_status("idle_frozen", force=True)
                    time.sleep(IDLE_POLL)
                    continue
                self.open_session(pms)
                # ★ 录制中 pms/cop 都已确定，扫描纯属白烧（1.9 s/轮 745 MB/s）
                DR.pause_scanner(True)

            # ---- 录制 ----
            t_start = time.perf_counter()
            tick_ok = self.tick()
            if getattr(self, "_frame_frozen", False):
                self.write_status("idle_frozen")
            else:
                self.write_status("recording")
            end, why = self.check_end()
            if end:
                self.close_session(why)
                self.f = None
                self.pms = None
                DR.pause_scanner(False)     # 一局结束，恢复按需扫描（下次进局要重新找表）
                continue
            dt = time.perf_counter() - t_start
            time.sleep(max(0.0, 1.0 / self.a.hz - dt))

    def tick(self):
        # 录制期不再周期 probe（静态链 ~0.5 s/次会把 10 Hz 拖慢）。
        # 换人/链路失效由 frame 里的 pm 指针比对与 live_valid 兜底触发 rebuild。
        self.tab_t = time.time()

        if self.f is None:
            self._frame_frozen = True
            self.rebuild("链丢失 self.f=None")
            return
        # ★★ 2026-12-14 18:2x（闪退第十三期）：每拍读内存前先问 live_guard。
        #   这一拍只读 ~60 个地址 / ~0.5 MB，本身极安全（.tmp/_hzo.py 实测 10 Hz x 300 s
        #   = 2384 op 全程存活），闸门在这里的意义是**兜住异常放大**：
        #   若某次 rebuild 之后 frame 去读了一个超大 span（DdReader 按段聚合，
        #   单个 run 可能是 MB 级），没有闸就会在 10 Hz 下把字节量放大成灾。
        # ★ 20:3x：真实字节由 DdReader._fetch 自己 note_read，这里不再用 0.5 MB 估算
        #   重复记账（旧代码 tick 里 note_read(0.5)+reader 的 0.214 ⇒ 4.2 MB/s，
        #   80 MB 窗口 ~19 s 就被 guard 挡住）。may_read 传 0 只做闸门查询。
        _ok, _why = LG.may_read(self.pid, 0.0, "tick")
        if not _ok:
            self.tick_blocked += 1
            if self.tick_blocked % 200 == 1:
                log("[guard] 暂停读内存：%s（累计 %d 拍）" % (_why, self.tick_blocked))
            time.sleep(0.2)
            return
        try:
            fr = self.f.frame()
        except Exception as e:
            log("[frame EXC] %r" % (e,))
            self.rebuild("frame 异常")
            return
        if not isinstance(fr, dict) or fr.get("ok") is False:
            self.sess_bad += 1
            self.rebuild("frame 不 ok")
            return

        _S0, _O0 = fr.get("self") or {}, fr.get("opp") or {}
        _pk = (_S0.get("pm"), _O0.get("pm"))
        if self.pmkey and _pk != self.pmkey and all(isinstance(x, int) for x in _pk):
            self.pms_changes += 1
            log("[pms 换] %s -> %s（frame 发现，重建）" % (self.pmkey, _pk))
            self.rebuild("pms 换人")
            return

        ok, why = LV.check(fr)
        if not ok:
            self.sess_bad += 1
            if self.sess_bad % 20 == 1:
                log("[live] ⚠ %s（累计假活 %d）" % (why, self.sess_bad))
            self._frame_frozen = True
            self.rebuild("假活 " + str(why))
            return

        fr_no = fr.get("frame")
        if fr_no != self.last_frame:
            # 决斗场换回合时帧钟会归零重数（实测 2035 -> 156），据此切回合
            if isinstance(fr_no, int) and isinstance(self.last_frame, int) \
                    and fr_no + 30 < self.last_frame:
                self.rd += 1
                log("[回合] 第 %d 回合  frame %d -> %d  %.1f s"
                    % (self.rd, self.last_frame, fr_no, time.time() - self.t_sess))
            self.last_frame = fr_no
            self.t_frame_change = time.time()
        _now_t = time.time()
        if isinstance(fr_no, int) and _now_t - getattr(self, "t_frame_change", _now_t) > FRAME_FREEZE_SEC:
            self._frame_frozen = True
            self.sess_bad += 1
            if self.sess_bad % 50 == 1:
                log("[live] ⏸ frame 冻结 %.1fs（停在 %s），不写行"
                    % (_now_t - self.t_frame_change, fr_no))
            return
        self._frame_frozen = False

        S, O = fr.get("self") or {}, fr.get("opp") or {}
        aid_s = S.get("aid")
        if aid_s in (4, 37, 38, 39, 40, 41, 46) and aid_s != self.prev_aid:
            self.dp += 1
        self.prev_aid = aid_s

        row = {
            "i": self.n,
            "t": round(time.time() - self.t_sess, 4),
            "frame": fr_no,
            "hp": [S.get("hp"), O.get("hp")],
            "hpr": [S.get("hp_ratio"), O.get("hp_ratio")],
            "hmax": [S.get("hp_max_true") or S.get("maxhp"),
                     O.get("hp_max_true") or O.get("maxhp")],
            "hpsrc": [S.get("hp_src"), O.get("hp_src")],
            "pos": [list(S.get("pos") or []), list(O.get("pos") or [])],
            "aid": [aid_s, O.get("aid")],
            "atk": [S.get("atk"), O.get("atk")],
            "prev": [S.get("prev"), O.get("prev")],
            "dead": [S.get("dead"), O.get("dead")],
            "cm": [S.get("canmove"), O.get("canmove")],
            "orb": [S.get("orbs"), O.get("orbs")],
            "orbm": [S.get("orbs_max"), O.get("orbs_max")],
            "cds": cds(S.get("cd")),
            "cdo": cds(O.get("cd")),
            "dist": fr.get("dist"),
            "rd": self.rd,
            "tabs": len(self.tabs),
        }
        # HUD 像素 HP 兜底：table 不可用时覆盖 tss 快照（避免满血假值进训练）
        hv = self._hud_val
        if hv and time.time() - hv[0] <= 2.5:
            for i, src in enumerate(row.get("hpsrc") or []):
                if src != "table":
                    r = max(0.0, min(1.0, hv[1 + i]))
                    mx = row["hmax"][i] or 0
                    row["hpr"][i] = round(r, 4)
                    row["hp"][i] = int(round(mx * r)) if mx else None
                    row["hpsrc"][i] = "hud"
        # ★ P0-4：这一拍仍按住的键名（原始键鼠事件在 live-*.input.jsonl）
        if self.inp is not None and self.inp.enabled:
            row["in"] = self.inp.snapshot()
        # 忍者身份每拍带一次（只 2 个整数字段，成本可忽略；换人时自动跟上）
        row["ninja"] = [self.resid[0], self.resid[1]]
        row["scroll_sid"] = list(self.scroll_sid)
        row["summon_sid"] = list(self.summon_sid)
        if self.ninja_fp is None:
            self.ninja_fp = fp_ninja(row["cds"])
        row["ninfp"] = self.ninja_fp
        if self.a.deep:
            try:
                import obs_spec as OBS, obs_opp as OO, obs_contract as OC
                import obs_sub as OS
                # P1-6：与离线 scripts/live_to_npz 共用 obs_spec 唯一构建器。
                # v43 前 35 位含「上一拍 CD + 替身就绪」和「当前拍 pos/hp/orb + 上一拍 no_hit」；
                # v24 = v43[:24]；v34_tail 仍保留当前拍即时 CD 快照（仅审计用）。
                v43, okpos = OBS.obs_row(row, self.prev_row, dim=43, state=self.hit_state)
                v24 = v43[:24]
                _tail34 = OO.self_cd_bits(fr)
                row["v24"] = [None if x != x else round(float(x), 4) for x in v24]
                row["v34_tail"] = [round(float(x), 1) for x in _tail34]
                row["v43_tail"] = [round(float(x), 3) for x in v43[35:]]
                row["ok24"] = bool(OC.check(v24)[0])
                row["ok43"] = bool(OS.check43(v43)[0])
            except Exception as e:
                row["deep_exc"] = "%s: %s" % (type(e).__name__, str(e)[:80])
        self.fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.fh.flush()
        self.prev_row = row
        self.n += 1
        self.sess_ok += 1
        self.t_last_good = time.time()
        self.t_last_row = time.time()
        if self.n % 200 == 0:
            log("[t] %d 拍  %.2f Hz  假活 %d  决策点 %d  %s"
                % (self.n, self.n / max(0.001, time.time() - self.t_sess),
                   self.sess_bad, self.dp, LV.describe(fr)))

    def check_end(self):
        now = time.time()
        if (now - self.t_sess) > MAX_SESSION:
            return True, "超时"
        _quiet = now - getattr(self, "t_last_good", now)
        if _quiet > 5.0 and getattr(self, "rebuild_fail", 0) >= 2:
            return True, "对局结束（静默 %.1fs，重建连续失败 %d 次）" % (
                _quiet, self.rebuild_fail)
        # 只有「连续 END_QUIET 秒没拿到一条有效拍」才算这一局结束。
        # 单次 build 失败 / 换人重建都在 END_QUIET 内，不会误切局。
        if (now - getattr(self, "t_last_good", now)) > END_QUIET:
            return True, "无有效帧 %.1fs" % (now - getattr(self, "t_last_good", now))
        return False, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hz", type=float, default=10.0)
    ap.add_argument("--tag", default="live")
    ap.add_argument("--deep", action="store_true", help="额外算 v24/v34（慢一点）")
    ap.add_argument("--once", type=float, default=0.0, help="只跑 N 秒就退（自测用）")
    a = ap.parse_args()

    _open_log()
    if os.path.exists(STOPFILE):
        try:
            os.remove(STOPFILE)
        except Exception:
            pass
    h = _mutex()
    if h is None:
        log("已经有一个采集器在跑了，本次退出。")
        return 0
    col = Collector(a)
    if a.once > 0:
        import threading
        threading.Timer(a.once, lambda: os._exit(0)).start()
    try:
        col.run()
    except KeyboardInterrupt:
        log("收到中断")
    except Exception:
        log("异常退出：\n" + traceback.format_exc())
        return 1
    finally:
        try:
            col.close_session("退出")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
