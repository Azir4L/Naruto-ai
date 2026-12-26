"""奥义点内存定位：全 rw 首次扫 + 后续只回读幸存地址（v22，最有希望的一条）

为什么这条能成立
  之前的全量路线是「每一级都做一次 2.5 GB 扫描」——4 级 × 85 s，游戏必崩。
  这里反过来：**只有第一级做全量扫描**（找 int32 == 首级值），
  之后 4→3→2→1 每降一级，只回读还活着的候选地址。
  nrtread 回读 60 万地址/s → 每级 < 0.3 s，物理上不可能拖崩游戏。

与 arena 路线的区别
  `orb_arena.py` 只扫 fighter 所在的 Lua arena 段，已证明那里没有（4→3 精确剩 0，
  唯一候选 0x7da69ceb8108 是「基准 3 + 单次命中标志」）。奥义点 UI 是 C# UGUI，
  其状态很可能在 il2cpp 原生堆或 libunity 堆 —— 都在 arena 段之外。

硬约束（沿用 m11943 的要求）
  1. 每级降点前先视觉确认当前值；降点后必须视觉确认目标值，且**连续两次一致**。
  2. 任何一级没到位 → 立刻中止并写日志，不做推断。
  3. 每级回读后立刻再确认一次视觉值，前后同值才算同一状态。

用法
  py orb_world.py --go              # 完整跑一次
  py orb_world.py --resume          # 从 models/orb_world.json 继续验证
"""
import json
import os
import sys
import time

import numpy as np

import fastshot as F
import nrt_state as S
import orb_arena as OA
import panel as P
import relaunch as R
import nrtnet

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "models", "orb_world.json")
STATE = os.path.join(HERE, "..", "models", "orb_world_state.json")
CD_SUB = 5.2
CHUNK_MB = 32


def rw_segs(pid):
    """所有可写段（不排除大段，但要排除明显非数据的超大段）。"""
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for ln in txt.splitlines():
        p = ln.split()
        if len(p) < 2 or "w" not in p[1]:
            continue
        a, b = p[0].split("-")
        a, b = int(a, 16), int(b, 16)
        if b <= a:
            continue
        out.append((a, b - a))
    return out


def first_scan(rd, want, verbose=True):
    """全 rw 段扫 int32 == want，返回地址数组。流式，逐块过滤。"""
    pid = S._pid_int()
    segs = rw_segs(pid)
    total = sum(n for _, n in segs)
    if verbose:
        print("[scan] pid=%d rw 段 %d / %.1f MB，找 int32==%d"
              % (pid, len(segs), total / 1048576.0, want))
    hits = []
    t0 = time.time()
    done = 0
    for lo, ln in segs:
        off = 0
        while off < ln:
            n = min(CHUNK_MB * 1048576, ln - off)
            n4 = (n // 4) * 4
            d, bad = rd.read_block(lo + off, n4)
            m = (len(d) // 4) * 4
            if m >= 4:
                a = np.frombuffer(d[:m], np.int32)
                idx = np.where(a == want)[0]
                if len(idx):
                    hits.append((lo + off) + idx.astype(np.uint64) * 4)
            off += n
            done += n
        if verbose and (time.time() - t0) > 12:
            print("   ... %d/%d MB (%.0f MB/s) 命中 %d"
                  % (done // 1048576, total // 1048576,
                     done / 1048576.0 / max(1e-6, time.time() - t0),
                     sum(len(h) for h in hits)))
            t0 = time.time()
            done = 0
    if not hits:
        return np.zeros(0, np.uint64)
    arr = np.concatenate(hits)
    if verbose:
        print("[scan] 命中 %d 个（首次全量）" % len(arr))
    return arr


def read_many(rd, addrs, chunk=480):
    """回读一批地址的 int32 值。"""
    vals = np.zeros(len(addrs), np.int64)
    for i in range(0, len(addrs), chunk):
        part = [int(x) for x in addrs[i:i + chunk]]
        try:
            v = rd.read_i32(part)
        except Exception:
            v = [0] * len(part)
        vals[i:i + len(v)] = np.array(v[:len(part)], np.int64)
    return vals


def confirm(want, tries=18, gap=0.16):
    ok, n, det = OA.orbs_stable(want, tries=tries, gap=gap)
    print("   确认 orbs=%d -> %s（实际 %d %s）" % (want, ok, n, OA.fmt(det)))
    return ok


def drop_one(act):
    """开敌人攻击 → 刷替身直到视觉下降 → 立刻关敌人攻击。返回是否成功。"""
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
    time.sleep(0.5)
    return got


def go():
    rd = S.reader()
    act = nrtnet.ActClient()

    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.HUD_RESET, wait=1.8)

    if not confirm(4):
        print("!! 起点不是 4 点，中止")
        return

    addrs = first_scan(rd, 4)
    json.dump({"n": int(len(addrs))}, open(STATE, "w"))
    np.save(os.path.join(HERE, "..", "models", "orb_world_i4.npy"), addrs)

    levels = [4]
    for want in (3, 2, 1):
        if not drop_one(act):
            print("!! 替身没生效（停在 %d），中止" % F.state()["orbs"])
            break
        time.sleep(CD_SUB)
        if not confirm(want):
            print("!! 未达 %d 点，中止" % want)
            break
        vals = read_many(rd, addrs)
        keep = addrs[vals == want]
        print("   [level %d] 回读 %d → 剩 %d" % (want, len(addrs), len(keep)))
        addrs = keep
        levels.append(want)
        if len(addrs) == 0:
            print("   已无候选")
            break
        if len(addrs) <= 64:
            print("   候选地址：", [hex(int(x)) for x in addrs[:64]])
        if not confirm(want, tries=6):
            print("!! 回读后状态漂移，本级作废")
            break
        np.save(os.path.join(HERE, "..", "models", "orb_world_i%d.npy" % want), addrs)

    act.close()
    if len(addrs):
        res = [{"addr": hex(int(x))} for x in addrs[:200]]
        json.dump(res, open(OUT, "w"), indent=1)
        print("=== 幸存 %d 个，写入 %s ===" % (len(addrs), OUT))
        print("   建议下一步：py orb_world.py --resume 做完整阶梯复核")
    else:
        print("=== 全灭（levels=%s）===" % levels)


def resume():
    """对 survivors 做完整阶梯复核（4→3→2→1→4）并打印每一步的值。"""
    rd = S.reader()
    act = nrtnet.ActClient()
    path = os.path.join(HERE, "..", "models", "orb_world_i1.npy")
    if not os.path.exists(path):
        print("没有 survivors 文件：%s" % path)
        return
    addrs = np.load(path)
    print("复核 %d 个地址" % len(addrs))

    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.HUD_RESET, wait=1.8)

    for want in (4, 3, 2, 1):
        if want < 4:
            if not drop_one(act):
                print("!! 替身失败")
                break
            time.sleep(CD_SUB)
        if not confirm(want):
            break
        vals = read_many(rd, addrs)
        print("  orbs=%d  vals=%s" % (want, [int(v) for v in vals[:20]]))
    act.close()


if __name__ == "__main__":
    if "--resume" in sys.argv:
        resume()
    else:
        go()
