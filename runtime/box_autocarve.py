# -*- coding: utf-8 -*-
"""box_autocarve.py —— 框表自动补齐（覆盖所有角色 + 所有通灵/密卷）

════════════════════════════════════════════════════════════════════════
为什么需要（2026-11-13，老板要求「必须适配所有角色，所有通灵/密卷」）
════════════════════════════════════════════════════════════════════════
原来只有「道具」那条路会自动 carve（item_live._auto_carve），
**玩家角色没有** —— 换一个没见过的角色（如 90248_p）框表就缺失，
面板显示「无该忍者框表」，采样率掉到 9 Hz。

本模块提供统一入口，玩家和道具共用：

    ensure(p, actor, resid, cc=None)   ← 有表直接用；没表就后台挖
    ensure_sync(p, actor, resid)       ← 同步挖（命令行预热用）
    missing()                          ← 列出当前缺表的 resID

设计要点：
  · **单线程队列**：carve 一个 actor 要读几百个 box（5~30 s），
    并发挖会把 nrtread 连接打满，反而更慢。这里用一个后台 worker
    顺序处理，永不并发。
  · **失败也记账**：某些 actor 的 actorData 结构不同（挖不出 clip），
    记进 _FAILED 不再重试，避免每帧刷屏。
  · **落盘即生效**：挖完写 `models/box_tables/boxes_<resid>.json`，
    并清掉 `box_live._CACHE` 里的 None 占位，下一拍就能 load 到。
  · **不阻塞主循环**：ensure() 只是入队，立即返回。
════════════════════════════════════════════════════════════════════════
"""
import json
import os
import queue
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import box_live as B  # noqa: E402

MODELS = os.path.join(os.path.dirname(HERE), "models")
BOXDИR = None  # 兼容占位（避免 lint 抱怨），真实值见 _boxdir()


def _boxdir():
    d = getattr(B, "BOXDIR", None) or os.path.join(MODELS, "box_tables")
    os.makedirs(d, exist_ok=True)
    return d


# ---------------------------------------------------------------- 状态
_Q = queue.Queue()
_WORKER = {"th": None, "n": 0, "cur": None, "err": None}
_PENDING = set()      # 已入队/正在挖
_FAILED = set()       # 挖过但连续失败 ≥3 次（不再重试）
_DONE = set()         # 挖成功
# ★ 2026-11-15：失败计数。0 clip 属临时状态（换人瞬间 actor 未就绪），
#   允许反复重试；只有连续 3 次异常才进 _FAILED。
_NFAIL = {}
_LOCK = threading.Lock()


def _log(msg):
    print("[autocarve] %s" % msg, flush=True)


