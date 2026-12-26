"""在内存里找游戏内置 AI 的输入张量 buffer —— 特别是能给出「判定框」的那两路。

## 为什么走这条路
用户判断（2026-11-04）：「受击框和技能范围自己测很难，而且不同角色模型受击框不同，
不建议反复实际测量，建议直接读取内存来测」。这个判断是对的：实测单点命中率只有
40%（同一距离 8 次只中 3 次），单靠打点根本测不出射程。

## 目标（`docs/NN_YING_ANALYSIS.md` 已确认的网络结构）
```
IN(13)，其中三路是数值的：
  state_normalized [1,1008]   → 4032 字节连续 float（6 块 × 168：前 3 我方、后 3 对手）
  element_normals  [1,2280]   → 9120 字节连续 float（120 个「元素」× 19 个浮点）
  element_ids      [1,120]    → 480 字节 int32
```
**2280 = 120 × 19**，这是「元素」表：每个元素 19 个归一化浮点。战斗游戏里
「element」通常就是判定元素（攻击框 / 受击框），这正是要的东西。

## 判据（两条同时成立才算）
1. 4032 字节窗内 **每帧变化的 float 维度 ≥ MIN_CHG**（state_normalized 每帧都变）。
2. 同一段内、距离该窗 ±NEAR 字节以内，存在 9120 字节窗，**变化维度 ≥ 60**。
   两个 buffer 由同一个 TFLite 解释器写，必然相邻（同一块 arena 分配）。
3. 值域：无 NaN/Inf，|v| < 1e6，std > 1e-6（排除全零 / 全常量块）。

## 用法
    py hitbox_mem.py                 # 全扫匿名 rw 段（慢，约 2~4 min）
    py hitbox_mem.py --segs 780dc0000000-780dcc000000
    py hitbox_mem.py --addr 0x780dc780ee4c --span 65536
    py hitbox_mem.py --show          # 看上次结果
    py hitbox_mem.py --dump 0xADDR   # dump 该地址起 2280 个 float 的结构

注意：设备侧 nrtread 串行 accept，面板常驻会挡住本脚本 →
先 `curl http://127.0.0.1:8770/api/yield?secs=300`，跑完 `curl .../api/resume`。
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread
import nrt_state as S
import pos_quat as PQ

MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "hitbox_mem.json")

STATE_N = 1008          # state_normalized 维数
ELEM_N = 2280           # element_normals 维数
ELEM_IDS_N = 120        # element_ids 维数
MIN_CHG_STATE = 40      # 状态窗里至少要变这么多维
MIN_CHG_ELEM = 60       # 元素窗里至少要变这么多维
NEAR = 256 * 1024       # 两个 buffer 的最大间隔（同一 arena，通常几 KB）
CHUNK = 256 * 1024      # nrtread.block_bin 单次上限


def read_seg(rd, lo, hi):
    """整段读成 float32 numpy（不足一帧的尾巴补 NaN 占位）。"""
    n = (hi - lo) // 4
    buf = np.empty(n, dtype=np.float32)
    i = 0
    while i < n:
        a = lo + i * 4
        ln = min(CHUNK, (n - i) * 4)
        try:
            b = rd.block_bin(a, ln)
        except Exception:
            b = b""
        m = len(b) // 4
        if m:
            buf[i:i + m] = np.frombuffer(b[:m * 4], dtype=np.float32)
        if m < ln // 4:
            buf[i + m:i + ln // 4] = np.nan
        i += ln // 4
    return buf


def windows_with_changes(mask, win, min_chg, max_chg=None):
    """返回「一次跳变里变化维数落在 [min_chg, max_chg]」的所有窗口起点索引。"""
    n = len(mask)
    if n < win:
        return np.zeros(0, dtype=np.int64)
    cs = np.concatenate(([0], np.cumsum(mask.astype(np.int32))))
    tot = cs[win:] - cs[:-win]
    sel = tot >= min_chg
    if max_chg is not None:
        sel &= tot <= max_chg
    return np.nonzero(sel)[0]


def sane(arr, lo=-1e6, hi=1e6):
    if arr.size == 0:
        return False
    if not np.all(np.isfinite(arr)):
        return False
    a = np.abs(arr)
    return bool(a.max() <= max(abs(lo), abs(hi)) and a.max() > 1e-9)


def scan_seg(rd, lo, hi, verbose=True):
    """在一个段里找 state_normalized 与 element_normals 的相邻对。

    **全向量化**：初版用 Python 对每个 state 窗口再去扫 elem 候选，是 O(n·m)，
    在 192 MB 段上跑 20 分钟出不来。现在改成：
      1. 用 `np.searchsorted` 找每个 state 窗口在 elem 候选里的最近邻；
      2. 只对「最近邻确实落在 ±NEAR 内」的少数候选做 float 读（那几十个），
         判值域、算 std、聚簇。
    """
    n = (hi - lo) // 4
    if n < STATE_N:
        return []
    a = read_seg(rd, lo, hi)
    time.sleep(0.12)
    b = read_seg(rd, lo, hi)
    if a.shape != b.shape:
        return []
    with np.errstate(invalid="ignore"):
        ch = (~((a == b) | (np.isnan(a) & np.isnan(b)))).astype(np.int32)
    if verbose:
        print("    段 %x  %d float  变化 %.2f%%" % (lo, n, 100.0 * ch.sum() / max(1, n)),
              flush=True)

    st_starts = windows_with_changes(ch, STATE_N, MIN_CHG_STATE)
    el_starts = windows_with_changes(ch, ELEM_N, MIN_CHG_ELEM)
    if st_starts.size == 0 or el_starts.size == 0:
        return []
    el_starts = np.sort(el_starts)

    # 最近邻（O((n+m) log m)），一次算完
    pos = np.searchsorted(el_starts, st_starts)
    pos = np.clip(pos, 0, el_starts.size - 1)
    left = np.clip(pos - 1, 0, el_starts.size - 1)
    d_l = np.abs(st_starts - el_starts[left])
    d_r = np.abs(st_starts - el_starts[pos])
    use_left = d_l <= d_r
    ej = np.where(use_left, el_starts[left], el_starts[pos])
    gap = np.where(use_left, d_l, d_r) * 4
    sel = gap <= NEAR
    if not np.any(sel):
        return []
    st_starts = st_starts[sel]
    ej = ej[sel]
    gap = gap[sel]

    out = []
    order = np.argsort(-gap)[::-1]          # 间隔小的优先（同一 arena）
    seen_e = []
    for k in order:
        if len(out) >= 40:
            break
        si = int(st_starts[k])
        ee = int(ej[k])
        if any(abs(ee - x) < 4 for x in seen_e):
            continue
        st = a[si:si + STATE_N]
        el = a[ee:ee + ELEM_N]
        if not (sane(st) and sane(el)):
            continue
        seen_e.append(ee)
        out.append({"seg": [lo, hi],
                    "state": lo + si * 4, "state_chg": int(ch[si:si + STATE_N].sum()),
                    "state_std": round(float(np.nanstd(st)), 4),
                    "elem": lo + ee * 4, "elem_chg": int(ch[ee:ee + ELEM_N].sum()),
                    "elem_std": round(float(np.nanstd(el)), 4),
                    "gap": int(gap[k])})
    out.sort(key=lambda r: (-r["elem_chg"], r["gap"]))
    return out


def segs(rd, pid, min_mb=8):
    return PQ.big_segs(min_bytes=min_mb * 1024 * 1024)


def parse_seg(s):
    lo, hi = s.split("-")
    return int(lo, 16), int(hi, 16)


def dump(addr, n=ELEM_N, cols=19):
    rd = nrtread.open_reader()
    buf = read_seg(rd, addr, addr + n * 4)
    print("dump 0x%x  %d float（按 %d 列排）" % (addr, n, cols))
    rows = n // cols
    for r in range(min(rows, 24)):
        vals = buf[r * cols:(r + 1) * cols]
        print("  [%3d] %s" % (r, " ".join("%8.4f" % v for v in vals)))
    print("  min=%.4f max=%.4f mean=%.4f std=%.4f"
          % (np.nanmin(buf), np.nanmax(buf), np.nanmean(buf), np.nanstd(buf)))


def show():
    with open(OUT, "r", encoding="utf-8") as f:
        d = json.load(f)
    print("pid %s  ts %s  候选 %d"
          % (d.get("pid"), time.strftime("%H:%M:%S", time.localtime(d.get("ts", 0))),
             len(d.get("cands", []))))
    for r in d.get("cands", []):
        print("  state=0x%-14x (chg %4d std %7.4f)  elem=0x%-14x (chg %4d std %7.4f)  gap=%d"
              % (r["state"], r["state_chg"], r["state_std"],
                 r["elem"], r["elem_chg"], r["elem_std"], r["gap"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--segs", nargs="*", help="只扫这些段，格式 lo-hi（hex）")
    ap.add_argument("--addr", help="只扫该地址附近 --span 字节")
    ap.add_argument("--span", type=int, default=256 * 1024)
    ap.add_argument("--min-mb", type=int, default=8)
    ap.add_argument("--dump", help="dump 指定地址")
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()

    if args.show:
        show()
        return
    if args.dump:
        dump(int(args.dump, 16))
        return

    rd = nrtread.open_reader()
    pid = rd.pid()
    print("[mem] pid=%s  state=%d维/%d字节  elem=%d维/%d字节  near=%dKB"
          % (pid, STATE_N, STATE_N * 4, ELEM_N, ELEM_N * 4, NEAR // 1024))

    if args.addr:
        a = int(args.addr, 16)
        todo = [(max(0, a - args.span // 2), a + args.span // 2)]
    elif args.segs:
        todo = [parse_seg(s) for s in args.segs]
    else:
        todo = segs(rd, pid, args.min_mb)
        print("[mem] 候选段 %d 个，共 %.1f MB"
              % (len(todo), sum((h - l) / 1048576.0 for l, h in todo)), flush=True)

    allc = []
    t0 = time.time()
    for i, (lo, hi) in enumerate(todo, 1):
        print("  [%d/%d] %x-%x (%.1f MB)" % (i, len(todo), lo, hi, (hi - lo) / 1048576.0),
              flush=True)
        try:
            allc += scan_seg(rd, lo, hi)
        except Exception as e:
            print("    跳过：%s" % str(e)[:100], flush=True)
        if allc:
            allc.sort(key=lambda r: (-r["elem_chg"], r["gap"]))
            allc = allc[:40]
            with open(OUT, "w", encoding="utf-8") as f:
                json.dump({"pid": pid, "ts": time.time(), "cands": allc}, f,
                          ensure_ascii=False, indent=1)

    print("\n[done] %.1f s  候选 %d" % (time.time() - t0, len(allc)))
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "ts": time.time(), "cands": allc}, f,
                  ensure_ascii=False, indent=1)
    show()
    print("-> %s" % OUT)


if __name__ == "__main__":
    main()
