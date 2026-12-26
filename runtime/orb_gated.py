"""奥义点内存定位 v18 —— **事件门控**版（用户 m11961 的方法学要求）。

前 17 条路线为什么全灭
======================
不是判据不对，是**采样时事件根本没发生**。举例：
  * 替身只有在「受击窗口」内才触发。tab4 发出去了，但没挨打 → 奥义点没变 →
    快照 A 和 B 其实是同一个状态 → diff 全是噪声，或 0 候选。
  * 开面板调无尽火力会把整个 Lua 堆重建（实测上万槽变动）→ 差分被 UI 噪声淹没。

我之前的代码是「假设事件发生了 → 快照 → diff」。用户指出应该反过来：
**每次读内存前，先确认事件是否实际发生**。

本脚本的三条硬约束
==================
1. **事件必须视觉确认**：每次 `snap()` 之前用 fastshot 读 4 颗橙点，
   值必须等于期望值，且**连续两次读数一致**（排除过渡态/受击闪白）。
2. **全程不碰面板**。实测发现「敌人攻击」开关一旦打开，关掉面板后**仍然生效**
   （self 0.8765 → 0.8464 持续掉血）。所以可以在面板关着的状态下刷替身，
   diff 里不会有任何 UI 重建噪声。
3. **多级阶梯**：4 → 3 → 2 → 1 → 0 每级都确认 + 快照。
   真字段必须**每一级都精确跟随**，这是噪声几乎不可能通过的单射检验。

用法
----
    py orb_gated.py --levels 3        # 降到 3 就停（快，适合先验证流程）
    py orb_gated.py --levels 5        # 4->3->2->1->0 全阶梯（严格）
    py orb_gated.py --find 0x7d...    # 只跟踪某个已知地址做对照
"""
import argparse
import json
import os
import time

import numpy as np

import fastshot as F
import nrt_state as S
import orb_sub_test as T
import panel as P

CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models",
                     "orb_gated.json")
SUB_BTN = 4
CONFIRM_GAP = 0.16          # 两次确认之间的间隔（要跨过受击闪白的 200ms）


# ---------------------------------------------------------------- 事件确认

def read_orbs_stable(expect, tries=12, gap=CONFIRM_GAP):
    """读奥义点，要求**连续两次**读数都等于 expect 才算数。

    受击闪白会把 4 颗点同时压到 0.26~0.29，单次读数不可信（这是此前
    「看起来没掉点」的一半原因）。连续两次一致才算事件真的落地。
    """
    last = None
    for _ in range(tries):
        st = F.state()
        n, det = st["orbs"], st["orbs_detail"]
        if n == expect and last == expect:
            return n, det
        last = n
        time.sleep(gap)
    return last, F.state()["orbs_detail"]


def sub_until(act, want, max_taps=40, gap=0.06, cd=5.2):
    """狂点替身直到奥义点降到 want，**每一步都靠视觉确认**。

    不碰面板（敌人攻击已常驻）。

    ⚠ 替身有 **较长 CD**（`nrt_actions.CD[A.SUB]`，2026-11-12 起是 15.0；
    早先写成 5.0 是「未实测沿用保守值」，实测真值在 7~15 s 之间浮动，
    15 只是上界，见 `nrt_actions.CD[SUB]` 那段长注释）：
    第一次替身生效后，立刻继续点是不会触发的 —— 40 次 tap 全打空就是这么来的。
    所以每次点数真的下降后，必须等满 CD 再继续。
    """
    cur = F.state()["orbs"]
    total = 0
    while cur > want and total < max_taps:
        before = cur
        for k in range(24):                 # 一轮 24 次 tap，约 1.5s
            act.send("tap %d" % SUB_BTN)
            total += 1
            time.sleep(gap)
            if k % 2 == 1:
                cur = F.state()["orbs"]
                if cur < before:            # 这次真的掉点了
                    break
        if cur < before:                    # 等 CD 再进入下一级
            if cur > want:
                time.sleep(cd)
    return cur <= want, cur, total


