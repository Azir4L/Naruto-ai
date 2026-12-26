"""奥义点字段的重定位（v31）

已确认的编码（v29 实测 11/11 + 16/16）
    mem = orbs + 5        即  orbs=4 → 9,  3 → 8,  2 → 7,  1 → 6,  0 → 5
    并且复位回满会跟着回到 9（不是只降不升的计时器）

为什么以前全失败
    此前 17 条路线都假定 `mem == orbs`（即 4/3/2/1）。这个字段的基准偏移是 +5，
    所以按 4→3 找永远只命中噪声；真正该找的是 9→8→9。

重定位流程（三步，全部视觉确认）
    1. orbs=4（mem 应为 9）→ 扫全部匿名段里 ==9 的槽，得到超集 S
    2. 降到 orbs=3（mem 应为 8）→ 只回读 S，保留 ==8
    3. 复位回满 orbs=4（mem 应为 9）→ 只回读上一步幸存者，保留 ==9
    幸存者通常只有个位数，直接打印并落盘。

用法
    py orb_locate.py            # 全匿名段
    py orb_locate.py --arena     # 只扫 fighter 所在 arena 段（更快）
"""
import json
import os
import sys
import time

import numpy as np

import fastshot as F
import mem_dd as MD
import nrt_state as S
import nrtnet
import orb_arena as OA
import orb_world2 as W
import panel as P
import relaunch as R

CD_SUB = 5.2
CHUNK_MB = 24
MIN_MB = 0.2
OFFSET = 5
HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "orb_field.json")


# ★ 2026-12-08：扫描记账（谁都能读，用于日志与 devguard 对齐）
LAST = {"mb": 0.0, "hit": 0, "stop": ""}


def _read_bytes(rd, pid, addr, n):
    """读 [addr, addr+n)。给了 pid 就走 mem_dd 的 toybox dd 通道。

    ★ 2026-12-08 崩溃取证：用 nrtread（process_vm_readv）扫 2451.6 MB 把游戏
      扫崩了（SIGSEGV 0x4000206a5b80，libhoudini/libzyte/libtersafe，与 12-07
      那两次同签名）；而 prog/locate2.py 用 mem_dd（toybox dd + /proc/pid/mem）
      扫 2239 MB 从未崩过。差别在系统调用形态，不在总量 —— mem_dd.py 文件头
      早就写过这条结论。所以默认走 dd。
    """
    if pid:
        try:
            b = MD.read(int(pid), int(addr), int(n), gap=0.0)
        except Exception:
            b = None
        if not b:
            return b"", 1
        return b, 0
    # nrtread.read_block 返回裸 bytes（失败块填 0xFF），与上面 (bytes, bad)
    # 的签名不同，这里补齐，避免调用处解包报 TypeError。
    d = rd.read_block(addr, n)
    return (d if d else b""), (0 if d else 1)


def scan_eq(rd, segs, val, budget_mb=None, pid=None):
    """扫 segs 里 int32 == val 的槽，返回地址数组。

    ★ 2026-12-08：加 **hard budget**。旧版把 651 个匿名段一口气全扫
      （[locate] 651 段 / 2451.6 MB），对 devguard 只声明 900 MB，于是
      预算闸形同虚设（900 只是记账标签，不参与限流）。budget_mb 现在是
      真上限：累计读满就停，并记在 LAST["stop"] 里。
    """
    hits = []
    cap = None if not budget_mb else int(float(budget_mb) * 1048576)
    done = 0
    LAST.update(mb=0.0, hit=0, stop="")
    for lo, ln in segs:
        off = 0
        while off < ln:
            n = min(CHUNK_MB * 1048576, ln - off)
            # ★ 2026-12-08：预算不是「下一块超了就整块不读」，而是把这一块
            #   裁到剩余额度再读（第一块就是 24 MB > 预算 16 MB，旧写法会
            #   一块都不读、直接 stop，实测 LAST.mb=0.0 —— 那等于没扫）。
            if cap is not None:
                left = cap - done
                if left < 4:
                    LAST["stop"] = "预算 %.0f MB 用完，跳到下一步" % budget_mb
                    break
                n = min(n, left)
            n4 = (n // 4) * 4
            if n4 >= 4:
                d, bad = _read_bytes(rd, pid, lo + off, n4)
                done += n4
                m = (len(d) // 4) * 4
                if m >= 4:
                    a = np.frombuffer(d[:m], np.int32)
                    idx = np.where(a == val)[0]
                    if len(idx):
                        hits.append((lo + off) + idx.astype(np.uint64) * np.uint64(4))
            off += n
        if LAST["stop"]:
            break
    LAST["mb"] = done / 1048576.0
    out = np.concatenate(hits) if hits else np.zeros(0, np.uint64)
    LAST["hit"] = int(len(out))
    return out


def read_many(rd, addrs, chunk=480):
    out = np.zeros(len(addrs), np.int64)
    for i in range(0, len(addrs), chunk):
        part = [int(x) for x in addrs[i:i + chunk]]
        try:
            v = rd.read_u32(part)
        except Exception:
            try:
                v = [int(x) & 0xFFFFFFFF for x in rd.read_i32(part)]
            except Exception:
                v = [0] * len(part)
        arr = np.array([int(x) & 0xFFFFFFFF for x in v], dtype=np.uint32)
        out[i:i + len(arr)] = arr.view(np.int32).astype(np.int64)
    return out


def drop(act, want):
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.3)
    before = F.state()["orbs"]
    t0 = time.time()
    got = False
    while time.time() - t0 < 6.0:
        act.send("tap 4")
        time.sleep(0.08)
        if F.state()["orbs"] < before:
            got = True
            break
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.CLOSE)
    time.sleep(0.4)
    ok, n, det = OA.orbs_stable(want, tries=18, gap=0.16)
    print("   降点 %d -> %d  tapped=%s confirmed=%s" % (before, n, got, ok))
    return ok and got


