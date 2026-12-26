"""
mem_scan.py —— 用 --dump 差分定位角色坐标（PC 侧完全控制时序）

为什么改成这个架构
------------------
之前把「快照 + 等待 + 注入移动」全塞进设备侧 C 程序，靠 sleep 猜时序，
结果快照 B 经常在移动之前就拍完了，diff 全 0（踩过两次）。
改成 PC 侧控制时序后，每一步都可验证：

    dump1  →  确认 n 变了/没变  →  注入移动(WASD)  →  dump2  →  逐 float 差分

判据（三轮叠加，避免滑动窗口假阳性）
-----------------------------------
1) **静止差分**：dump1 与 dump1b（间隔 1.5s，不动）必须逐 float 完全相同。
   动画、计时器、粒子都在这轮出局。
2) **移动差分**：dump2 相对 dump1 的位移落在 [min_d, max_d]。
3) **边界锁定**：真 position 是连续 3 float，前一个（quat.w）和后一个
   （scale.x）在移动前后变化都很小 —— 否则同一个三元组会在 k-2..k
   三个位置被重复报出。

输入用 WASD（mumu_win.keybd_event），不经 uinput 摇杆 —— 用户实测
摇杆方向映射不稳，而 WASD 让游戏自己处理朝向换算。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mem_truth as T
import mumu_win as W
import nrt_mem as M

DEV = T.DEV
CLASS_CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "..", "models", "klass.json")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "..", "models", "pos_bind.json")

# 一批候选偏移：由上一轮 diffx3 命中聚出来的高密度区
CAND_OFFS = [1, 15, 16, 17, 28, 54, 65, 66, 73, 77, 83, 93, 97, 101,
             110, 123, 140, 176, 177, 212, 213, 214, 315, 400, 404]

user32 = ctypes.windll.user32
VK = {"w": 0x57, "a": 0x41, "s": 0x53, "d": 0x44,
      "j": 0x4A, "k": 0x4B, "l": 0x4C, "i": 0x49, "u": 0x55, "o": 0x4F}


def sh(cmd, timeout=120):
    r = M.su(cmd, timeout=timeout)
    return r[1] if isinstance(r, (tuple, list)) else (r or "")


def pick_klass():
    if os.path.exists(CLASS_CACHE):
        try:
            with open(CLASS_CACHE, encoding="utf-8") as fp:
                d = json.load(fp)
            if d.get("pid") == M.game_pid():
                return int(d["klass"], 16)
        except Exception:
            pass
    k, refs = T.build_class()
    if not k:
        return 0
    os.makedirs(os.path.dirname(CLASS_CACHE), exist_ok=True)
    with open(CLASS_CACHE, "w", encoding="utf-8") as fp:
        json.dump(dict(pid=M.game_pid(), klass="0x%x" % k, refs=refs), fp)
    return k


def dump(klass, offs):
    """返回 {inst: [ (x,y,z) per offset ]}"""
    r = sh("%s/nrtclass --pid %d --dump --klass 0x%x --offs %s 2>/dev/null"
           % (DEV, M.game_pid(), klass, ",".join(str(o) for o in offs)),
           timeout=180)
    i = r.find('{"t"')
    if i < 0:
        return {}
    try:
        obj = json.loads(r[i:])
    except Exception:
        return {}
    out = {}
    for row in obj.get("rows", []):
        out[row["nat"]] = row["v"]
    return out


def key_hold(k, ms):
    vk = VK[k]
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(ms / 1000.0)
    user32.keybd_event(vk, 0, 2, 0)


def diff_static(d1, d2):
    """两轮静止 dump 完全相同的 (nat, offset) 才算稳定"""
    stable = set()
    for nat, v1 in d1.items():
        v2 = d2.get(nat)
        if v2 is None:
            continue
        for k, (a, b) in enumerate(zip(v1, v2)):
            if a is None or b is None:
                continue
            try:
                if all(abs(a[j] - b[j]) < 1e-6 for j in range(3)):
                    stable.add((nat, k))
            except Exception:
                pass
    return stable


def diff_move(d1, d2, stable, min_d, max_d, offs):
    hits = []
    for nat, v1 in d1.items():
        v2 = d2.get(nat)
        if v2 is None:
            continue
        for k, (a, b) in enumerate(zip(v1, v2)):
            if (nat, k) not in stable:
                continue
            try:
                dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
            except Exception:
                continue
            d = (dx * dx + dy * dy + dz * dz) ** 0.5
            if d < min_d or d > max_d:
                continue
            # 边界锁定：相邻 float 也要稳定
            ok = True
            if k > 0:
                pa = v1[k - 1]
                pb = v2[k - 1]
                if abs(pa[0] - pb[0]) > 0.30:
                    ok = False
            if k + 1 < len(v1):
                na = v1[k + 1]
                nb = v2[k + 1]
                if abs(na[0] - nb[0]) > 0.30:
                    ok = False
            if not ok:
                continue
            hits.append(dict(nat=nat, off=offs[k], a=a, b=b, d=round(d, 4)))
    hits.sort(key=lambda h: -h["d"])
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default="d")
    ap.add_argument("--hold", type=int, default=1200)
    ap.add_argument("--min-d", type=float, default=1.0)
    ap.add_argument("--max-d", type=float, default=40.0)
    ap.add_argument("--idle", type=float, default=1.5)
    ap.add_argument("--no-focus", action="store_true")
    ap.add_argument("--inject", default="uinput", choices=["uinput", "wasd"],
                    help="uinput=走 nrtctl act1（已验证能真移动）；wasd=宿主键盘")
    args = ap.parse_args()

    hwnd = W.find_device_window()
    if hwnd and not args.no_focus:
        W.focus(hwnd)
        time.sleep(0.6)

    klass = pick_klass()
    if not klass:
        print("建类表失败")
        return 1
    print("klass=0x%x  偏移 %d 个" % (klass, len(CAND_OFFS)))

    print("[1] dump1 …")
    d1 = dump(klass, CAND_OFFS)
    print("    %d 个实例" % len(d1))
    time.sleep(args.idle)

    print("[2] dump1b（静止对照）…")
    d1b = dump(klass, CAND_OFFS)
    stable = diff_static(d1, d1b)
    print("    静止稳定 (nat,off) 组合 %d 个" % len(stable))

    if args.inject == "uinput":
        d = int(args.key) if args.key.isdigit() else 2
        print("[3] uinput act1 %d，按住 %dms …" % (d, args.hold))
        sh("%s/nrtctl \"act1 %d\"" % (DEV, d))
        time.sleep(args.hold / 1000.0)
        sh("%s/nrtctl release" % DEV)
    else:
        print("[3] 注入 %s 键 %dms …" % (args.key, args.hold))
        key_hold(args.key, args.hold)
    time.sleep(0.6)

    print("[4] dump2 …")
    d2 = dump(klass, CAND_OFFS)
    hits = diff_move(d1, d2, stable, args.min_d, args.max_d, CAND_OFFS)
    print("    位移候选 %d 条" % len(hits))
    for h in hits[:15]:
        print("      nat=%s off=%d  %s → %s  d=%.2f"
              % (h["nat"], h["off"],
                 ["%.2f" % x for x in h["a"]], ["%.2f" % x for x in h["b"]], h["d"]))

    if hits:
        best = hits[0]
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as fp:
            json.dump(dict(pid=M.game_pid(), klass="0x%x" % klass,
                           nat=best["nat"], float_offset=best["off"],
                           pos_addr="0x%x" % (int(best["nat"], 16) + best["off"] * 4),
                           key=args.key, ts=time.time()), fp, indent=2)
        print("[5] 写入 %s" % os.path.normpath(OUT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