def hit_until(act, want, max_tries=8):
    """打技能命中涨点（每命中 +1）。同样每步视觉确认。"""
    for k in range(max_tries):
        if F.state()["orbs"] >= want:
            return True, F.state()["orbs"]
        P.summon_enemy()
        time.sleep(0.45)
        base = S.read(validate=False, with_orbs=False)["opp"]["ratio"]
        act.send("tap 1")
        t0 = time.time()
        while time.time() - t0 < 1.6:
            q = S.read(validate=False, with_orbs=False)
            if q and (base - q["opp"]["ratio"]) > 0.0015:
                break
            time.sleep(0.02)
        time.sleep(0.25)
    return F.state()["orbs"] >= want, F.state()["orbs"]


# ---------------------------------------------------------------- 段快照

def rw_segs(pid):
    """列出 rw 段（按大小降序）。"""
    import relaunch as R
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for ln in txt.splitlines():
        p = ln.split()
        if len(p) < 2 or "w" not in p[1]:
            continue
        a, b = p[0].split("-")
        a, b = int(a, 16), int(b, 16)
        name = p[5] if len(p) > 5 else "[anon]"
        out.append((a, b - a, name))
    out.sort(key=lambda x: -x[1])
    return out


def _as_int(v):
    """nrt_state 缓存里的地址可能是 int，也可能是 "0x..." 字符串。"""
    return int(v, 16) if isinstance(v, str) else int(v)


def fighter_seg(pid):
    """fighters（self/opp 血量）所在的那个段 —— 奥义点最可能在这里。"""
    rec = S.load()
    if not rec or "self_cur" not in rec:
        S.locate()
        rec = S.load()
    if not rec or "self_cur" not in rec:
        return None
    lo = _as_int(rec["self_cur"])
    for a, n, nm in rw_segs(pid):
        if a <= lo < a + n:
            return (a, n, nm)
    return None


def snap(rd, seg, confirm_orbs, verbose=True):
    """**确认事件后**才读整段。返回 (bytes, orbs_confirmed)。"""
    n, det = read_orbs_stable(confirm_orbs)
    if n != confirm_orbs:
        raise RuntimeError("事件未发生：期望 orbs=%d，实测 %d %s"
                           % (confirm_orbs, n, ["%.2f" % v for v in det]))
    a, ln, nm = seg
    t0 = time.time()
    buf, bad = rd.read_block(a, ln)
    if verbose:
        print("    [snap] orbs=%d 确认 %s  读 %.1f MB / %.2fs / bad=%d"
              % (confirm_orbs, ["%.2f" % v for v in det], ln / 1048576,
                 time.time() - t0, bad))
    return np.frombuffer(buf, dtype=np.uint8), n


# ---------------------------------------------------------------- 主流程

def scan_state(rd, segs, want, max_seg_mb=512, lua_only=False, verbose=True):
    """在**已确认的某一级奥义点**下，扫全部 rw 段，返回 {seg_lo: np.index_array}。

    流式处理：每个段读完立刻算出候选下标，然后丢掉原始字节。
    这样内存占用 = 单个段大小，总扫描量再大也不会 OOM。

    lua_only=True 时额外要求下一个 int32 == 0（xLua 整数 TValue 布局，
    血量字段就是这个形态）。
    """
    out = {}
    total = 0
    t0 = time.time()
    for a, ln, nm in segs:
        if ln > max_seg_mb * 1048576:
            continue
        try:
            buf, bad = rd.read_block(a, ln)
        except Exception:
            continue
        if bad * 262144 > ln * 0.5:      # 一半以上读不到就跳过
            continue
        v = np.frombuffer(buf, dtype=np.int32)
        idx = np.nonzero(v[: len(v) - 2] == want)[0] if lua_only \
            else np.nonzero(v == want)[0]
        if lua_only:
            idx = idx[v[idx + 1] == 0]
        if idx.size:
            out[a] = idx
            total += idx.size
        del buf, v
    if verbose:
        print("    [scan] orbs=%d  段 %d/%d  候选 %d（%.1f MB / %.1fs）"
              % (want, len(out), len(segs), total,
                 sum(l for _, l, _ in segs if l <= max_seg_mb * 1048576) / 1048576,
                 time.time() - t0))
    return out


