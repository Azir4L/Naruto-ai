#!/usr/bin/env python
"""pos_v5.py —— 「扫一次、只回读」的坐标定位（内存安全版）。

为什么又要换
------------
pos_v3 / pos_v4 每做一次移动就**整段重扫**（648 MB ~ 1 GB），一次定位要扫 4~7 趟。
这台雷电的游戏跑在 libhoudini（ARM→x86 转译层）上，`process_vm_readv` 连续拉几十万页
会把转译缓存挤爆 → SIGSEGV（已从 logcat crash buffer 证实）。实测结果就是
「模拟器整个掉线（device 'emulator-5554' not found）」。

本版的设计原则（和当初找奥义点成功的做法一致）：
  1. **大扫只做一次**：一次性把「可能的三元组」全部收进内存（地址 + 当时的值）；
  2. **之后每趟只回读这些候选地址**（nrtread 回读 60 万地址/秒，140 万候选 ≈ 2 秒/趟），
     总读量从「5 × 800 MB」降到「800 MB + 5 × 12 MB」；
  3. **分块 + 限速**：每读 4 MB `sleep(THROTTLE_MS)`，给转译层留出回收时间；
  4. **静置稳定**：站住不动连读两遍必须完全相等，杀掉环形缓冲/滚动历史。

用法
----
    py pos_v5.py --run          # 完整定位并写 models/pos_field.json
    py pos_v5.py --sweep        # 只做一次大扫，把候选存到 models/pos_cand_v5.npz
"""
import os
import sys
import json
import time
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import nrt_state as S
import panel as P
import relaunch as R
from nrtnet import ActClient

MODELS = os.path.join(HERE, "..", "models")
CACHE = os.path.join(MODELS, "pos_field.json")
CAND = os.path.join(MODELS, "pos_cand_v5.npz")

# 决斗场包围盒。y 这一维是命门：角色站在地面时 y≈-2.68（早前定位成功就是用
# GROUND=(-3.2,-2.2) 这一带把 10 万个 Transform 砍到 864 个）。第一次大扫把
# y 放到 (-8,8) 直接出 3 亿候选 —— 回读要 25 分钟，等于白扫。
BOX = ((-8.0, 8.0), (-3.6, -1.9), (-6.0, 6.0))
CHUNK_MB = 4
THROTTLE_MS = 6
IDLE_EPS = 1e-6
GRID = (0.0, 0.25, 0.5, 0.7, 0.71, 1.0)


def _irregular(cols):
    """三分量里至少两个不是常见网格值（0/0.25/0.5/1 这类 UI 缩放）。"""
    n = np.zeros(len(cols[0]), np.int8)
    for c in cols:
        bad = np.zeros(len(c), bool)
        for g in GRID:
            bad |= np.abs(c - g) < 1e-4
            bad |= np.abs(c + g) < 1e-4
        n += (~bad).astype(np.int8)
    return n >= 2


def segs_to_scan(pid, min_mb=8.0, max_mb=240.0):
    """匿名 rw、够大但不巨大（避免一次读太多页）。"""
    try:
        txt = R.su("cat /proc/%d/maps" % pid).stdout or ""
    except Exception:
        return []
    SKIP = ("/dev/", "dalvik", "gralloc", "EGL", "jit", "media", "vdso",
            "vvar", "(deleted)", "ashmem", "memfd", "[vvar", "[vectors",
            "libhoudini", ".so", ".oat", ".vdex", ".art")
    segs = []
    for line in txt.splitlines():
        parts = line.split()
        if len(parts) < 2 or "rw" not in parts[1][:2]:
            continue
        name = parts[5] if len(parts) > 5 else ""
        if any(k in name for k in SKIP):
            continue
        try:
            lo, hi = [int(x, 16) for x in parts[0].split("-")]
        except Exception:
            continue
        mb = (hi - lo) / 1048576.0
        if mb < min_mb or mb > max_mb:
            continue
        segs.append((lo, hi))
    return segs


