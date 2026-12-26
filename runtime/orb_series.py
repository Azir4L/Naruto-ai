"""奥义点内存定位 v19 —— **时间序列匹配**（利用「状态粘滞」，不需要页级追踪）。

思路来源
========
用户 m11629 的纠正给了我一个此前没用上的关键性质：
  「奥义点不会自动回满，复位和无限火力会使奥义点回满，技能命中会回复一个奥义点」

→ **奥义点是粘滞状态**：只要不开无尽火力、不放奥义、不挨打/不打人，
  它就稳稳停在当前值不动。所以「什么时候变」不需要毫秒级对齐 ——
  只要每一段的**视觉读数确认过**，段内的采样值就是稳定的。

而 soft-dirty（页级脏位）在这台雷电内核上不可用（实测 bit55 恒 0，
开面板狂写内存也是 0 脏页），所以走不了「只扫被写的页」。

方法
====
1. 候选集：全 rw 段扫 int32 ∈ {3, 4}（也收 {0,1}，防「余量」反向编码）→ 约 110 万地址
2. 每个状态段：**先用视觉确认奥义点到达**，再把这 110 万地址整体读一遍（约 2 s）
3. 反复 4→3→4→3…，得到一条「每个地址的时间序列」
4. 只有**序列与视觉确认的序列完全一致**的地址才留下

一个随机的内存槽在 8~10 个采样点上恰好复现 4/3 交替的概率极低，
所以这个判据的假阳性率远低于「单次快照 diff」。

用法
----
    py orb_series.py --collect            # 只收集候选集（84 s，状态不动）
    py orb_series.py --run --cycles 4     # 完整流程（收集 + 4 轮交替）
    py orb_series.py --reuse --cycles 4   # 复用已收集的候选集
"""
import argparse
import json
import os
import time

import numpy as np

import fastshot as F
import nrt_state as S
import panel as P
import relaunch as R

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")
CAND_FILE = os.path.join(MODELS, "orb_cand_i34.npz")
OUT_FILE = os.path.join(MODELS, "orb_series.json")
SUB_BTN = 4
CONFIRM_GAP = 0.16


# ---------------------------------------------------------------- 候选集

def rw_segs(pid, max_mb=1024):
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for ln in txt.splitlines():
        p = ln.split()
        if len(p) < 2 or "w" not in p[1]:
            continue
        a, b = p[0].split("-")
        a, b = int(a, 16), int(b, 16)
        if (b - a) > max_mb * 1048576:
            continue
        out.append((a, b - a))
    return out


def collect(values=(3, 4), max_mb=1024, verbose=True):
    """在**状态稳定**（orbs=4，敌人攻击关、无尽火力关）时扫全段找候选。"""
    pid = S._pid_int()
    rd = S.reader()
    segs = rw_segs(pid, max_mb)
    if verbose:
        print("[collect] pid=%d  rw 段 %d / %.1f MB"
              % (pid, len(segs), sum(n for _, n in segs) / 1048576))

    n, det = read_orbs_stable(4)
    if n != 4:
        raise SystemExit("起点不是 4 点（orbs=%d %s）" % (n, det))
    if verbose:
        print("[collect] orbs=4 已确认 %s" % fmt(det))

    all_addr = []
    t0 = time.time()
    for a, ln in segs:
        try:
            buf, bad = rd.read_block(a, ln)
        except Exception:
            continue
        if bad * 262144 > ln * 0.5:
            continue
        v = np.frombuffer(buf, dtype=np.int32)
        for want in values:
            idx = np.nonzero(v == want)[0]
            if idx.size:
                all_addr.append(a + idx.astype(np.int64) * 4)
        del buf, v
    if all_addr:
        arr = np.concatenate(all_addr)
    else:
        arr = np.zeros(0, dtype=np.int64)
    if verbose:
        print("[collect] 候选 %d 个（值 ∈ %s）/ %.1fs"
              % (arr.size, list(values), time.time() - t0))
    os.makedirs(MODELS, exist_ok=True)
    np.savez_compressed(CAND_FILE, addr=arr.astype(np.uint64), values=np.array(values))
    print("[collect] 写入 %s" % CAND_FILE)
    return arr


def load_cand():
    z = np.load(CAND_FILE)
    return z["addr"].astype(np.int64)


# ---------------------------------------------------------------- 采样

def fmt(det):
    return ["%.2f" % v for v in det]


def read_orbs_stable(expect, tries=14, gap=CONFIRM_GAP):
    """视觉确认：连续两次读数都等于 expect 才算这个状态真的到了。"""
    last = None
    for _ in range(tries):
        st = F.state()
        n = st["orbs"]
        if n == expect and last == expect:
            return n, st["orbs_detail"]
        last = n
        time.sleep(gap)
    st = F.state()
    return st["orbs"], st["orbs_detail"]


def sample(rd, addrs, chunk=480):
    """把 addrs 整体读一遍，返回 int32 ndarray（与 addrs 同序）。"""
    out = np.empty(addrs.size, dtype=np.int32)
    t0 = time.time()
    for i in range(0, addrs.size, chunk):
        part = addrs[i:i + chunk]
        try:
            vals = rd.read_i32([int(x) for x in part])
        except Exception:
            vals = [0] * part.size
        if len(vals) != part.size:
            vals = (list(vals) + [0] * part.size)[:part.size]
        out[i:i + part.size] = np.asarray(vals, dtype=np.int32)
    return out, time.time() - t0