def narrow(rd, segs, cand, want, verbose=True):
    """在**已确认的下一级**下，只重读候选所在的段，保留仍然等于 want 的。"""
    segmap = {a: (a, ln, nm) for a, ln, nm in segs}
    out = {}
    total = 0
    for a, idx in cand.items():
        if a not in segmap:
            continue
        lo, ln, nm = segmap[a]
        try:
            buf, bad = rd.read_block(lo, ln)
        except Exception:
            continue
        v = np.frombuffer(buf, dtype=np.int32)
        ok = idx[idx < len(v)]
        keep = ok[v[ok] == want]
        if keep.size:
            out[a] = keep
            total += keep.size
        del buf, v
    if verbose:
        print("    [narrow] orbs=%d  剩 %d 段 / %d 候选" % (want, len(out), total))
    return out


def scan_all(rd, segs, want, lua_only=False, max_seg_mb=1024, verbose=True):
    """在**状态稳定**的前提下扫全部 rw 段，返回 {seg_lo: np.ndarray(下标)}。

    调用前必须保证：敌人攻击已关、不在打斗（否则 83 秒的扫描期间
    角色会挨打/死亡，采集到的不是同一个状态）。
    """
    out = {}
    total = 0
    t0 = time.time()
    for a, ln, nm in segs:
        if ln > max_seg_mb * 1048576:
            continue
        try:
            buf, bad = rd.read_block(a, ln)
        except Exception:
            continue
        if bad * 262144 > ln * 0.5:
            continue
        v = np.frombuffer(buf, dtype=np.int32)
        if lua_only:
            idx = np.nonzero(v[:len(v) - 1] == want)[0]
            idx = idx[v[idx + 1] == 0]
        else:
            idx = np.nonzero(v == want)[0]
        if idx.size:
            out[a] = idx
            total += idx.size
        del buf, v
    if verbose:
        print("    [scan orbs=%d] 命中 %d 段 / %d 候选  %.1fs"
              % (want, len(out), total, time.time() - t0))
    return out


def intersect(rd, segs, A, B, verbose=True, label="∩"):
    """求两次扫描的交集：地址必须**两次都等于各自的目标值**。

    用于两件事：
      * 噪声地板：A、B 都是 orbs=4 → 剩下的就是「状态没变也在抖」的地址
      * 真信号：A 是 4、B 是 3 → 剩下的就是「跟着奥义点走」的地址
    判定只看下标是否同时出现（值已经由两次扫描各自保证）。
    """
    segmap = {a: (a, ln, nm) for a, ln, nm in segs}
    out = {}
    total = 0
    for a, ia in A.items():
        ib = B.get(a)
        if ib is None or a not in segmap:
            continue
        keep = np.intersect1d(ia, ib, assume_unique=True)
        if keep.size:
            out[a] = keep
            total += keep.size
    if verbose:
        print("    [%s] %d 段 / %d 候选" % (label, len(out), total))
    return out