def _worker():
    while True:
        try:
            p, actor, resid = _Q.get()
        except Exception:
            continue
        # ★★★ 2026-11-15：不再用 `_DONE` 提前跳过 —— stale 重挖时调用方
        #   已把 _DONE 摘掉，这里若再判一次反而会漏执行。
        #   去重完全靠 _PENDING（ensure 里已在锁内保证不重复入队）。
        _WORKER["cur"] = resid
        t0 = time.time()
        try:
            import carve_boxes as C
            # ★★★ 2026-11-15 修（老板「又换忍者又没有框」）—— **真因在这**
            # ══════════════════════════════════════════════════════════════
            # 入队时传进来的 `p` 可能是 None（sweep_one 走 A.pid(fast=True)，
            # 面板刚启动/刚恢复时 _PIDC 还没写）。此处**必须在 worker 里补一次**，
            # 因为 worker 是后台线程，允许等 adb 一下（ms 级），不挡界面。
            #
            # 原来没有这一步：p=None → A._fq64(None, addr) 全返回 None
            #   → 逐 clip 跳过 → **静默返回 []** → 上层只看到「0 clip」
            #   → 反复重试：日志实测 `[autocarve] 90117 0 clip（第 1..8 次）`
            #   → 新忍者永远没有框表 = 无受击框、无伤害判定框。
            # ══════════════════════════════════════════════════════════════
            if not p:
                import addr_live as _A
                p = _A.pid(soft=True) or _A.pid(fast=True)
                if not p:
                    raise RuntimeError("worker: 取不到 pid，稍后重试")
                _log("%s 入队时 pid 为空，worker 补取到 %s" % (resid, p))
            clips = C.carve_actor(p, actor, verbose=False)
            if not clips:
                # ★★★ 2026-11-15：**0 clip 是临时状态，绝不能进 _FAILED**。
                #   换忍者瞬间 actorData 可能还没挂上 clips（实测 90469 第一次
                #   挖 0 clip，1 秒后同一 actor 挖到 111 clip）。
                #   进 _FAILED 就永久封锁 → 新忍者永远无框表 = 无受击框/无攻击框。
                with _LOCK:
                    _NFAIL[resid] = _NFAIL.get(resid, 0) + 1
                    _nf = _NFAIL[resid]
                _log("%s 0 clip（第 %d 次，下次重试）" % (resid, _nf))
                continue
            path = os.path.join(_boxdir(), "boxes_%s.json" % resid)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(clips, f, ensure_ascii=False)
            nf = sum(len(c["frames"]) for c in clips)
            nb = sum(1 for c in clips for f2 in c["frames"] if f2["box"])
            with _LOCK:
                _DONE.add(resid)
            # 清掉缓存里的 None 占位，让下次 load 读到新文件
            try:
                B._CACHE.pop(resid, None)
            except Exception:
                pass
            _log("%s 完成：%d clip / %d 帧 / %d 带框，%.1f s"
                 % (resid, len(clips), nf, nb, time.time() - t0))
        except Exception as e:
            # ★★★ 2026-11-15 修（老板报「换忍者后没有受击框/伤害框」）
            # ══════════════════════════════════════════════════════════════
            # 原来这里无条件 `_FAILED.add(resid)` —— **一次失败就永久封锁**。
            # 换忍者时 actor 正在重建，carve 必拿到 0 clip（实测日志）：
            #     [autocarve] 90469 缺表 → 入队后台挖
            #     [autocarve] 90469 失败（0 clip）
            # 之后 `_FAILED` 里永久有它 ⇒ ensure() 直接 return False
            # ⇒ **再也不会重挖** ⇒ 新忍者的框永远是 None ⇒ 面板无框。
            #
            # 修法：失败分两类
            #   · 0 clip   = **临时性**（actor 半失效 / 还在加载）
            #                → 只记失败次数，**不进 _FAILED**，允许下轮重试
            #   · 抛异常   = 可能真坏了 → 进 _FAILED，但保留 3 次机会
            # ══════════════════════════════════════════════════════════════
            with _LOCK:
                _NFAIL[resid] = _NFAIL.get(resid, 0) + 1
                if _NFAIL[resid] >= 3:
                    _FAILED.add(resid)
            _log("%s 异常(%d/3)：%s" % (resid, _NFAIL.get(resid, 0), e))
        finally:
            _PENDING.discard(resid)
            _WORKER["cur"] = None
            _WORKER["n"] += 1


def _ensure_worker():
    if _WORKER["th"] is not None and _WORKER["th"].is_alive():
        return
    _WORKER["th"] = threading.Thread(target=_worker, daemon=True,
                                     name="box-autocarve")
    _WORKER["th"].start()


# ---------------------------------------------------------------- 对外
def has_table(resid):
    """磁盘上是否已有该 resID 的框表。"""
    if not resid:
        return False
    return os.path.exists(os.path.join(_boxdir(), "boxes_%s.json" % resid))


# ★★★ 2026-11-15 新增（老板报「傀儡忍者放技能丢受击框」）
# ══════════════════════════════════════════════════════════════════════
# 真因：**clip 是懒加载的**。
#   首次 carve 时内存里只有基础动作（idle/move/attack16…），技能 clip
#   （skill_B_1 / Ultra_kill_* / Call / reel）要等**第一次释放该技能**
#   才被加载进 actorData.clips。
#   ⇒ 落盘的框表永久停在 14 个 clip，放技能时 clip 名查不到
#     ⇒ `B.at()` 走「该 clip 未收录」→ atk/hurt 全空 → **受击框消失**。
#
# 实测（90078_p，老板当前傀儡忍者）：
#   磁盘 14 个 clip（截断在 attack2）
#   实时 26 个 clip（多出 skill_B_1 / Ultra_kill_1~3 / Call / reel / double…）
#   重挖后 skill_B_1 → 21 帧 / 11 帧带受击框 ⇒ 问题消失。
#
# 所以 has_table 不能只判「文件在不在」，必须判「**够不够全**」。
# ══════════════════════════════════════════════════════════════════════
def table_stale(p, actor, resid, slack=2):
    """磁盘框表是否**不完整**（内存里的 clip 比落盘的多）。

    返回 True = 需要重挖；False = 足够全 / 无法判定（读不到就当作不陈旧，
    避免每次 sweep 都把可靠的旧表重挖一遍）。

    成本：2 次快通道读 + 一次 List 枚举 ≈ 1~3 ms。
    """
    import addr_live as A
    if not resid or not actor or not p:
        return False
    path = os.path.join(_boxdir(), "boxes_%s.json" % resid)
    if not os.path.exists(path):
        return False          # 缺表由 has_table 那条路处理
    try:
        import json
        with open(path, "r", encoding="utf-8") as f:
            disk = json.load(f)
        n_disk = len(disk)
        # 内存里 clip 的真实数量
        ad = A._fq64(p, actor + 0x70, nowait=True)      # ACTOR_DATA
        if not ad or ad < 0x1000:
            return False
        lp = A._fq64(p, ad + 0x130, nowait=True)        # AD_CLIPS_LIST
        if not lp or lp < 0x1000:
            return False
        items = A._fq64(p, lp + 0x10, nowait=True)
        _nv = A._fast_read_i32(p, [lp + 0x18])
        n_live = _nv[0] if _nv else 0
        if not items or items < 0x1000 or not (0 < n_live < 256):
            return False
        # 内存比磁盘多出 slack 个以上 ⇒ 确实懒加载了新 clip
        return n_live > n_disk + slack
    except Exception:
        return False


