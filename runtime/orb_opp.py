# -*- coding: utf-8 -*-
"""orb_opp.py —— 定位**对手**奥义点字段。

## 为什么单独一个脚本

`orb_mem.py` 只定位了我方那颗（用「复位 4 → 扣到 0 → 再回 4」七点链）。
对手的奥义点训练场里从来不变（木桩不放大招），动态法一个候选都抓不到。

## 但训练场有「指挥敌人」面板

面板第三行（`ROW3 y=490`）是**指挥对手**那一套：普攻(175) 技一(478) 技二(783)
**奥义(1087)** 通灵(174) 秘卷(478) 替身(781)。让**对手**放一次奥义，它的奥义点
就会从 4 掉到 0 —— 这就是我们需要的「状态突变」，和定位我方时用的是同一类信号。

## 定位流程

1. 备选集 = 全匿名段里 `int32 ∈ [OFFSET, OFFSET+4]`（`OFFSET=5`，即 0..4 颗）的地址，
   并且**排除已确认是我方的那些**（`models/orb_field.json` 的 addrs）。
2. 快照 A（约 8 MB/段，流式扫，只记命中）。
3. 点面板「奥义」（对手），等 1.5 s。
4. 快照 B：同一个地址读回来，值必须掉了（通常 9→5，即 4 颗→0 颗）。
5. 再等 3 s 复读：**必须不再回升**（排除「充能计时器」这类会自己回满的字段）。
6. 反向验证：点「复位」（`(1024,88)`）后，该地址应回到 9（4 颗）—— 训练场复位会重置对手。

## 用法

    py orb_opp.py --locate          # 定位并写 models/orb_field.json 的 opp_addrs
    py orb_opp.py --check           # 只读当前值
"""
import argparse
import json
import os
import struct
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")
ORB_FIELD = os.path.join(MODELS, "orb_field.json")

OFFSET = 5          # mem = orbs + 5
ORB_MAX = 4
T_PANEL = (72, 504)
T_ORB_ULT = (1087, 490)     # 面板第三行「奥义」= 指挥对手放奥义
T_CLOSE = (1344, 392)
T_RESET = (1024, 88)

CHUNK = 256 * 1024


def _list_segs(pid):
    """匿名 rw 段（>= 4 MB）。坐标/血量/奥义点都在这些段里。"""
    import relaunch as R
    out = R.su("cat /proc/%d/maps" % int(pid)).stdout
    segs = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[1] != "rw-p":
            continue
        if len(parts) >= 6:          # 有名段（.so / .so 的映射）跳过
            continue
        lo_s, hi_s = parts[0].split("-")
        lo, hi = int(lo_s, 16), int(hi_s, 16)
        if hi - lo >= 4 * 1024 * 1024:
            segs.append((lo, hi))
    segs.sort(key=lambda s: -(s[1] - s[0]))
    return segs


def _scan_orb(rd, segs, exclude, cap=200000):
    """扫一遍，返回所有 mem ∈ [OFFSET, OFFSET+ORB_MAX] 的 int32 地址。"""
    hi_v, lo_v = OFFSET + ORB_MAX, OFFSET
    hits = []
    for lo, hi in segs:
        a = lo
        while a < hi:
            n = min(CHUNK, hi - a)
            try:
                buf = rd.block_bin(a, n)
            except Exception:
                a += n
                continue
            n4 = len(buf) // 4 * 4
            if n4 >= 4:
                v = np.frombuffer(buf[:n4], dtype="<i4")
                idx = np.nonzero((v >= lo_v) & (v <= hi_v))[0]
                for i in idx:
                    addr = a + int(i) * 4
                    if addr in exclude:
                        continue
                    hits.append(addr)
                    if len(hits) >= cap:
                        return hits
            a += n
    return hits


def _read(rd, addrs):
    if not addrs:
        return []
    try:
        return rd.read_i32(addrs)
    except Exception:
        return []