def drop_one(act, cur, want, cd=5.2, max_round=6):
    """把奥义点从 cur 降到 want：**开敌人攻击 → 刷替身 → 立刻关掉**。

    面板只在这一次短窗口里出现，扫描期间保持关闭（否则 UI 重建会污染内存）。
    返回 (达成?, 实际点数)。
    """
    import relaunch as R
    import time as _t
    for rd_ in range(max_round):
        P.set_switch(P.SW_ENEMY_ATK, True)
        R.tap(*P.CLOSE)                # 关面板，但开关保持生效
        _t.sleep(0.5)
        before = F.state()["orbs"]
        for k in range(40):
            act.send("tap %d" % SUB_BTN)
            _t.sleep(0.07)
            if k % 2 == 1:
                n = F.state()["orbs"]
                if n < before:
                    break
        P.set_switch(P.SW_ENEMY_ATK, False)
        R.tap(*P.CLOSE)
        _t.sleep(0.4)
        n = F.state()["orbs"]
        if n <= want:
            return True, n
        if n < cur:
            return False, n           # 只降了一级，交给调用者重算
        _t.sleep(cd)
    return False, F.state()["orbs"]


def run_control(levels=2, max_seg_mb=1024, lua_only=False):
    """**噪声地板对照实验**（这是判断能不能找到字段的关键）。

    流程：
      1. 复位 → 确认 orbs=4 → 关敌人攻击（状态进入静止）
      2. 扫一遍全部 rw 段（A）
      3. 静置 20 秒，什么都不做
      4. 再扫一遍（B）→ A∩B = 「状态没变、地址却在抖」的噪声地板
      5. 短窗口刷替身 → 确认 orbs=3 → 关敌人攻击 → 扫第三遍（C）
      6. A∩C = 4→3 的候选；只有显著高于噪声地板的才值得验证
    """
    pid = S._pid_int()
    segs = [s for s in rw_segs(pid) if s[1] <= max_seg_mb * 1048576]
    print("[control] pid=%d  rw 段 %d 个 / %.1f MB"
          % (pid, len(segs), sum(l for _, l, _ in segs) / 1048576))

    rd = S.reader()
    import nrtnet
    import relaunch as R
    act = nrtnet.ActClient()

    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.HUD_RESET, wait=1.4)
    n, det = read_orbs_stable(4)
    print("[control] 起点 orbs=%d %s" % (n, ["%.2f" % v for v in det]))
    if n != 4:
        raise SystemExit("起点不是 4 点")

    print("[control] A 扫描（orbs=4，敌人攻击关）")
    A = scan_all(rd, segs, 4, lua_only, max_seg_mb)
    print("[control] 静置 20 s")
    time.sleep(20)
    n2, _ = read_orbs_stable(4)
    if n2 != 4:
        print("[control] !! 静置期间状态变了（orbs=%d），噪声地板不可信" % n2)
    print("[control] B 扫描（orbs 仍为 4）")
    B = scan_all(rd, segs, 4, lua_only, max_seg_mb)
    floor = intersect(rd, segs, A, B, label="A∩B 噪声地板")

    ok, n3 = drop_one(act, 4, 3)
    print("[control] 替身降级：%s  实测 orbs=%d" % ("OK" if ok else "未达成", n3))
    C = None
    sig = {}
    if n3 == 3:
        verify, det3 = read_orbs_stable(3)
        print("[control] 确认 orbs=%d %s" % (verify, ["%.2f" % v for v in det3]))
        print("[control] C 扫描（orbs=3）")
        C = scan_all(rd, segs, 3, lua_only, max_seg_mb)
        sig = intersect(rd, segs, A, C, label="A∩C 4→3 信号")
    act.close()

    nf = sum(i.size for i in floor.values())
    ns = sum(i.size for i in sig.values())
    print("\n=== 对照结果 ===")
    print("噪声地板（状态完全没变）: %d 个" % nf)
    print("4→3 信号          : %d 个" % ns)
    if ns == 0:
        print("=> 连噪声地板都过不了，说明没有任何 int32 在 4→3 之间变化")
    elif ns >= nf * 0.5:
        print("=> 信号量接近噪声地板，无法区分（需要更快/更严的采样）")
    else:
        print("=> 信号显著低于噪声地板，值得逐个验证")

    rows = []
    for a, idx in sig.items():
        for i in idx[:40]:
            rows.append("0x%x" % (a + int(i) * 4))
    print("前 %d 个 4→3 候选：%s" % (len(rows), rows[:12]))
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump({"noise_floor": nf, "signal": ns, "cands": rows},
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return {"floor": nf, "signal": ns, "cands": rows}


def run_full(levels=5, lua_only=False, max_seg_mb=512, verbose=True):
    """全 rw 段的事件门控扫描（严格版）。

    每一级都必须**视觉确认奥义点到位**，才允许读内存；
    只有每一级都精确等于奥义点数的地址才留下。
    """
    pid = S._pid_int()
    segs = [s for s in rw_segs(pid) if s[1] <= max_seg_mb * 1048576]
    print("[scan] rw 段 %d 个（<=%d MB），合计 %.1f MB"
          % (len(segs), max_seg_mb, sum(l for _, l, _ in segs) / 1048576))

    rd = S.reader()
    import nrtnet
    import relaunch as R
    act = nrtnet.ActClient()

    R.tap(*P.HUD_RESET, wait=1.2)
    n, det = read_orbs_stable(4)
    if n != 4:
        raise SystemExit("起点 not 4: %d %s" % (n, ["%.2f" % v for v in det]))
    print("[init] orbs=4 已确认 %s" % ["%.2f" % v for v in det])

    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.9)           # ⚠ 面板必须关掉，否则 rw 段里全是 UI 重建噪声

    cand = scan_state(rd, segs, 4, max_seg_mb, lua_only, verbose)
    hist = [4]
    try:
        for lv in range(1, levels):
            want = 4 - lv
            ok, got, taps = sub_until(act, want)
            print("  [level %d] 目标 %d -> %s（实际 %d，%d 次 tap）"
                  % (lv, want, "OK" if ok else "未达成", got, taps))
            if not ok:
                print("  !! 事件未达成，停止")
                break
            n2, det2 = read_orbs_stable(want)
            if n2 != want:
                print("  !! 确认失败（读数 %d），停止" % n2)
                break
            print("    确认 orbs=%d %s" % (n2, ["%.2f" % v for v in det2]))
            cand = narrow(rd, segs, cand, want, verbose)
            hist.append(want)
            if not cand:
                print("  => 此时已无候选")
                break
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)
        act.close()

    total = sum(i.size for i in cand.values())
    print("\n=== 结果 ===")
    print("确认过的阶梯 %s，剩下 %d 段 / %d 个候选" % (hist, len(cand), total))
    rows = []
    for a, idx in cand.items():
        for i in idx[:20]:
            addr = a + int(i) * 4
            rows.append("0x%x" % addr)
            print("  ★ 0x%x" % addr)
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump({"levels": hist, "lua_only": lua_only,
               "cands": rows}, open(CACHE, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("写入 %s" % CACHE)
    return rows


def run(levels=5, dtype="i32", verbose=True):
    pid = S._pid_int()
    seg = fighter_seg(pid)
    if not seg:
        raise SystemExit("找不到 fighter 段")
    print("[seg] 0x%x-0x%x  %.1f MB  %s"
          % (seg[0], seg[0] + seg[1], seg[1] / 1048576, seg[2]))

    rd = S.reader()
    import nrtnet
    act = nrtnet.ActClient()

    # 就位：复位到 4 点，确认连续两次 ==4
    import relaunch as R
    R.tap(*P.HUD_RESET, wait=1.2)
    n, det = read_orbs_stable(4)
    print("[init] orbs=%d %s" % (n, ["%.2f" % v for v in det]))
    if n != 4:
        raise SystemExit("起点不是 4 点，先修环境")

    # 敌人攻击打开后**关掉面板**，之后全程不碰面板
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.9)
    print("[init] 敌人攻击已开、面板已关（实测会持续生效）")

    snaps = {}
    cur = 4
    snaps[cur] = snap(rd, seg, cur, verbose)
    try:
        for lv in range(1, levels):
            want = 4 - lv
            ok, got, taps = sub_until(act, want)
            print("  [level %d] 替身降到 %d：%s（实际 %d，%d 次 tap）"
                  % (lv, want, "OK" if ok else "失败", got, taps))
            if not ok:
                print("  !! 事件未达成，停止（不猜、不降级采样）")
                break
            snaps[want] = snap(rd, seg, want, verbose)
            cur = want
            if want == 0:
                break
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)
        act.close()

    if len(snaps) < 2:
        raise SystemExit("确认到的状态不足 2 个，无法差分")

    print("\n[差分] 已确认状态：%s" % sorted(snaps, reverse=True))
    return diffs(snaps, dtype=dtype, seg=seg, verbose=verbose)