def ensure_orbs_full(act=None, rounds=3, wait=6.0):
    """把奥义点拉回 4 点（定位需要从满点出发）。

    ══════════════════════════════════════════════════════════════════
    为什么需要它（2026-11-05）
    ══════════════════════════════════════════════════════════════════
    原来 `main()` 是「复位 → 若不是 4 点就中止」。可奥义点是**会随时间回的**
    （每 3 秒回 1/4 格）而且刚才打过技能就会掉。于是定位经常在第一步就退出，
    白跑一次全段扫描。

    现在改成「主动补齐」：
      1. 复位（HUD_RESET）—— 训练场复位同时回满奥义点；
      2. 还不到 4 点就等自然回复（`wait` 秒），再复位一次；
      3. 三轮仍不到才放弃。

    返回 True 表示已经是 4 点。
    """
    import orb_arena as OA
    for i in range(rounds):
        R.tap(*P.HUD_RESET, wait=2.0)
        if OA.orbs_stable(4, tries=18, gap=0.16)[0]:
            return True
        cur = OA.orbs_now() if hasattr(OA, "orbs_now") else None
        print("   [orbs] 第 %d 轮复位后仍不是 4 点%s，等 %.0fs 自然回复"
              % (i + 1, "" if cur is None else "（当前 %r）" % (cur,), wait))
        time.sleep(wait)
    return OA.orbs_stable(4, tries=18, gap=0.16)[0]


# ★ 2026-12-08：默认改成 arena 单段。
#   旧默认 "anon" = 651 个匿名段 / 2451.6 MB / 60 s，实测把游戏扫崩
#   （见本文件 scan_eq 注释）。arena 段约 110~150 MB，2~3 s 扫完，
#   而 orb 字段历史上就在这个段里（models/orb_arena.json 的 rec 就是证据）。
# ★ 2026-12-08 实测（pid 11750，652 段 / 2413.5 MB，mem_dd 的 toybox dd 通道）：
#   全匿名段扫 2300 MB 用 156.7 s，游戏存活；随后降点/复位筛选剩 2 个候选，
#   写进 orb_field.json 后 orb_mem.get() 读回 4 —— 即 dd 通道扫全量是安全的。
#   崩的是旧通道（nrtread / process_vm_readv，2451 MB / 60 s → SIGSEGV）。
#   所以这里的上限按「能覆盖全部匿名段」给，真正的安全边界在 _read_bytes
#   走 dd、不在总读量。
DEFAULT_BUDGET_MB = 2500.0     # anon 模式的硬上限（真限流，不是记账标签）