# ---------------------------------------------------------------- 事件

def to_orbs(rd_addrs=None, want=3, act=None, max_round=4):
    """把奥义点从 4 调到 3（替身）或从 3 调回 4（命中）。每步视觉确认。"""
    import nrtnet
    own = act is None
    if own:
        act = nrtnet.ActClient()
    try:
        cur = F.state()["orbs"]
        for _ in range(max_round):
            if cur == want:
                return True, cur
            if want < cur:                      # 替身减点
                P.set_switch(P.SW_ENEMY_ATK, True)
                R.tap(*P.CLOSE)
                time.sleep(0.4)
                before = cur
                t0 = time.time()
                while time.time() - t0 < 6.0:
                    act.send("tap %d" % SUB_BTN)
                    time.sleep(0.07)
                    n = F.state()["orbs"]
                    if n < before:
                        P.set_switch(P.SW_ENEMY_ATK, False)
                        R.tap(*P.CLOSE)
                        cur = n
                        break
                else:
                    P.set_switch(P.SW_ENEMY_ATK, False)
                    R.tap(*P.CLOSE)
            else:                               # 命中涨点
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
                time.sleep(0.3)
                cur = F.state()["orbs"]
        return cur == want, cur
    finally:
        if own:
            act.close()


# ---------------------------------------------------------------- 主流程

def run(cycles=4, reuse=False, chunk=480):
    pid = S._pid_int()
    rd = S.reader()
    import nrtnet
    act = nrtnet.ActClient()

    # 环境归位：无尽火力关、敌人攻击关
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.HUD_RESET, wait=1.4)
    n, det = read_orbs_stable(4)
    print("[init] orbs=%d %s" % (n, fmt(det)))
    if n != 4:
        raise SystemExit("起点不是 4")

    addrs = load_cand() if reuse else collect()
    print("[init] 候选 %d 个" % addrs.size)

    series = []        # 视觉确认过的状态序列
    live = addrs       # 渐进收窄：只读还活着的
    try:
        for c in range(cycles * 2):
            want = 4 if c % 2 == 0 else 3
            if c == 0:
                got = 4
            else:
                ok, got = to_orbs(want=want, act=act)
                if not ok:
                    print("  [cycle %d] 事件未达成（要 %d，实际 %d）→ 停止，不做任何推断"
                          % (c, want, got))
                    break
            n2, det2 = read_orbs_stable(want)
            if n2 != want:
                print("  [cycle %d] 确认失败（%d）→ 停止" % (c, n2))
                break
            series.append(want)
            if live.size == 0:
                print("  [cycle %d] 候选已空，停止" % c)
                break
            vals, dt = sample(rd, live, chunk)
            keep = vals == want
            live = live[keep]
            print("  [cycle %d] orbs=%d 确认 %s  读 %d 个 / %.2fs  → 剩 %d"
                  % (c, want, fmt(det2), vals.size, dt, live.size))
            if live.size and live.size <= 40:
                print("          %s" % ["0x%x" % a for a in live[:20]])
            if live.size == 0:
                print("  => 没有地址在 t=%d 精确等于 %d" % (c, want))
                break
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)
        act.close()

    print("\n=== 结果 ===")
    print("视觉确认的状态序列 %s" % series)
    print("最终存活 %d 个" % live.size)
    rows = ["0x%x" % int(a) for a in live[:120]]
    for r_ in rows[:30]:
        print("  ★ %s" % r_)
    os.makedirs(MODELS, exist_ok=True)
    json.dump({"series": series, "cands": rows, "total": int(live.size)},
              open(OUT_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("写入 %s" % OUT_FILE)
    return rows


def brief(vals):
    """候选值的分布摘要（帮忙判断编码方式）。"""
    u, c = np.unique(vals, return_counts=True)
    pairs = sorted(zip(c.tolist(), u.tolist()), reverse=True)[:4]
    return "值分布 %s" % ["%d×%d" % (cnt, val) for cnt, val in pairs]


def match(seqs, addrs, verbose=True):
    """要求每个地址的**采样值序列**与视觉确认的奥义点序列完全一致。"""
    want = np.array([s[0] for s in seqs], dtype=np.int32)
    cols = np.stack([s[1] for s in seqs], axis=1)      # (N, T)
    if verbose:
        print("  [match] 形状 %s 目标序列 %s" % (cols.shape, want.tolist()))
    ok = np.ones(cols.shape[0], dtype=bool)
    for t in range(want.size):
        ok &= (cols[:, t] == want[t])
        if verbose:
            print("    t=%d 需要 ==%d → 剩 %d" % (t, want[t], int(ok.sum())))
        if ok.sum() == 0:
            break
    return addrs[ok]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--cycles", type=int, default=4)
    args = ap.parse_args()
    pid_check = S._pid_int()
    if not pid_check:
        raise SystemExit("拿不到 pid")
    if args.collect:
        collect()
    elif args.run:
        run(cycles=args.cycles, reuse=args.reuse)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