def diffs(snaps, dtype="i32", seg=None, verbose=True, top=40):
    """在**全部已确认状态**上求「每级都精确跟随」的地址。"""
    levels = sorted(snaps, reverse=True)          # 4,3,2,1,0
    arrs = [snaps[k][0] for k in levels]
    width = {"i8": 1, "u8": 1, "i16": 2, "u16": 2, "i32": 4, "u32": 4,
             "f32": 4, "f64": 8}[dtype]
    npdt = {"i8": np.int8, "u8": np.uint8, "i16": np.int16, "u16": np.uint16,
            "i32": np.int32, "u32": np.uint32, "f32": np.float32,
            "f64": np.float64}[dtype]

    # 用第一个状态的值作为判据：值必须**正好等于奥义点数**
    n0 = len(arrs[0]) // width
    base = np.frombuffer(arrs[0][:n0 * width].tobytes(), dtype=npdt)
    want0 = levels[0]
    idx = np.nonzero(base == want0)[0]
    print("  [%s] A(orbs=%d) 值==%d 的位置 %d 个" % (dtype, want0, want0, idx.size))

    for lv in levels[1:]:
        if idx.size == 0:
            break
        b = np.frombuffer(arrs[levels.index(lv)][:n0 * width].tobytes(),
                          dtype=npdt)[idx]
        keep = b == lv
        print("  [%s] -> orbs=%d 之后剩 %d" % (dtype, lv, int(keep.sum())))
        idx = idx[keep]

    out = []
    for i in idx[:top]:
        off = int(i) * width
        addr = (seg[0] + off) if seg else off
        nbr = [int(x) for x in
               np.frombuffer(arrs[0][max(0, off - 16):off + 32].tobytes(),
                             dtype=np.int32)[:12]]
        out.append({"addr": "0x%x" % addr, "off": "0x%x" % off, "nbr": nbr})
        print("    ★ 0x%x (off 0x%x) 邻居 %s" % (addr, off, nbr))

    if not out:
        print("  => 没有地址在每一级都精确等于奥义点数")

    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump({"levels": levels, "dtype": dtype,
               "seg": ("0x%x" % seg[0]) if seg else None,
               "cands": out}, open(CACHE, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("  候选写入 %s" % CACHE)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", type=int, default=5,
                    help="降到第几级（5 = 4->3->2->1->0 全阶梯）")
    ap.add_argument("--dtype", default="i32",
                    choices=["i8", "u8", "i16", "u16", "i32", "u32", "f32", "f64"])
    ap.add_argument("--full", action="store_true", help="扫全部 rw 段（严格版）")
    ap.add_argument("--lua", action="store_true", help="额外要求下一 int32==0")
    ap.add_argument("--max-seg-mb", type=int, default=512)
    ap.add_argument("--control", action="store_true",
                    help="噪声地板对照实验（先跑这个）")
    args = ap.parse_args()
    if args.control:
        run_control(levels=args.levels, max_seg_mb=args.max_seg_mb,
                    lua_only=args.lua)
    elif args.full:
        run_full(levels=args.levels, lua_only=args.lua,
                 max_seg_mb=args.max_seg_mb)
    else:
        run(levels=args.levels, dtype=args.dtype)


if __name__ == "__main__":
    main()