def locate(verbose=True):
    import relaunch as R
    import nrtnet
    import nrtread

    pid = R.pid()
    if not pid:
        print("[orb_opp] 游戏没在跑")
        return None
    rd = nrtread.open_reader()
    fld = {}
    if os.path.exists(ORB_FIELD):
        fld = json.load(open(ORB_FIELD, encoding="utf-8"))
    exclude = {int(a, 16) for a in fld.get("addrs", [])}

    segs = _list_segs(pid)
    if verbose:
        print("[orb_opp] pid=%s  %d 段 / %.0f MB（已排除我方 %d 个地址）"
              % (pid, len(segs), sum(h - l for l, h in segs) / 1048576.0, len(exclude)))

    act = nrtnet.ActClient()
    try:
        t0 = time.time()
        cand = _scan_orb(rd, segs, exclude)
        if verbose:
            print("[orb_opp] 备选 %d 个（%.1fs）" % (len(cand), time.time() - t0))
        if not cand:
            return None

        before = _read(rd, cand)
        pairs = [(a, v) for a, v in zip(cand, before) if v != -12345]
        if verbose:
            full = sum(1 for a, v in pairs if v == OFFSET + ORB_MAX)
            print("[orb_opp] 可读 %d 个，其中满 4 颗的 %d 个" % (len(pairs), full))

        # 只留「满 4 颗」的做突变测试 —— 对手现在应该是满的
        test = [a for a, v in pairs if v == OFFSET + ORB_MAX]
        if not test:
            test = [a for a, v in pairs]

        R.tap(*T_PANEL)
        time.sleep(0.4)
        R.tap(*T_ORB_ULT)
        time.sleep(1.5)
        R.tap(*T_CLOSE)
        time.sleep(0.4)

        after = _read(rd, test)
        dropped = [(a, b, v) for a, b, v in
                   zip(test, [dict(pairs)[a] for a in test], after) if 0 <= v < b]
        if verbose:
            print("[orb_opp] 放奥义后掉值 %d 个" % len(dropped))
        if not dropped:
            return None

        # 复读：3 s 内不许回升
        time.sleep(3.0)
        again = _read(rd, [a for a, _, _ in dropped])
        stable = [(a, b, v2) for (a, b, v), v2 in zip(dropped, again) if v2 == v]
        if verbose:
            print("[orb_opp] 3s 后仍稳定 %d 个" % len(stable))
        if not stable:
            return None

        # 复位应把它拉回满
        R.tap(*T_RESET)
        time.sleep(1.2)
        back = _read(rd, [a for a, _, _ in stable])
        good = [(a) for (a, _, _), v in zip(stable, back) if v == OFFSET + ORB_MAX]
        if verbose:
            print("[orb_opp] 复位后回满 %d 个" % len(good))
        if not good:
            return None

        fld["opp_addrs"] = ["0x%x" % a for a in good]
        fld["opp_pid"] = int(pid)
        fld["opp_ts"] = time.time()
        fld["opp_how"] = "面板指挥对手放奥义 → 掉值 → 复位回满"
        json.dump(fld, open(ORB_FIELD, "w", encoding="utf-8"), indent=1)
        if verbose:
            print("[orb_opp] ★ 对手奥义点 0x%x（共 %d 个）" % (good[0], len(good)))
        return good[0]
    finally:
        try:
            act.close()
        except Exception:
            pass


def get_opp():
    """读当前对手奥义点 0..4，读不到返回 None。"""
    fld = {}
    if os.path.exists(ORB_FIELD):
        fld = json.load(open(ORB_FIELD, encoding="utf-8"))
    addrs = fld.get("opp_addrs") or []
    if not addrs or str(fld.get("opp_pid")) != str(__import__("relaunch").pid()):
        return None
    import nrtread
    rd = nrtread.open_reader()
    try:
        vals = rd.read_i32([int(a, 16) for a in addrs])
    except Exception:
        return None
    for v in vals:
        if OFFSET <= v <= OFFSET + ORB_MAX:
            return int(v - OFFSET)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--locate", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if args.locate:
        locate()
    if args.check or not args.locate:
        print("[orb_opp] 当前对手奥义点 =", get_opp())


if __name__ == "__main__":
    main()
