"""预算式全段扫描（v23）—— 解决「全量扫 60 s 必崩游戏」

实测结论（2026-11-03）
  - 全 rw 共 1839 段 / 2529.8 MB：匿名 1399 段 / 2298.3 MB、设备 25 段 / 185.0 MB、文件 415 段 / 46.5 MB
  - 全量扫一遍 2656 MB 要 ~60 s（37~58 MB/s），**扫完游戏必崩**（pid 13357 → 12749，焦点掉到 settings）
  - 但 nrtread 回读 60 万地址/s → 逐级收窄本身只要 2 s

所以策略改成：**每次只扫一段预算内的区域**，扫完立刻逐级收窄，把结果落盘；
下次换下一批区域。这样单次扫描不超过 15 s，游戏活得下来。

判据（沿用 m11943）
  每一级降点前视觉确认、降点后视觉确认（连续两次一致），任一级没到位立刻中止。

用法
  py orb_world2.py --setup            # 重启 nrtread + forward（换 pid 后必做）
  py orb_world2.py --run --budget-mb 700
  py orb_world2.py --status
  py orb_world2.py --verify           # 对 survivors 做 4→3→2→1→4 完整复核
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
MODELS = os.path.join(HERE, "..", "models")
CURSOR = os.path.join(MODELS, "orb_world2_cursor.json")
SURV = os.path.join(MODELS, "orb_world2_surv.npy")
CD_SUB = 5.2
CHUNK_MB = 24


# ---------------------------------------------------------------- 环境
# ★ 2026-11-17 MuMu 迁移：原来 env 缺省落回雷电，MuMu 上 `adb forward` 会打错设备
#   （forward 是全局表，不认设备名，错的是 adb 二进制本身 —— 雷电的 adb 连不到 127.0.0.1:16416）。
def setup():
    from adb_path import find_adb as _find_adb
    ADB = os.environ.get("NRT_ADB") or _find_adb()
    # ★ 2026-12-08：这里必须向 adb 要真实 pid，不能用 S._pid_int() —— 后者
    #   会先问设备侧的旧 nrtread（它按上个 pid 起的，回的是旧值）。拿旧 pid
    #   去 perf 会得到 0 段 / 0 MB 的空扫描。
    pid = S.refresh_pid() or S._pid_int()
    R.su("chmod 755 /data/local/tmp/nrtread /data/local/tmp/nrtact")
    R.su("pkill -x nrtread; sleep 0.5; setsid /data/local/tmp/nrtread --tcp 9703 --pid %d "
         "</dev/null >/data/local/tmp/read.log 2>&1 &" % pid)
    import subprocess
    for q in ("9701", "9703", "9702"):
        subprocess.run([ADB, "forward", "tcp:%s" % q, "tcp:%s" % q], capture_output=True)
    time.sleep(1.0)
    rd = S.reader()
    print("[setup] pid=%d nrtread->%s" % (pid, rd.pid() if rd else None))
    return rd


def anon_segs(pid, min_mb=0.0, max_mb=400):
    """匿名可写段（排除 /dev/*、/memfd/*、文件映射），按大小降序。"""
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for ln in txt.splitlines():
        p = ln.split()
        if len(p) < 2 or "w" not in p[1]:
            continue
        a, b = p[0].split("-")
        a, b = int(a, 16), int(b, 16)
        name = p[5] if len(p) >= 6 else ""
        if name:
            continue           # 只留纯匿名
        n = b - a
        if n < min_mb * 1048576 or n > max_mb * 1048576:
            continue
        out.append((a, n))
    out.sort(key=lambda x: -x[1])
    return out


def load_cursor():
    if os.path.exists(CURSOR):
        return json.load(open(CURSOR))
    return {"done": [], "hits": {}, "pid": 0}


def save_cursor(c):
    json.dump(c, open(CURSOR, "w"), indent=1)


# ---------------------------------------------------------------- 扫描
def scan_seg(rd, lo, ln, want, verbose=False):
    hits = []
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
    if not hits:
        return np.zeros(0, np.uint64)
    return np.concatenate(hits)


def read_many(rd, addrs, chunk=480):
    vals = np.zeros(len(addrs), np.int64)
    for i in range(0, len(addrs), chunk):
        part = [int(x) for x in addrs[i:i + chunk]]
        try:
            v = rd.read_i32(part)
        except Exception:
            v = [0] * len(part)
        vals[i:i + len(v)] = np.array(v[:len(part)], np.int64)
    return vals


def confirm(want, tries=18, gap=0.16, tag=""):
    ok, n, det = OA.orbs_stable(want, tries=tries, gap=gap)
    print("   %s确认 orbs=%d -> %s（实际 %d %s）" % (tag, want, ok, n, OA.fmt(det)))
    return ok


def drop_one(act):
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
    print("   替身 -> %s（%d -> %d）" % (got, before, F.state()["orbs"]))
    return got


def run(budget_mb=700):
    rd = setup()
    act = nrtnet.ActClient()
    pid = S._pid_int()
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)

    cur = load_cursor()
    if cur.get("pid") != pid:
        print("[run] pid 变化 %s -> %d，重置进度" % (cur.get("pid"), pid))
        cur = {"done": [], "hits": {}, "pid": pid}
        save_cursor(cur)
    done = set(cur["done"])

    segs = anon_segs(pid, max_mb=400)
    todo, used = [], 0
    for i, (lo, ln) in enumerate(segs):
        if i in done:
            continue
        if used + ln / 1048576.0 > budget_mb and todo:
            break
        todo.append((i, lo, ln))
        used += ln / 1048576.0
    print("[run] 匿名段 %d 个 / %.1f MB；本轮扫 %d 个 / %.1f MB"
          % (len(segs), sum(n for _, n in segs) / 1048576.0, len(todo), used))
    if not todo:
        print("[run] 全部段已扫完，见 --status")
        return

    R.tap(*P.HUD_RESET, wait=1.8)
    if not confirm(4, tag="[起点]"):
        print("!! 起点不是 4 点，中止")
        return

    t0 = time.time()
    addrs = np.zeros(0, np.uint64)
    for i, lo, ln in todo:
        h = scan_seg(rd, lo, ln, 4)
        cur["hits"][str(i)] = int(len(h))
        print("   段#%d 0x%x %5.1f MB -> %d" % (i, lo, ln / 1048576.0, len(h)))
        if len(h):
            addrs = np.concatenate([addrs, h])
    print("[run] 首扫命中 %d 个，用时 %.1f s" % (len(addrs), time.time() - t0))
    if len(addrs) == 0:
        for i, _, _ in todo:
            done.add(i)
        cur["done"] = sorted(done)
        save_cursor(cur)
        print("[run] 本批无命中")
        return

    # 逐级收窄
    levels = [4]
    ok_all = True
    for want in (3, 2, 1):
        if not drop_one(act):
            ok_all = False
            break
        time.sleep(CD_SUB)
        if not confirm(want):
            ok_all = False
            break
        t0 = time.time()
        vals = read_many(rd, addrs)
        addrs = addrs[vals == want]
        print("   [level %d] 回读 %d -> 剩 %d（%.2fs）"
              % (want, len(vals), len(addrs), time.time() - t0))
        levels.append(want)
        if len(addrs) == 0:
            break
        if not confirm(want, tries=6, tag="[复核]"):
            ok_all = False
            break

    if ok_all and len(addrs):
        np.save(SURV, addrs)
        print("=== 幸存 %d 个（levels=%s）已写 %s ===" % (len(addrs), levels, SURV))
        print("   ", [hex(int(x)) for x in addrs[:40]])
    else:
        if ok_all:
            for i, _, _ in todo:
                done.add(i)
            cur["done"] = sorted(done)
            print("[run] 本批 %d 段已排除" % len(todo))
        else:
            print("[run] 事件链中断（levels=%s），本批不计入 done" % levels)
    save_cursor(cur)
    act.close()


def status():
    cur = load_cursor()
    pid = S._pid_int()
    segs = anon_segs(pid, max_mb=400)
    done = set(cur["done"])
    tot = sum(n for _, n in segs)
    cov = sum(n for i, (lo, n) in enumerate(segs) if i in done)
    print("[status] pid=%d 当前 %d；匿名段 %d / %.1f MB，已扫 %d 段 / %.1f MB（%.0f%%）"
          % (pid, cur.get("pid"), len(segs), tot / 1048576.0,
             len(done), cov / 1048576.0, 100.0 * cov / max(1, tot)))
    h = cur.get("hits", {})
    if h:
        top = sorted(h.items(), key=lambda kv: -kv[1])[:10]
        print("   命中最多的段：", [(k, v) for k, v in top])
    if os.path.exists(SURV):
        a = np.load(SURV)
        print("   survivors: %d 个" % len(a), [hex(int(x)) for x in a[:20]])


def verify():
    if not os.path.exists(SURV):
        print("没有 survivors")
        return
    addrs = np.load(SURV)
    rd = setup()
    act = nrtnet.ActClient()
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)
    print("复核 %d 个地址" % len(addrs))
    R.tap(*P.HUD_RESET, wait=1.8)
    seq = []
    for want in (4, 3, 2, 1):
        if want < 4:
            if not drop_one(act):
                break
            time.sleep(CD_SUB)
        if not confirm(want):
            break
        v = read_many(rd, addrs)
        seq.append((want, v))
        print("  orbs=%d  vals=%s" % (want, [int(x) for x in v[:24]]))
    if len(seq) == 4:
        good = np.ones(len(addrs), bool)
        for want, v in seq:
            good &= (v == want)
        idx = np.where(good)[0]
        print("=== 四级全对：%d 个 ===" % len(idx), [hex(int(addrs[i])) for i in idx[:20]])
    act.close()


if __name__ == "__main__":
    if "--setup" in sys.argv:
        setup()
    if "--status" in sys.argv:
        status()
    if "--verify" in sys.argv:
        verify()
    if "--run" in sys.argv:
        b = 700
        for i, a in enumerate(sys.argv):
            if a == "--budget-mb" and i + 1 < len(sys.argv):
                b = int(sys.argv[i + 1])
        run(b)
    if len(sys.argv) == 1:
        status()
