# -*- coding: utf-8 -*-
"""duel_ready.py —— 进对局就立刻建观测维度（用户 m01702 明确要求）。

## 为什么要有它

用户原话（2026-12-13 02:17）：
    「对于实战建立观测维度，等白天我会用小号好友切磋来给你测试的，你要切记
      进入对局后马上开始建立观测维度，而不是先截图确认再开始，你识图太慢了。」

旧流程的致命毛病是**等人（我）看截图**：一局才 60~90 s，等两轮识图就废了。
本模块把「判断是否进对局」做成纯内存轮询，全程零截图：

    · 廉价探针 = 缓存 scene 的 kname（实测 0.042 s）→ 'KHBattleScene' 就是进局了
    · pid 变了（游戏重启/换号）→ 缓存全废，直接重扫一次（冷 3 s，见 cd_live 的
      awk 取模修复）
    · scene 变僵尸（进新对局/换回合，kname 不再是 KHBattleScene）→ 重扫

## 用法

    py -u runtime/duel_ready.py --wait 300        # 守着，一进局就打印耗时
    py -u runtime/duel_ready.py --once            # 只看此刻在不在对局

或者在采集脚本里：
    import duel_ready as DR
    r = DR.wait_battle(max_s=600)      # 返回时已经 build 完，可以直接读坐标/CD
    st = DR.last_state()               # fast_build 的 st（actor/pm/tf/pos/hp_tbl/...）

★ 与 fast_build 的分工：本模块只负责「等 + 触发」，真正的链解析交给
  fast_build.build()（暖 1.0 s / 冷 4.5 s），它内部已经带 hp_true 的
  off-cache 与 cd_live 的暖缓存。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import cd_live as CL
import nrt_state as NS

_SCENE = None          # 当前实例的 scene（模块级，供 last_state 之外快速轮询）
_ST_REFRESH = {}       # 最近一次 fast_build 结果
_STAT = {"polls": 0, "pid_changes": 0, "scene_misses": 0, "ms_poll": 0.0}


def _pid():
    """当前游戏 pid（mem_dd 里叫 cur_pid，不是 pid）。"""
    import mem_dd as MD
    try:
        return MD.cur_pid()
    except Exception:
        return None


def _scene_ok(c, scene):
    """缓存 scene 还活着吗（0.04 s）。异常一律当死。"""
    if not scene:
        return False
    try:
        return c.kname(scene) == "KHBattleScene"
    except Exception:
        return False


def _inst(pid, verbose=False):
    """拿（必要时重建）CD 实例。返回 (c, scene) 或 (None, 0)。

    ★ 不复用 cd_live.read()：那条路一帧要读 9 槽 CD（100~650 ms），
      轮询只想知道「在不在对局」。
    """
    global _SCENE
    for pid0, c in list((CL._CACHE or {}).items()):
        if pid0 == pid:
            break
    else:
        c = None
    if c is None:
        try:
            c = CL.CD(pid=pid)
        except Exception:
            return None, 0
        CL._CACHE = {pid: c}
    if _scene_ok(c, getattr(c, "scene", 0)):
        _SCENE = c.scene
        return c, c.scene
    # ★ 2026-12-14 22:1x：零扫描静态链（KHGameLevelContext → BattleWorldContext
    #   → KHBattleWorld → KHBattleScene）。不再 resolve/locate/全量扫描。
    try:
        import static_chain as SC
        rs = SC.locate(pid=pid, c=c, verbose=verbose)
    except Exception:
        rs = None
    if not rs:
        _STAT["scene_misses"] += 1
        return None, 0
    c.scene = rs["scene"]
    c.actors = {"self": rs["self_actor"], "opp": rs["opp_actor"]}
    _SCENE = rs["scene"]
    return c, rs["scene"]


def probe(verbose=False):
    """一次「在不在对局」判定。返回 dict(ok, pid, scene, ms, why)。"""
    t0 = time.time()
    p = _pid()
    out = {"ok": False, "pid": p, "scene": 0, "ms": 0.0, "why": ""}
    if not p:
        out["why"] = "no-pid"
        out["ms"] = (time.time() - t0) * 1000.0
        return out
    c, scene = _inst(p, verbose=verbose)
    out["ms"] = (time.time() - t0) * 1000.0
    _STAT["ms_poll"] = out["ms"]
    if not scene:
        out["why"] = (c.stat.get("why") if c is not None else "no-inst") or "no-scene"
        return out
    out["ok"] = True
    out["scene"] = scene
    return out


def last_state():
    return dict(_ST_REFRESH)


def build_now(verbose=True, max_ms=8000):
    """在对局里立刻建整套观测维度（不截图、不等人）。

    返回 fast_build 的 st（含 self/opp{actor,tf,pm,ai,pos_addr,resid}/pos/
    hp_tbl/skills/ms/phase）；失败返回 {'ok':False,'why':...}。
    """
    t0 = time.time()
    try:
        import fast_build as FB
        import static_chain as SC
        import live_read as _LRb
        rs = SC.locate(verbose=False)
        if not rs:
            return {"ok": False, "why": "static-chain: %s" % (SC.last_error().get("why"),),
                    "ms": (time.time() - t0) * 1000.0}
        pms = dict(rs["pms"]); pms["how"] = "static"
        _LRb.set_pms(pms, scene=rs["scene"])
        st = FB.build(verbose=False, pms=pms, scene=rs["scene"], cop=[])
    except Exception as e:
        return {"ok": False, "why": "%s: %s" % (type(e).__name__, str(e)[:120]),
                "ms": (time.time() - t0) * 1000.0}
    st = dict(st or {})
    st.setdefault("ok", bool(st.get("self") and st.get("opp")))
    st["ms_total"] = (time.time() - t0) * 1000.0
    _ST_REFRESH.clear()
    _ST_REFRESH.update(st)
    if verbose:
        ph = st.get("phase") or []
        print("[ready] build %.0f ms ok=%s phases=%s" % (
            st["ms_total"], st.get("ok"),
            ",".join("%s:%.2fs" % (k, v) for k, v in ph if isinstance(v, float))))
        for nm in ("self", "opp"):
            s = st.get(nm) or {}
            print("        %-4s actor=%#x tf=%#x pm=%#x resid=%s" % (
                nm, int(s.get("actor") or 0), int(s.get("tf") or 0),
                int(s.get("pm") or 0), s.get("resid")))
        pos = st.get("pos") or {}
        print("        pos self=%s opp=%s dist=%s" % (
            pos.get("self"), pos.get("opp"), pos.get("dist_xz")))
        print("        hp_tbl=%s src=%s" % (st.get("hp_tbl"), st.get("hp_src")))
    return st


def wait_battle(max_s=600.0, poll=0.25, verbose=True, build=True):
    """阻塞等到「进对局」，然后立刻 build。返回 dict(ok, t_wait, st, ...)。

    poll=0.25 s：进局后最迟 0.25 s 触发，识别延迟远小于一局时长。
    """
    t0 = time.time()
    last_pid = None
    n = 0
    while (time.time() - t0) < max_s:
        r = probe()
        _STAT["polls"] = n = n + 1
        if r["pid"] and last_pid and r["pid"] != last_pid:
            _STAT["pid_changes"] += 1
            CL._CACHE.clear()
            if verbose:
                print("[ready] pid 变化 %s → %s，缓存全废，重扫" % (last_pid, r["pid"]))
        last_pid = r["pid"] or last_pid
        if r["ok"]:
            t_wait = time.time() - t0
            out = {"ok": True, "t_wait": t_wait, "pid": r["pid"],
                   "scene": r["scene"], "polls": n}
            if verbose:
                print("[ready] ★ 检测到对局：等待 %.2f s（%d 次轮询）scene=%#x"
                      % (t_wait, n, r["scene"]))
            if build:
                st = build_now(verbose=verbose)
                out["st"] = st
                out["ok"] = bool(st.get("ok"))
            return out
        time.sleep(poll)
    if verbose:
        print("[ready] ✗ %.0f s 内没等到对局（轮询 %d 次，pid=%s）"
              % (max_s, n, last_pid))
    return {"ok": False, "why": "timeout", "polls": n, "pid": last_pid}


# ============================ 快速进局检测（2026-12-13 03:5x）=============
# 背景：wait_battle 走 locate（big pass 2.9 s + 可能 small pass 8.6 s），
# 而实测「进对局 t=6.4 s 时 fp1 表已带 pm，pm→+0xAC8→actor→+0x38→scene
# 链完整，_from_scene 直接成功，build 874 ms 完成，且 pm/actor/hp_tbl 与
# 对局稳定后完全一致」。所以最快的进局检测不是找 scene，而是等表长 pm。
#
# 分工：
#   · 后台线程常驻扫 fp1 常量（find_max_copies(124238)，1.9 s/轮），
#     把候选地址写进 _COPBUF —— 扫描与主线程解耦，主线程永远不等它。
#   · 主线程每 poll 秒拿最近一批候选做「自证」（fp1/fp2/pm，几 ms），
#     一旦有表带 pm 就 pm→actor→scene→_from_scene，成功立刻 build。
#   ⇒ 检测延迟 ≈ 半轮扫描（~1 s）而不是整轮 locate。

_COPBUF = {"cop": [], "t": 0.0, "err": None, "stop": False, "rounds": 0,
           "idle": 0.0, "want": 0, "pause": False}

# ★★ 2026-12-14 11:4x（游戏连崩归因，DEAD_ENDS AT 节）：
#   旧实现是「跑完立刻下一轮」（一轮 1.66~1.9 s 读 1415 MB ≈ 745 MB/s，占空比
#   接近 100%）。三段隔离实测证明：只起 daemon 不崩、**一跑 find_max_copies 就崩**
#   （180 s 内游戏连换 4 个 pid）。本机没有 NDK、云端构建机不可达 ⇒ 改不了 C，
#   只能在调度层把占空比压下去：
#     · 每轮结束先等 _SCAN_WANT（有人调 request_scan() 立刻醒），
#       超时 SCAN_IDLE 秒才自己再扫一轮；
#     · 已经有可用候选（两张表都带 pm）时，连超时都放宽到 SCAN_HOT 秒。
#   稳态占空比从 ~100% 降到 ~13%（1.9 s / (1.9 + 12)）。
#   注意 DEAD_ENDS AP1 已证否「关扫描能省帧时间」—— 这一条纯粹为了不把游戏挤崩，
#   不是为了帧率。
SCAN_IDLE = float(os.environ.get("NRT_SCAN_IDLE", "12.0"))   # 无需求时的自发扫描间隔
SCAN_HOT = float(os.environ.get("NRT_SCAN_HOT", "30.0"))     # 已有可用候选时放宽到多久

# ★★ 2026-12-14 15:1x（第三次闪退归因，DEAD_ENDS AV 节）：
#   上面那套「12 s 自发扫描」只算了**空闲**情形，漏了录制时最致命的一种：
#   live_collect.probe() 只要 tabs<2 就调 request_scan()，而录制中每拍都 probe
#   ⇒ request_scan 被调用 10 次/秒 ⇒ event 一直被 set ⇒ 扫描线程「跑完立刻再跑」，
#   占空比回到 ~100%（每轮 ~14 s 读 ~150 MB / ~260 opens）。
#   这才是「日常采集.cmd 一开就闪退」的最后一块拼图：**不是读量，是连续 open**。
#   修法三条，全部落在扫描线程里（调用方无需改）：
#     1) SCAN_MIN_GAP：两轮全量扫描之间硬性最小间隔（默认 25 s）；
#     2) 连续无收获 → 指数退避（25 → 50 → 100 → 200 s，封顶 SCAN_BACKOFF_MAX）；
#     3) 有候选后走 verify_bases 定点自证（8 字节/候选，0 次 open），
#        只有自证全灭才退回全量扫。
SCAN_MIN_GAP = float(os.environ.get("NRT_SCAN_MIN_GAP", "25.0"))
SCAN_BACKOFF_MAX = float(os.environ.get("NRT_SCAN_BACKOFF_MAX", "200.0"))

# ★★ 2026-12-14 21:2x（第十五期，闪退）：禁止自动全量扫描。
#   40 MB/轮 × 2~5 轮（120~200 MB）仍把游戏打死（STATE §63 / DEAD_ENDS AZ）；
#   扫描线程只做「已知候选 8 字节自证」；自证失败就停在待机，
#   等用户双击 scripts\一键找表.cmd 做一次手动定位（写 models/fp_cand.json）。
#   要恢复旧的自动扫描设 NRT_NO_SCAN=0。
NO_SCAN = str(os.environ.get("NRT_NO_SCAN", "1")).strip().lower() not in ("0", "false", "off", "no")
# ★ 2026-12-14 21:2x：自动找表（把「一键找表」并入采集器）。
#   缓存自证失败时，_scan_loop 自己调 locate_once.locate() 做一轮单轮找表；
#   连续未命中按 LOCATE_GAP 指数退避（20→40→80→160→180 s 封顶），换 pid 重置。
#   关掉：NRT_AUTO_LOCATE=0。
# ★ 16 期修正（2026-12-14 21:40）：自动找表在战斗中被证实会直接闪退（pid 17093：
#   21:39:55 触发 locate → 21:40:11 未命中 → 21:40:13 游戏进程消失）⇒ 默认关闭，仅显式开启才扫。
AUTO_LOCATE = str(os.environ.get("NRT_AUTO_LOCATE", "0")).strip().lower() not in ("0", "false", "off", "no")
LOCATE_GAP = float(os.environ.get("NRT_LOCATE_GAP", "20.0"))
LOCATE_GAP_MAX = float(os.environ.get("NRT_LOCATE_GAP_MAX", "180.0"))


_SCAN_TH = None
_SCAN_WANT = None      # threading.Event，惰性创建
_LOCATE_NOW = False    # ★ 16 期：战斗画面判定后强制立刻找表（跳过退避）
_BATTLE_SIG = False    # ★ 16 期：采集器有可靠的「战斗画面」截图信号时置 True → 待机期不再周期性盲扫
_LOG_FN = None         # 扫描线程日志回调（live_collect 传 log，落 collect-*.log）


def set_battle_signal(on=True):
    global _BATTLE_SIG
    _BATTLE_SIG = bool(on)


def set_logger(fn):
    global _LOG_FN
    _LOG_FN = fn


def _slog(msg):
    if _LOG_FN is not None:
        try:
            _LOG_FN(msg)
            return
        except Exception:
            pass
    print(msg, flush=True)


def locate_now():
    """★ 16 期：截图判定进了战斗 → 重置退避，让扫描线程立刻做一轮自动找表。"""
    global _LOCATE_NOW
    _LOCATE_NOW = True
    request_scan()


def _want_ev():
    global _SCAN_WANT
    if _SCAN_WANT is None:
        import threading
        _SCAN_WANT = threading.Event()
    return _SCAN_WANT


def request_scan(now=False):
    """告诉扫描线程「下一轮尽快扫」。now=True 时还清掉上一轮结果，

    让调用方 probe() 立刻看到 cop 为空 -> 触发自己的重扫逻辑（可选）。
    """
    try:
        _COPBUF["want"] = int(_COPBUF.get("want") or 0) + 1
        _want_ev().set()
    except Exception:
        pass


def start_scanner(verbose=False):
    """启动模块级 fp1 扫描线程（幂等，demand-driven）。"""
    global _SCAN_TH
    if _SCAN_TH is not None and _SCAN_TH.is_alive():
        return _SCAN_TH
    import threading
    _COPBUF["stop"] = False
    _want_ev()          # 建出来，第一轮立刻扫
    _SCAN_WANT.set()
    _SCAN_TH = threading.Thread(target=_scan_loop, args=(verbose,), daemon=True)
    _SCAN_TH.start()
    return _SCAN_TH


def stop_scanner():
    global _SCAN_TH
    _COPBUF["stop"] = True
    _SCAN_TH = None
    try:
        _want_ev().set()     # 唤醒后立刻看到 stop 退出
    except Exception:
        pass


def scanner_age():
    """距上一轮扫描完成多少秒（None = 还没扫完过）。"""
    t = _COPBUF.get("t") or 0.0
    return (time.time() - t) if t else None


def _cop_hot(cop):
    """候选里已经有 2 张以上表 = 大概进局了，可以少扫。"""
    return len(cop or []) >= 2


def pause_scanner(on=True):
    """暂停/恢复扫描线程。

    暂停时线程无限阻塞在 event 上（不扫、不读盘）；
    恢复**只在真正发生状态翻转时**唤醒一次 —— 否则调用方每 0.5 s 调一次
    pause_scanner(False) 就会变成「每 0.5 s 满速扫一轮」，比原来更糟。
    """
    was = bool(_COPBUF.get("pause"))
    _COPBUF["pause"] = bool(on)
    if was and not on:
        request_scan()



_FG = {"t": 0.0, "v": None}


def game_foreground(max_age=3.0):
    """游戏是否在前台（缓存 max_age 秒，直接走非 su 的 adb shell，~40 ms）。

    ★ 2026-12-14 13:1x：dd 通道虽然实测不崩，但「不在前台时扫 960 MB」纯属
      浪费 —— 游戏退到桌面时 fighter table 不存在，扫出来必然是 0 命中。
      这里在扫描线程里加一道闸，桌面态直接把自发扫描间隔拉长到 6 倍。
    """
    now = time.time()
    if _FG["v"] is not None and (now - _FG["t"]) < max_age:
        return _FG["v"]
    v = True
    try:
        import subprocess
        r = subprocess.run([NS.ADB, "-s", NS.SERIAL, "shell",
                            "dumpsys window | grep -m1 mCurrentFocus"],
                           capture_output=True, text=True, timeout=6)
        v = "com.tencent.KiHan" in (r.stdout or "")
    except Exception:
        v = True
    _FG["t"] = now
    _FG["v"] = v
    return v


def _scan_loop(verbose=False):
    """按需扫 fp1 候选。停止时把 _COPBUF['stop'] 置 True。"""
    import nrt_state as NS
    import hp_true as HT
    import mem_dd as MD   # ★ 2026-12-14 19:57：_scan_loop 里用了 MD.cur_pid()，之前只在 _pid() 局部 import，导致每轮 NameError（被 except 吞掉，扫描永远 0 轮）
    ev = _want_ev()
    # ★ 2026-12-14 15:1x 退避状态：连续无收获的轮数 → 间隔指数放大。
    _miss = 0
    _t_last = 0.0
    _t_loc = 0.0          # 上一次自动找表的时刻
    _loc_miss = 0         # 自动找表连续未命中次数（指数退避）
    _loc_pid = 0          # 自动找表对应的 pid（换 pid 重置退避）
    while not _COPBUF.get("stop"):
        if _COPBUF.get("pause"):
            # 暂停态：不扫，只等唤醒（request_scan / pause_scanner(False)）
            ev.wait(timeout=None)
            ev.clear()
            continue
        if not game_foreground():
            # 桌面/登录页：没有 fighter table，扫也白扫；间隔拉长 6 倍少折腾游戏
            if verbose:
                print("[scan] 游戏不在前台，跳过（等 %.0f s）" % (SCAN_IDLE * 6), flush=True)
            ev.wait(timeout=SCAN_IDLE * 6)
            ev.clear()
            continue
        # ★ 硬性最小间隔：录制时 probe 每拍都 request_scan，event 恒 set；
        #   这里必须自己挡住，否则「跑完立刻再跑」= 占空比 100%（闪退真因）。
        _gap = 5.0 if NO_SCAN else SCAN_MIN_GAP
        if _t_last and (time.time() - _t_last) < _gap:
            ev.wait(timeout=_gap - (time.time() - _t_last))
            ev.clear()
            continue
        t0 = time.time()
        _t_last = t0
        cop = []
        _how = None
        try:
            # ---- 零扫描优先：先拿历史缓存基址做 8 字节自证（0 次 open 级别）。
            # ★ 2026-12-14 21:2x（第十五期）：NRT_NO_SCAN 默认 1 —— 全量扫描一律停用。
            #   40 MB/轮 × 2~5 轮仍把游戏打死（STATE §63 / DEAD_ENDS AZ1）⇒
            #   自证失败就停在待机，等用户双击 scripts\一键找表.cmd 手动定位一次。
            #   要恢复自动扫（旧行为）设 NRT_NO_SCAN=0。
            pid_now = MD.cur_pid()
            cached = []
            if pid_now:
                try:
                    import fp_scan as FS
                    cached = FS.verify_bases(FS.cand_load(), pid=pid_now)
                except Exception:
                    cached = []
            if cached:
                cop = [int(b) + HT.F_FP1 for b in cached]
                if verbose:
                    print("[scan] 缓存自证命中 %d 张表（零扫描）" % len(cached), flush=True)
            elif NO_SCAN:
                cop = []
                _how = "noscan"
                if AUTO_LOCATE and pid_now:
                    if _loc_pid != pid_now:
                        _loc_pid = pid_now
                        _loc_miss = 0
                        _t_loc = 0.0
                    _urgent = False
                    if _LOCATE_NOW:
                        globals()["_LOCATE_NOW"] = False
                        _urgent = True
                        _loc_miss = 0
                        _t_loc = 0.0
                    _loc_gap = min(LOCATE_GAP * (2 ** min(_loc_miss, 3)), LOCATE_GAP_MAX)
                    # ★ 16 期：有截图战斗信号时只由「进战斗」触发 locate_now()；
                    #   待机期不做周期性 40MB 盲扫（STATE §63：盲扫 2~5 轮即崩）。
                    #   截图不可用时（_BATTLE_SIG=False）退回旧的周期退避找表。
                    if _urgent or ((not _BATTLE_SIG) and (time.time() - _t_loc) >= _loc_gap):
                        try:
                            import locate_once as LO
                            _r = LO.locate(pid=pid_now, verbose=verbose)
                            _t_loc = time.time()
                            if _r.get("bases"):
                                cop = [int(b) + HT.F_FP1 for b in _r["bases"]]
                                _loc_miss = 0
                                _how = "autolocate"
                                if verbose:
                                    _slog("[scan] 自动找表成功：%d 张表，已写 fp_cand.json" % len(_r["bases"]))
                            else:
                                _loc_miss += 1
                                if verbose:
                                    _slog("[scan] 自动找表未命中（第 %d 次），下次 %.0f s 后" % (_loc_miss, min(LOCATE_GAP * (2 ** min(_loc_miss, 3)), LOCATE_GAP_MAX)))
                        except Exception as _le:
                            _t_loc = time.time()
                            _loc_miss += 1
                            if verbose:
                                _slog("[scan] 自动找表异常：%s: %s" % (type(_le).__name__, str(_le)[:80]))
                elif verbose and not AUTO_LOCATE:
                    _slog("[scan] 无有效缓存；NRT_NO_SCAN=1 / NRT_AUTO_LOCATE=0（双击 scripts\\一键找表.cmd 手动定位）")
            else:
                cop = NS.find_max_copies(HT.FP1_VAL, verbose=verbose) or []
                if cop:
                    try:
                        import fp_scan as FS
                        real = FS.filter_bases(cop, pid=pid_now) if pid_now else []
                        FS.cand_save(sorted({int(b) for b in real}) or sorted({int(a) - HT.F_FP1 for a in cop}))
                    except Exception:
                        pass
            _COPBUF["cop"] = cop
            _COPBUF["how"] = "cand" if cached else ((locals().get("_how") or "noscan") if NO_SCAN else "scan")
            _COPBUF["t"] = time.time()
            _miss = 0 if cop else (_miss + 1)
            _COPBUF["err"] = None
            _COPBUF["rounds"] = int(_COPBUF.get("rounds") or 0) + 1
        except Exception as e:
            _COPBUF["err"] = "%s: %s" % (type(e).__name__, str(e)[:100])
            cop = []
        # 等到「有人要」或超时。hot 状态下等更久；录制中(pause)无限等。
        _COPBUF["idle"] = round(time.time() - max(t0, _COPBUF.get("t") or t0), 2)
        if _COPBUF.get("pause"):
            wait = None
        elif _cop_hot(cop):
            wait = SCAN_HOT
        elif _miss and not NO_SCAN:
            # ★ 连续无收获 → 指数退避（25/50/100/200 s）。录制时 probe 每拍都喊需求，
            #   若不加这一层，event 恒 set 会让退避形同虚设 —— 所以 wait 取 max()。
            wait = min(SCAN_MIN_GAP * (2 ** min(_miss - 1, 3)), SCAN_BACKOFF_MAX)
        else:
            wait = 5.0 if NO_SCAN else SCAN_IDLE
        # ★ 即使 event 已被 set（录制中每拍 request_scan），也至少等 wait 秒：
        #   这条是「日常采集一开就闪退」的直接防线。
        if _miss and not NO_SCAN:
            end_t = time.time() + wait
            while (not _COPBUF.get("stop")) and time.time() < end_t:
                if ev.wait(timeout=0.5):
                    ev.clear()
                if _COPBUF.get("pause"):
                    break
            wait = 0.0
        if verbose and ((_COPBUF.get("how") != "noscan") or (_COPBUF["rounds"] <= 1)
                        or (_COPBUF["rounds"] % 12 == 0)):
            _slog("[scan] round %d  %d 候选  how=%s  下次等 %s"
                  % (_COPBUF["rounds"], len(cop), _COPBUF.get("how"),
                     "∞(暂停)" if wait is None else "%.1f s" % wait))
        ev.wait(timeout=wait)
        ev.clear()
        ev.clear()


def tables_from_cop(c, cop, want_scene=True):
    """从 fp1 候选地址里筛出真 hp 表，并走 pm→actor→scene 链。

    返回 [{tbl,pm,actor,scene}]，只含「带 pm 且 actor 是 KHPlayerActor」的。

    ★ 2026-12-13 20:4x（慢拍定位）：新增 want_scene。scene 那一步是整个函数
      最贵的部分 —— `c.kname(a)` 内部是 3 次串行 adb 往返（cd_live.py:151-161：
      q8(obj) → q8(k+0x10) → block(n,32)），之后还要再一次 q8(actor+A_SCENE)。
      对局内两张表全命中就是 ~8 次往返 × ~15 ms ≈ 120 ms，而调用方
      `live_collect.probe()` **根本不看 scene**（它只要 pm/actor 去判 self/opp）。
      实测依据：主城态 `tabs=0` 时 pairs 为空、kname 循环压根不进，所以
      tables_from_cop 只有 p50 32.5 ms；而录制中每 5.5 拍就冒出一次 0.23 s 慢拍，
      差额正好是这 ~120 ms。故对「只要 pm」的调用方传 want_scene=False。
      默认 True 保持老行为，`wait_battle_fast` 等需要 scene 的地方不受影响。
    """
    import hp_true as HT
    bases = sorted({int(a) - HT.F_FP1 for a in (cop or [])})
    if not bases:
        return []
    # ★ 批量读（2026-12-13 03:5x）：逐个 read_i32 要 240 ms/拍，批量只要 ~60 ms。
    #   rd.read_i32 遇任一不可读会整批抛，所以用 cd_live 的三级降级器 _i32_batch。
    addrs = []
    for b in bases:
        addrs += [b + HT.F_FP1, b + HT.F_FP2]
    vals = c._i32_batch(addrs)
    ok_g = []
    for i, b in enumerate(bases):
        f1 = vals[2 * i]
        f2 = vals[2 * i + 1]
        if f1 is None or f2 is None:
            continue
        if int(f1) != HT.FP1_VAL or int(f2) != HT.FP2_VAL:
            continue
        ok_g.append(b)
    if not ok_g:
        return []
    # pm 是 64 位：读 lo/hi 两半
    padd = []
    for b in ok_g:
        padd += [b + HT.F_PM, b + HT.F_PM + 4]
    pv = c._i32_batch(padd)
    pairs = []
    for i, b in enumerate(ok_g):
        lo = pv[2 * i]
        hi = pv[2 * i + 1]
        if lo is None or hi is None:
            continue
        pm = (int(lo) & 0xFFFFFFFF) | ((int(hi) & 0xFFFFFFFF) << 32)
        if pm:
            pairs.append((b, pm))
    if not pairs:
        return []
    # actor：pm + P_ACTOR
    aad = []
    for b, pm in pairs:
        aad += [pm + CL.P_ACTOR, pm + CL.P_ACTOR + 4]
    av = c._i32_batch(aad)
    out = []
    for i, (b, pm) in enumerate(pairs):
        lo = av[2 * i]
        hi = av[2 * i + 1]
        actor = 0
        if lo is not None and hi is not None:
            actor = (int(lo) & 0xFFFFFFFF) | ((int(hi) & 0xFFFFFFFF) << 32)
        out.append({"tbl": b, "pm": pm, "actor": actor, "scene": 0})
    # scene 只在 actor 合法时才读（要 kname 校验，成本高，命中通常 ≤2 个）
    # ★ want_scene=False 时整段跳过：省 ~8 次 adb 往返/拍，见函数 docstring。
    for r in (out if want_scene else ()):
        a = r["actor"]
        if not a:
            continue
        try:
            if c.kname(a) != "KHPlayerActor":
                continue
            r["scene"] = c.q8(a + CL.A_SCENE) or 0
        except Exception:
            r["scene"] = 0
    return out


def pms_from_tabs(c, tabs):
    """从 tables_from_cop 的结果里判 self/opp，返回 {'self':pm,'opp':pm} 或 None。

    ★ 2026-12-13 13:3x 新增，实战（PVP）专用。PVP 里 cd_live.resolve 的 scene
      快链与 locate 扫描都会 scan-miss（实测 scan-miss(323)），但 fp1 指纹扫出来
      的 fighter table 自带 pm（tbl+0xC8）。判敌我用 PlayerModel+P_ISMAIN(0x5a0)
      的字节：1=self / 0=opp（与 cd_live._from_scene 同一判据）。

    必要条件：两张表都在「对局真正开始」之后才带 pm —— 实测对局外 pm 全 0。
    """
    import cd_live as CL
    cand = [t for t in (tabs or [])
            if int(t.get("pm") or 0) and int(t.get("actor") or 0)]
    if len(cand) < 2:
        return None
    # ★ 2026-12-13 13:5x 修：单字节读 0x5a0 在 PVP 里**两侧都返回 0**（实测 pm A/B 同为 b"\x00"），
    #   但 i32 读同一地址有判别力（A -> 0x00000000，B -> 0x00010000）。改用 i32，并按「恰好一个非 0」
    #   判 self；两侧都 0（或都非 0）时退回 tab 顺序，并把 how 标出来，让上层日志能看出退化了。
    got = {}
    try:
        addrs = [int(t["pm"]) + CL.P_ISMAIN for t in cand]
        vals = c._i32_batch(addrs)
    except Exception:
        vals = None
    if vals is not None and len(vals) == len(cand) and (sum(1 for v in vals if v) == 1):
        for t, v in zip(cand, vals):
            got["self" if v else "opp"] = int(t["pm"])
    else:
        # 退化：按 fp1 表的发现顺序，第一张当 self。上层必须记录 how='taborder'
        got = {"self": int(cand[0]["pm"]), "opp": int(cand[1]["pm"])}
        got["_how"] = "taborder"
    if got.get("self") and got.get("opp"):
        out = {"self": got["self"], "opp": got["opp"]}
        if got.get("_how"):
            out["how"] = got["_how"]
        return out
    return None


def wait_battle_fast(max_s=600.0, poll=0.25, verbose=True, build=True):
    """零扫描守候对局：静态链 KHGameLevelContext → ... → KHBattleScene → pmgr → 两侧 PlayerModel。

    不再启动任何 fp1/nrthunt 全量扫描线程。返回 dict(ok,t_ready,t_wait,scene,polls,pms,st,how)。
    """
    import static_chain as SC
    t0 = time.time()
    n = 0
    while (time.time() - t0) < max_s:
        n += 1
        rs = SC.locate(verbose=False)
        if rs:
            t_wait = time.time() - t0
            pms = dict(rs["pms"]); pms["how"] = "static"
            scene = int(rs["scene"])
            try:
                import live_read as _LRg
                _LRg.set_pms(pms, scene=scene)
            except Exception:
                pass
            if verbose:
                print("[fast] ★ 静态链就绪：%.2f s（%d 拍）scene=%#x self_pm=%#x opp_pm=%#x 零扫描"
                      % (t_wait, n, scene, pms["self"], pms["opp"]), flush=True)
            out = {"ok": True, "t_wait": t_wait, "pid": rs["pid"], "scene": scene,
                   "polls": n, "cop_n": 0, "how": "static", "pms": pms}
            if build:
                import fast_build as FB
                t1 = time.time()
                try:
                    st = FB.build(verbose=False, pms=pms, scene=scene, cop=[])
                except Exception as e:
                    st = {"ok": False, "why": "%s: %s" % (type(e).__name__, str(e)[:120])}
                st = dict(st or {})
                st.setdefault("ok", bool(st.get("self") and st.get("opp")))
                st["ms_total"] = (time.time() - t1) * 1000.0
                _ST_REFRESH.clear()
                _ST_REFRESH.update(st)
                out["st"] = st
                out["ok"] = bool(st.get("ok"))
                out["t_ready"] = time.time() - t0
                if verbose:
                    print("[fast] build %.0f ms ok=%s hp_src=%s"
                          % (st["ms_total"], st.get("ok"), st.get("hp_src")), flush=True)
            return out
        time.sleep(poll)
    if verbose:
        print("[fast] ✗ %.0f s 内没等到对局（静态链：%s，%d 拍）"
              % (max_s, SC.last_error().get("why"), n), flush=True)
    return {"ok": False, "why": "timeout:" + str(SC.last_error().get("why")), "polls": n}

def _main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wait", type=float, default=0.0,
                    help="守着等对局，最多 N 秒（0 = 只探一次）")
    ap.add_argument("--poll", type=float, default=0.25)
    ap.add_argument("--once", action="store_true", help="只探一次")
    ap.add_argument("--no-build", action="store_true", help="只判在不在对局，不建链")
    ap.add_argument("--fast", action="store_true",
                    help="用 wait_battle_fast（等 hp 表带 pm，实测 enter→ready 7 s）")
    a = ap.parse_args()
    if a.once or a.wait <= 0:
        r = probe(verbose=True)
        print("[probe] %s" % json.dumps(r, ensure_ascii=False))
        if r["ok"] and not a.no_build:
            build_now(verbose=True)
        return 0 if r["ok"] else 1
    if a.fast:
        r = wait_battle_fast(max_s=a.wait, poll=a.poll, build=not a.no_build)
    else:
        r = wait_battle(max_s=a.wait, poll=a.poll, build=not a.no_build)
    if r.get("ok"):
        st = r.get("st") or {}
        print("[probe] ok t_wait=%.2f pid=%s scene=%#x 建链=%.0f ms"
              % (r["t_wait"], r["pid"], r["scene"], st.get("ms_total") or -1))
        return 0
    print("[probe] 失败 %s" % json.dumps({k: v for k, v in r.items() if k != "st"},
                                        ensure_ascii=False))
    return 1


if __name__ == "__main__":
    sys.exit(_main())
