#!/usr/bin/env python
"""判断游戏当前加载的是哪一档内置 AI 模型（下忍/中忍/上忍/暗部/影）。

为什么需要它
------------
五档 `pata_ai_*_model.tflite` 的文件名里没有难度标识，内容里也没有
`difficulty/level/ying/anbu/rank` 之类可读字符串（实测 grep 关键词 0 命中）。
唯一能区分它们的是**张量名集合**：每档都有自己独占的算子名
（实测 上忍 41 个 / 暗部 40 个 / 影 29 个独占，下忍与中忍互相完全重合、无独占）。

tflite flatbuffer 的字符串表在模型加载后会整块留在匿名 rw 段里
（实测实战中 `state_normalized` 字面量命中 63 处 → flatbuffer 本体在内存），
所以只要在内存里数各档独占串的出现次数，就能反推加载了哪一档。

用法
----
    py nn_tier.py --find              # 扫全部匿名 rw 大段（实战中才有模型）
    py nn_tier.py --find --mb 2600    # 限制扫描总量
    py nn_tier.py --markers           # 只打印各档独占串（离线自检）
"""
import os
import sys
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MAXB = 256 * 1024

# 各档独占张量名（取自 models/nn/difficulty_fp.json，脚本生成 + 人工挑「不会被别的名字当子串」的）
# ★ 坑：`LogicalNot` 不能用 —— 暗部有 `LogicalNot;Equal`，会把它一并命中，
#   实测因此把影误报成 2 次。同理 `ExpandDims1` 是影独占（暗部是 `ExpandDims_1`，带下划线）。
MARKERS = {
    "影": [
        "actionfight_ppo/global/network/ExpandDims1",
        "actionfight_ppo/global/network/FloorMod",
        "actionfight_ppo/global/network/add/y",
        "actionfight_ppo/global/network/Any",
        "actionfight_ppo/global/network/Const",
    ],
    "暗部": [
        "actionfight_ppo/global/network/Select_1",
        "actionfight_ppo/global/network/Greater/y",
        "actionfight_ppo/global/network/strided_slice/stack",
        "actionfight_ppo/global/network/concat_1",
        "actionfight_ppo/global/network/Equal_1",
    ],
    "上忍": [
        "actionfight_ppo/global/network/embed/Cast",
        "actionfight_ppo/global/network/dnn/concatenate_1/concat/axis",
    ],
}

# 所有档都有的串：用来确认「模型确实已加载」，否则下面的 0 命中没有意义
COMMON = [
    "state_normalized",
    "scene_normalized",
    "actionfight_ppo/global/network/dnn/l1",
]


def _seg_list(min_mb):
    """直接读 /proc/<pid>/maps 自己筛，避免依赖 pos_quat 的内部实现。"""
    import subprocess
    import relaunch as R
    pid = int(R.pid())
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for line in txt.splitlines():
        parts = line.split(None, 5)
        if len(parts) < 2:
            continue
        m = parts[0]
        perms = parts[1]
        path = parts[5] if len(parts) >= 6 else ""
        if "r" not in perms or "w" not in perms:
            continue
        lo_s, hi_s = m.split("-")
        lo, hi = int(lo_s, 16), int(hi_s, 16)
        size = hi - lo
        if size < min_mb * 1048576:
            continue
        bad = any(k in path for k in ("dalvik", "jit", "gralloc", "ashmem", "memfd",
                                      "EGL", "vdso", "vvar", "[stack]", "kgsl",
                                      ".so", ".oat", ".art", "/dev/zero", "/data/app",
                                      "/system", "/apex", "/dev/kgsl"))
        if bad:
            continue
        out.append((lo, hi, path.strip() or "anon"))
    out.sort(key=lambda t: -(t[1] - t[0]))
    return pid, out