def sweep(rd, segs, verbose=True):
    """一次大扫：返回 (addrs int64 array, vals float64 [n,3])"""
    A, V = [], []
    for lo, hi in segs:
        base = lo
        while base < hi:
            n = min(CHUNK_MB * 1048576, hi - base)
            try:
                buf, _bad = rd.read_block(base, n)
            except Exception:
                base += n
                continue
            cnt = len(buf) // 4
            if cnt >= 8:
                arr = np.frombuffer(buf[: cnt * 4], dtype=np.float32)
                x, y, z = arr[:-2], arr[1:-1], arr[2:]
                with np.errstate(invalid="ignore"):
                    ok = ((x > BOX[0][0]) & (x < BOX[0][1]) &
                          (y > BOX[1][0]) & (y < BOX[1][1]) &
                          (z > BOX[2][0]) & (z < BOX[2][1]))
                    idx = np.nonzero(ok)[0]
                if len(idx):
                    keep = _irregular([x[idx], y[idx], z[idx]])
                    idx = idx[keep]
                if len(idx):
                    A.append(base + idx.astype(np.int64) * 4)
                    V.append(np.stack([x[idx], y[idx], z[idx]], axis=1).astype(np.float64))
            base += n
            if THROTTLE_MS:
                time.sleep(THROTTLE_MS / 1000.0)
    if not A:
        return np.zeros(0, np.int64), np.zeros((0, 3), np.float64)
    return np.concatenate(A), np.concatenate(V)


def reread(rd, addrs):
    """回读候选三连（x,y,z 分别读，按 480/批），返回 float64 [n,3]。"""
    out = np.zeros((len(addrs), 3), np.float64)
    CH = 480
    for k in range(3):
        col = np.zeros(len(addrs), np.float64)
        for i in range(0, len(addrs), CH):
            part = addrs[i:i + CH]
            try:
                vals = rd.read_f32([int(a) + 4 * k for a in part])
            except Exception:
                vals = [0.0] * len(part)
            col[i:i + len(part)] = np.array(vals, dtype=np.float64)
        out[:, k] = col
    return out


def mv(act, i, s=1.10, settle=0.75):
    act.send("move %d" % i)
    time.sleep(s)
    act.send("release")
    time.sleep(settle)