def ensure(p, actor, resid, cc=None, stale=False):
    """确保有框表。没有就**后台**挖，立即返回 False（本次无表）。

    返回 True = 已有表可用；False = 缺表，已入队后台挖。

    `stale=True`：调用方已判定磁盘表**不完整**（table_stale），
    即使文件存在也强制重挖一次。★ 2026-11-15 老板报「放技能丢受击框」。
    """
    if not resid or not actor:
        return False
    # ★ 2026-11-15：pid 为空时**别入队** —— 入队也只会挖 0 clip，
    #   白占队列并让日志刷屏「0 clip 下次重试」。
    if not p:
        _log("%s 缺表但 pid 为空，跳过本轮" % resid)
        return False
    # 先看内存缓存（B.load 内部也有缓存，但 None 会被反复重试，这里直接查文件）
    if not stale and (resid in _DONE or has_table(resid)):
        return True
    if stale:
        # ★ 重挖：必须把「已完成」标记摘掉，否则 _worker 开头那条
        #   `if resid in _DONE: continue` 会直接把任务丢掉。
        with _LOCK:
            _DONE.discard(resid)
            _FAILED.discard(resid)
    with _LOCK:
        if resid in _FAILED or resid in _PENDING:
            return False
        _PENDING.add(resid)
    _ensure_worker()
    _Q.put((p, actor, resid))
    _log("%s 缺表 → 入队后台挖（当前队列 %d）" % (resid, _Q.qsize()))
    return False


def ensure_sync(p, actor, resid):
    """同步挖（命令行预热 / 首次进战斗用）。返回是否成功。"""
    if not resid or not actor:
        return False
    if has_table(resid):
        return True
    try:
        import carve_boxes as C
        clips = C.carve_actor(p, actor, verbose=True)
        if not clips:
            with _LOCK:
                _FAILED.add(resid)
            return False
        path = os.path.join(_boxdir(), "boxes_%s.json" % resid)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(clips, f, ensure_ascii=False)
        with _LOCK:
            _DONE.add(resid)
        try:
            B._CACHE.pop(resid, None)
        except Exception:
            pass
        _log("%s 同步完成：%d clip" % (resid, len(clips)))
        return True
    except Exception as e:
        with _LOCK:
            _FAILED.add(resid)
        _log("%s 同步失败：%s" % (resid, e))
        return False


def status():
    return {
        "queue": _Q.qsize(),
        "pending": sorted(_PENDING),
        "done": sorted(_DONE),
        "failed": sorted(_FAILED),
        "current": _WORKER["cur"],
        "workers_done": _WORKER["n"],
        "err": _WORKER["err"],
    }


def missing(p=None):
    """列出当前场景里缺框表的 resID（需要 st）。"""
    import addr_live as A
    import item_live as IT
    st = A._load()
    # ★ 2026-11-15：fast 可能返回 None（_PIDC 未初始化）→ 退到 st.pid。
    #   本函数被 Tk 主线程调用，绝不能用会走 adb 的 A.pid()。
    p = p or A.pid(fast=True) or st.get("pid")
    out = []
    for side in ("self", "opp"):
        rid = (st.get(side) or {}).get("resID")
        if rid and not has_table(rid):
            out.append(("player", rid))
    try:
        sc = st.get("scene")
        acts = IT.all_actors(p, sc) if sc else []
        players = {(st.get("self") or {}).get("actor"),
                   (st.get("opp") or {}).get("actor")}
        for a in acts:
            if a in players or not a:
                continue
            rid = A._fstr(p, A._fq64(p, a + 0x80) or 0)
            if rid and not has_table(rid):
                out.append(("item", rid))
    except Exception as e:
        out.append(("error", str(e)))
    return out


def sweep(p=None):
    """把当前场上所有缺表的 resID 全部入队。返回入队数量。"""
    import addr_live as A
    import item_live as IT
    st = A._load()
    # ★ 2026-11-15：同上 —— fast 拿不到就退到 st.pid（零 adb）。
    p = p or A.pid(fast=True) or st.get("pid")
    n = 0
    for side in ("self", "opp"):
        d = st.get(side) or {}
        rid, actor = d.get("resID"), d.get("actor")
        if rid and actor and ensure(p, actor, rid):
            n += 0
        elif rid and actor:
            n += 1
    try:
        sc = st.get("scene")
        acts = IT.all_actors(p, sc) if sc else []
        players = {(st.get("self") or {}).get("actor"),
                   (st.get("opp") or {}).get("actor")}
        for a in acts:
            if a in players or not a:
                continue
            rid = A._fstr(p, A._fq64(p, a + 0x80) or 0)
            if rid and not has_table(rid):
                ensure(p, a, rid)
                n += 1
    except Exception:
        pass
    return n