def find(min_mb=8.0, limit_mb=2600, only=None):
    import nrtread
    rd = nrtread.open_reader()
    pid, ss = _seg_list(min_mb)
    print("[tier] pid=%d 段 %d 个" % (pid, len(ss)))
    keys = {}
    for tier, ms in MARKERS.items():
        if only and tier != only:
            continue
        for m in ms:
            keys[m.encode()] = tier
    for m in COMMON:
        keys[m.encode()] = "COMMON"
    hits = {k: 0 for k in keys}
    where = {k: [] for k in keys}
    total = 0
    for lo, hi, name in ss:
        if total > limit_mb * 1048576:
            break
        a = lo
        while a < hi:
            nb = min(MAXB, hi - a)
            try:
                buf = rd.block_bin(a, nb)
            except Exception:
                a += nb
                continue
            total += nb
            if buf:
                for k in keys:
                    c = buf.count(k)
                    if c:
                        hits[k] += c
                        if len(where[k]) < 3:
                            where[k].append("0x%x" % a)
            a += nb
        print("  扫 %-28s %6.1f MB  累计 %6.1f MB" % (name[:28], (hi - lo) / 1048576.0,
                                                     total / 1048576.0))
    print("[tier] 共扫 %.1f MB" % (total / 1048576.0))
    print("\n=== 通用串（确认模型已加载）===")
    for m in COMMON:
        print("  %-46s %4d  %s" % (m.split("/")[-1], hits[m.encode()], where[m.encode()][:2]))
    print("\n=== 各档独占串 ===")
    for tier, ms in MARKERS.items():
        n = sum(hits[m.encode()] for m in ms)
        got = [(m.split("/")[-1], hits[m.encode()]) for m in ms if hits[m.encode()]]
        print("  %-4s 合计 %4d   %s" % (tier, n, got[:5]))
    print("\n[判读] 通用串为 0 → 模型没加载（训练场就是这样），下面的结论无效。")
    print("[判读] 只有一档独占串 >0 → 就是那一档；多档都 >0 → 游戏同时加载了多个模型，"
          "需要换判据（例如按出现次数最多者）。")


def markers():
    for tier, ms in MARKERS.items():
        print("=== %s (%d) ===" % (tier, len(ms)))
        for m in ms:
            print("  ", m)
    print("=== COMMON (%d) ===" % len(COMMON))
    for m in COMMON:
        print("  ", m)


def tier_bytes_scan(limit_mb=2400, min_mb=8.0):
    """用「每档独有的 64 字节原始字节段」判档（比张量名可靠：

    tflite flatbuffer 的字符串表是局部名（`Select_1` / `Any`）会被别的档包含，
    而字节指纹是整段 64 字节唯一，实测五档各能挑出 3 段互不包含的。
    指纹表保存在 models/nn/tier_bytes.json，由 tools 脚本从五个 tflite 现场生成。
    """
    import json
    import nrtread
    fp_path = os.path.join(HERE, "..", "models", "nn", "tier_bytes.json")
    if not os.path.exists(fp_path):
        print("[tier] 缺 %s，先跑生成脚本" % fp_path)
        return
    fp = json.load(open(fp_path, encoding="utf-8"))
    pats = {}
    for tier, lst in fp.items():
        for h in lst:
            pats[h] = tier
    raw = {k: bytes.fromhex(k) for k in pats}
    rd = nrtread.open_reader()
    pid, ss = _seg_list(min_mb)
    print("[tier-bytes] pid=%d 段 %d 个" % (pid, len(ss)))
    hits = {t: 0 for t in fp}
    where = {t: [] for t in fp}
    common = {"state_normalized".encode(): "COMMON", "scene_normalized".encode(): "COMMON"}
    chits = {k: 0 for k in common}
    total = 0
    for lo, hi, name in ss:
        if total > limit_mb * 1048576:
            break
        a = lo
        while a < hi:
            nb = min(MAXB, hi - a)
            try:
                buf = rd.block_bin(a, nb)
            except Exception:
                a += nb
                continue
            total += nb
            if buf:
                for k in common:
                    c = buf.count(k)
                    if c:
                        chits[k] += c
                for h, s in raw.items():
                    if buf.count(s):
                        t = pats[h]
                        hits[t] += 1
                        if len(where[t]) < 3:
                            where[t].append("0x%x" % a)
            a += nb
    print("[tier-bytes] 共扫 %.1f MB" % (total / 1048576.0))
    print("  通用串(state_normalized %d / scene_normalized %d)"
          % (chits["state_normalized".encode()], chits["scene_normalized".encode()]))
    for t in fp:
        print("  %-6s 指纹命中 %2d   %s" % (t, hits[t], where[t]))
    best = max(hits.items(), key=lambda kv: kv[1])
    if best[1] == 0:
        print("[判读] 全部 0 → 模型没加载（训练场/大厅），结论无效。")
    else:
        print("[判读] 最可能 = %s（命中 %d 段）" % best)