def run(rebuild=False, show=8):
    rd = S.reader()
    pid = S._pid_int()
    act = ActClient()

    if os.path.exists(CAND) and not rebuild:
        d = np.load(CAND)
        if int(d["pid"]) == pid:
            addrs = d["addrs"]
            print("[v5] 复用候选 %d 个（pid=%d）" % (len(addrs), pid))
        else:
            rebuild = True
    if rebuild or not os.path.exists(CAND):
        segs = segs_to_scan(pid)
        mb = sum(h - l for l, h in segs) / 1048576.0
        print("[v5] pid=%d 待扫 %d 段 / %.1f MB（分块 %d MB，限速 %d ms）"
              % (pid, len(segs), mb, CHUNK_MB, THROTTLE_MS))
        t0 = time.time()
        addrs, _vals = sweep(rd, segs)
        print("[v5] 大扫完成：候选 %d 个（%.1fs）" % (len(addrs), time.time() - t0))
        np.savez_compressed(CAND, addrs=addrs, pid=np.int64(pid))
        print("[v5] 候选已存 %s" % CAND)

    if not len(addrs):
        raise SystemExit("没有候选")

    R.tap(*P.HUD_RESET)
    time.sleep(2.2)

    # 复位后角色会站到 x≈+7.7（靠 +x 的板边），此时往 E 走会被墙夹住 ——
    # 这就是前几轮「走 E 无位移」的真正原因（用户 m20306 也提过板边的问题）。
    # 先往 W 退到场地中间，再开始做三向验证。
    mv(act, 6)
    mv(act, 6)

    t0 = time.time()
    v0 = reread(rd, addrs)
    print("[v5] 回读 A0 %d 个（%.1fs）" % (len(v0), time.time() - t0))
    time.sleep(0.9)
    v1 = reread(rd, addrs)
    same = np.all(np.abs(v1 - v0) <= IDLE_EPS, axis=1)
    # 关键：回读后必须**仍落在包围盒里且仍是非网格值**。大扫时很多命中是瞬时值，
    # 复位后已经变成 0/1 这类垃圾；不重验就会像上一轮那样把 [0,0,0] 当候选。
    with np.errstate(invalid="ignore"):
        inbox = ((v1[:, 0] > BOX[0][0]) & (v1[:, 0] < BOX[0][1]) &
                 (v1[:, 1] > BOX[1][0]) & (v1[:, 1] < BOX[1][1]) &
                 (v1[:, 2] > BOX[2][0]) & (v1[:, 2] < BOX[2][1]))
    inb = inbox & _irregular([v1[:, 0], v1[:, 1], v1[:, 2]])
    same &= inb
    print("[v5] 静置稳定 %d 个（回读仍在盒内 %d）"
          % (int(same.sum()), int(inb.sum())))

    mv(act, 0)                      # N → +z
    vn = reread(rd, addrs)
    mv(act, 4)                      # S → −z
    vs = reread(rd, addrs)
    mv(act, 2)                      # E → +x
    ve = reread(rd, addrs)
    mv(act, 6)                      # W → −x
    vw = reread(rd, addrs)

    dzn = vn[:, 2] - v1[:, 2]
    dzs = vs[:, 2] - vn[:, 2]
    dxe = ve[:, 0] - vs[:, 0]
    dxw = vw[:, 0] - ve[:, 0]
    with np.errstate(invalid="ignore"):
        # 南北必须反向（先确认 z 轴），东西必须反向（再确认 x 轴）
        ok = (same &
              (np.abs(dzn) >= 0.30) & (np.abs(dzs) >= 0.30) & (dzn * dzs < 0) &
              (np.abs(dxe) >= 0.30) & (np.abs(dxw) >= 0.30) & (dxe * dxw < 0))
    sel = np.nonzero(ok)[0]
    print("[v5] 四向验证通过 %d 个" % len(sel))
    if not len(sel):
        raise SystemExit("没有候选通过三向验证")

    score = np.zeros(len(addrs), np.float64)
    score[sel] = (np.abs(dxe[sel]) + np.abs(dxw[sel]) +
                  np.abs(dzn[sel]) + np.abs(dzs[sel]))
    order = sel[np.argsort(-score[sel])][:max(show, 5)]
    for i in order:
        print("   %#x  score=%.2f" % (int(addrs[i]), float(score[i])))
        print("      A(reset) %s" % np.round(v1[i], 3).tolist())
        print("      N        %s" % np.round(vn[i], 3).tolist())
        print("      S        %s" % np.round(vs[i], 3).tolist())
        print("      E        %s" % np.round(ve[i], 3).tolist())
        print("      W        %s" % np.round(vw[i], 3).tolist())

    self_i = int(order[0])
    self_t = int(addrs[self_i])
    me = tuple(float(v) for v in v1[self_i])

    # opp：复位 + 改变敌人位置
    R.tap(*P.HUD_RESET)
    time.sleep(2.2)
    q0 = reread(rd, addrs)
    P.summon_enemy()
    time.sleep(2.0)
    q1 = reread(rd, addrs)
    dmv = np.linalg.norm(q1 - q0, axis=1)
    near = np.sqrt((q1[:, 0] - me[0]) ** 2 + (q1[:, 2] - me[2]) ** 2)
    with np.errstate(invalid="ignore"):
        opp_ok = (dmv >= 0.8) & (near <= 2.0)
    opp_ok[self_i] = False
    cand = np.nonzero(opp_ok)[0]
    if not len(cand):
        raise SystemExit("没找到 opp")
    cand = cand[np.argsort(near[cand])]
    opp_i = int(cand[0])
    print("[v5] self=%#x %s" % (self_t, np.round(me, 3).tolist()))
    print("[v5] opp =%#x %s near=%.2f"
          % (int(addrs[opp_i]), np.round(q1[opp_i], 3).tolist(), float(near[opp_i])))

    data = {"pid": pid, "self_t": hex(self_t), "opp_t": hex(int(addrs[opp_i])),
            "self": list(me), "opp": [float(v) for v in q1[opp_i]], "t": time.time()}
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("[v5] 已写 %s" % CACHE)
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--show", type=int, default=8)
    a = ap.parse_args()
    if a.sweep:
        rd = S.reader()
        pid = S._pid_int()
        segs = segs_to_scan(pid)
        print("[v5] pid=%d 段 %d 个 %.1f MB" %
              (pid, len(segs), sum(h - l for l, h in segs) / 1048576.0))
        t0 = time.time()
        addrs, _ = sweep(rd, segs)
        np.savez_compressed(CAND, addrs=addrs, pid=np.int64(pid))
        print("[v5] 候选 %d（%.1fs）→ %s" % (len(addrs), time.time() - t0, CAND))
        return
    run(rebuild=a.rebuild, show=a.show)


if __name__ == "__main__":
    main()