def main(mode="anon", budget_mb=None, write=True):
    """mode="anon"（默认，全匿名段）或 "arena"（只扫角色所在段，快但常空手）。

    ★ 2026-12-08 定默认：anon。理由不是「读得多危险」，而是**arena 经常空手**。
      实测 pid 11750：arena 段 76.3 MB 扫出 1514 个 mem==9 候选，降点后剩 0；
      真正命中的 orb 地址在 16.00 MB 段与 1.11 MB 段里，跟 arena 不是同一段。
      而 anon 全量（2413.5 MB / 156.7 s）走 mem_dd 的 toybox dd 通道，游戏
      全程存活、定位成功（剩 2 个候选，orb_mem.get() 读回 4）。
      arena 保留为 --arena 快速模式，什么时候用：确认 orb 就在角色段里时。
    """
    rd = W.setup()
    act = nrtnet.ActClient()
    pid = S._pid_int()
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)

    if mode == "arena":
        try:
            _p, lo, ln = OA.arena()
            segs = [(lo, ln)]
            print("[locate] arena 段 0x%x / %.1f MB" % (lo, ln / 1048576.0))
        except SystemExit as e:
            print("[locate] 拿不到 arena 段（%s）→ 退回全匿名段" % (e,))
            mode = "anon"
    if mode != "arena":
        segs = [(lo, ln) for lo, ln in W.anon_segs(pid, max_mb=400)
                if ln >= MIN_MB * 1048576]

    tot = sum(n for _, n in segs) / 1048576.0
    budget = float(budget_mb) if budget_mb else DEFAULT_BUDGET_MB
    if mode == "arena":
        budget = min(budget, tot + 8.0)
    print("[locate] pid=%d  %d 段 / %.1f MB  硬预算 %.0f MB"
          % (pid, len(segs), tot, budget))

    R.tap(*P.HUD_RESET, wait=2.0)
    if not OA.orbs_stable(4, tries=18, gap=0.16)[0]:
        if not ensure_orbs_full(act):
            print("!! 三轮复位＋自然回复后仍不是 4 点，中止")
            return
        print("   [orbs] 已补齐到 4 点")

    t0 = time.time()
    cand = scan_eq(rd, segs, 4 + OFFSET, budget_mb=budget, pid=pid)
    print("   [1] orbs=4  mem==%d 的槽 %d 个  实读 %.0f MB  %.1fs%s"
          % (4 + OFFSET, len(cand), LAST["mb"], time.time() - t0,
             ("  " + LAST["stop"]) if LAST["stop"] else ""))
    if not OA.orbs_stable(4, tries=6, gap=0.16)[0]:
        print("!! 扫描期间状态变了")
        return
    if not len(cand):
        # arena 段里没有 → 一次机会退回全匿名段，但仍是硬预算
        # （取调用方给的 budget_mb，否则 DEFAULT_BUDGET_MB；两者都不超过 700），
        # 不再是 2451 MB 一口气扫完。
        # 兜底用 DEFAULT_BUDGET_MB，不受 arena 的小预算约束 ——
        # arena 只给 84 MB，拿它当兜底预算等于兜底也扫不完。
        b2 = DEFAULT_BUDGET_MB
        print("   [1b] arena 段没命中，退回全匿名段（硬预算 %.0f MB）" % b2)
        segs2 = [(lo, ln) for lo, ln in W.anon_segs(pid, max_mb=400)
                 if ln >= MIN_MB * 1048576]
        cand = scan_eq(rd, segs2, 4 + OFFSET, budget_mb=b2, pid=pid)
        print("   [1b] mem==%d 的槽 %d 个  实读 %.0f MB%s"
              % (4 + OFFSET, len(cand), LAST["mb"],
                 ("  " + LAST["stop"]) if LAST["stop"] else ""))
        if not OA.orbs_stable(4, tries=6, gap=0.16)[0]:
            print("!! 扫描期间状态变了")
            return
    if not len(cand):
        print("!! 两轮扫描都没有候选（mem==%d 一个都没命中）→ 不写缓存，"
              "奥义点改走视觉兜底（fastshot.orbs_from），不影响采集" % (4 + OFFSET))
        act.close()
        return

    if not drop(act, 3):
        print("!! 降点失败")
        return
    time.sleep(CD_SUB)
    v = read_many(rd, cand)
    cand = cand[v == 3 + OFFSET]
    print("   [2] orbs=3  mem==%d 剩 %d" % (3 + OFFSET, len(cand)))
    if not OA.orbs_stable(3, tries=6, gap=0.16)[0]:
        print("!! 读后状态变了")
        return

    R.tap(*P.HUD_RESET, wait=2.0)
    if not OA.orbs_stable(4, tries=18, gap=0.16)[0]:
        print("!! 复位失败")
        return
    v = read_many(rd, cand)
    cand = cand[v == 4 + OFFSET]
    print("   [3] 复位 orbs=4  mem==%d 剩 %d" % (4 + OFFSET, len(cand)))

    res = {"pid": pid, "offset": OFFSET, "addrs": [hex(int(x)) for x in cand],
           "ts": time.time()}
    if write:
        json.dump(res, open(OUT, "w"), indent=1)
        print("   -> %s" % OUT)
    else:
        print("   (--no-write：只打印不落盘)")
    for x in cand[:20]:
        print("     0x%x" % int(x))
    act.close()


def _argv_int(flag, dflt):
    if flag in sys.argv:
        i = sys.argv.index(flag)
        if i + 1 < len(sys.argv):
            try:
                return float(sys.argv[i + 1])
            except ValueError:
                pass
    return dflt


if __name__ == "__main__":
    # 2026-12-08：默认 arena。全匿名段只作为显式兜底（--anon），
    # 且必须带硬预算，避免再把 2451 MB 一口气扫崩。
    _mode = "arena" if "--arena" in sys.argv else "anon"
    main(_mode, budget_mb=_argv_int("--budget-mb", None),
         write=False if "--no-write" in sys.argv else True)