def fast(limit_mb=2400, min_mb=4.0):
    """两段式：先用 `state_normalized` 定位模型所在段，只在那些段里数各档独占串。

    为什么快：全量 2.2 GB 扫一遍约 2 分钟，而模型段通常只有 100~250 MB，
    定位后重扫只要 10 秒级，可以在一场战斗内做多次重复采样。

    ★ 判据坑（实测踩过）：`LogicalNot` 不能当影的标记 ——
      暗部有 `LogicalNot;Equal`，会把它一并命中，把影误报成 2 次。
      影真正独占且不会被子串误命中的是 `ExpandDims1`（暗部是 `ExpandDims_1`）、
      `FloorMod`、`add/y`、`Any`、`Const`。
    """
    import nrtread
    rd = nrtread.open_reader()
    pid, ss = _seg_list(min_mb)
    print("[fast] pid=%d 段 %d 个" % (pid, len(ss)))
    needle = b"state_normalized"
    segs_hit = []
    total = 0
    for lo, hi, name in ss:
        if total > limit_mb * 1048576:
            break
        a = lo
        found = False
        while a < hi:
            nb = min(MAXB, hi - a)
            try:
                buf = rd.block_bin(a, nb)
            except Exception:
                a += nb
                continue
            total += nb
            if buf and needle in buf:
                found = True
                break
            a += nb
        if found:
            segs_hit.append((lo, hi, name))
    print("[fast] 扫 %.1f MB，含 needle 的段 %d 个" % (total / 1048576.0, len(segs_hit)))
    if not segs_hit:
        print("[判读] 没有 needle → 模型没加载（训练场/大厅）。")
        return
    counts = {}
    for tier, ms in MARKERS.items():
        counts[tier] = {m: 0 for m in ms}
    for lo, hi, name in segs_hit:
        a = lo
        while a < hi:
            nb = min(MAXB, hi - a)
            try:
                buf = rd.block_bin(a, nb)
            except Exception:
                a += nb
                continue
            if buf:
                for tier, ms in MARKERS.items():
                    for m in ms:
                        counts[tier][m] += buf.count(m.encode())
            a += nb
    print("\n=== 段内各档独占串命中 ===")
    best = None
    for tier, ms in MARKERS.items():
        tot = sum(counts[tier].values())
        got = [(m.split("/")[-1], counts[tier][m]) for m in ms if counts[tier][m]]
        print("  %-4s 合计 %4d   %s" % (tier, tot, got))
        if best is None or tot > best[1]:
            best = (tier, tot)
    if best[1] == 0:
        print("\n[判读] 段在但独占串全 0 —— 可能是 下忍/中忍（两档无独占串，互相完全重合）。")
    else:
        print("\n[判读] 最可能 = %s（合计 %d）" % best)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--fast", action="store_true", help="两段式：先定位模型段再数标记（快）")
    ap.add_argument("--bytes", action="store_true", help="用二进制指纹判档（更可靠）")
    ap.add_argument("--markers", action="store_true")
    ap.add_argument("--mb", type=int, default=2600)
    ap.add_argument("--min-mb", type=float, default=8.0)
    ap.add_argument("--only", default=None)
    a = ap.parse_args()
    if a.fast:
        fast(limit_mb=a.mb, min_mb=a.min_mb)
        return
    if a.bytes:
        tier_bytes_scan(limit_mb=a.mb, min_mb=a.min_mb)
        return
    if a.markers or not a.find:
        markers()
        return
    find(min_mb=a.min_mb, limit_mb=a.mb, only=a.only)


if __name__ == "__main__":
    main()