def sweep_one(p=None):
    """只入队**一个**缺表 resID（HUD 限流用）。

    返回被入队的 resID（None = 没有缺表 / 已在队列里）。
    ★ 为什么只挖一个：carve 一个角色 30~40 s，期间设备带宽被吃满，
      HUD 采样会明显变慢。一次一个 + 60 s 冷却，能保证面板始终流畅。
    """
    import addr_live as A
    import item_live as IT
    try:
        st = A._load()
        # ★★★ 2026-11-15：must be fast —— 本函数会被 **Tk 主线程** 调用
        #   （hud._autocarve_sweep），A.pid() 走 adb 最坏 180 秒，
        #   Tk 主线程一堵，整个界面当场冻死（连 Esc 都没反应）。
        #   线程栈实证：MainThread → _autocarve_sweep → AC.missing() → A.pid()。
        # ★★★ 2026-11-15 续修（老板「又换忍者又没有框」）：**fast=True 会返回 None**。
        #   面板进程里 _PIDC 可能还没被首次写入（或刚重启），此时
        #   `p = A.pid(fast=True)` → None ⇒ carve_actor(None, ...) 读不到内存
        #   ⇒ 每次 0 clip ⇒ 无限重试（实测日志连报 8 次"0 clip 下次重试"）。
        #   修法：fast 拿不到就退到 st 里的 pid（磁盘缓存，零 adb），
        #        再拿不到才用 soft 探测（单次、短超时，~7 s 上限）。
        p = p or A.pid(fast=True) or st.get("pid") or A.pid(soft=True)
    except Exception:
        return None
    if not p:
        # 连 pid 都拿不到：挖不了，直接放弃本轮（下一轮 sweep 会再试）
        return None
    # 先看玩家（更重要）
    for side in ("self", "opp"):
        d = st.get(side) or {}
        rid, actor = d.get("resID"), d.get("actor")
        if not rid or not actor:
            continue
        if not has_table(rid):
            if ensure(p, actor, rid):
                continue
            return rid
        # ★★★ 2026-11-15：表存在但**不完整**（技能 clip 懒加载后才出现）
        #   ⇒ 也要重挖。否则放技能时受击框永远缺失（老板报的问题）。
        if table_stale(p, actor, rid):
            if ensure(p, actor, rid, stale=True):
                continue
            return rid
    # 再看道具
    try:
        sc = st.get("scene")
        acts = IT.all_actors(p, sc) if sc else []
        players = {(st.get("self") or {}).get("actor"),
                   (st.get("opp") or {}).get("actor")}
        for a in acts:
            if a in players or not a:
                continue
            rid = A._fstr(p, A._fq64(p, a + 0x80) or 0)
            if rid and not has_table(rid):
                if ensure(p, a, rid):
                    continue
                return rid
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- CLI
def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--sweep", action="store_true", help="把场上缺表的全入队")
    ap.add_argument("--missing", action="store_true", help="只列出缺表")
    ap.add_argument("--sync", default=None, help="同步挖指定 resID")
    ap.add_argument("--wait", type=float, default=0.0,
                    help="sweep 后等待秒数（等后台挖完）")
    a = ap.parse_args()

    if a.missing:
        m = missing()
        if not m:
            print("[autocarve] 全部都有框表")
        for kind, rid in m:
            print("  缺表 %-8s %s" % (kind, rid))
        return

    if a.sync:
        import addr_live as A
        st = A._load()
        p = A.pid()
        for side in ("self", "opp"):
            d = st.get(side) or {}
            if d.get("resID") == a.sync:
                ok = ensure_sync(p, d.get("actor"), a.sync)
                print("同步挖 %s → %s" % (a.sync, "成功" if ok else "失败"))
                return
        print("当前场上没有 resID=%s 的 actor" % a.sync)
        return

    if a.sweep:
        n = sweep()
        print("[autocarve] 入队 %d 个" % n)
        if a.wait > 0:
            t0 = time.time()
            while time.time() - t0 < a.wait:
                st = status()
                if st["queue"] == 0 and not st["current"]:
                    break
                print("  队列 %d 当前 %s 完成 %d 失败 %d"
                      % (st["queue"], st["current"],
                         len(st["done"]), len(st["failed"])), flush=True)
                time.sleep(2.0)
        print("[autocarve] 结束：", status())


if __name__ == "__main__":
    main()
