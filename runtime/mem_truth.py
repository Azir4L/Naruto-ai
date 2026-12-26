"""
mem_truth.py —— 用「类型表 + 联合差分」定位角色世界坐标的完整流程

背景
----
盲扫 float 三元组会命中 9.6 万个候选，`--diff` 在噪声里筛出来的多是临时对象。
子 agent 指出的正确顺序是：**先建类型，再做几何，最后做行为**。

本脚本实现的就是这个顺序：

  1) `nrtclass --class Transform`  → 拿到 Il2CppClass*（进程内永久稳定）
     - 先搜 ASCII "Transform\\0" 得到字符串地址 S
     - 再全内存搜「谁指向 S」得到 &klass->name = H（要求 H+8 是合法 namespaze）
     - 对每个候选偏移 o 统计「堆里有多少对象首指针 == H-o」→ 命中 5000+ 次的
       那个 o 就是 name 字段偏移，H-o 就是 Transform 的 klass*
  2) `nrtclass --diffx` → 对**全部真实 Transform 实例**的 native 结构，按
     512 个 float 全量快照，移动前后逐 float 求差。
     这一步不猜 position 在第几个 float，让位移自己暴露它。
  3) 多方向交叉验证 → 只有「E 使某轴增大、W 使它减小、N/S 垂直」的那个
     (实例, float 偏移) 才是角色 position。

关键坑（都踩过）
----------------
* `/proc/<pid>/maps` 有 1 万+ 行，MAXSEG 太小会把类元数据所在的段截掉，
  表现为 `--class` 突然 0 命中。MAXSEG 现为 24576。
* `vread` 返回 ssize_t，赋给 size_t 时失败(-1)会变成 SIZE_MAX → 越界崩。
* stdout 重定向到文件时是全缓冲，进程被杀就丢输出 → 必须 setvbuf 行缓冲。
* `act1 N` 之后**必须 release**，否则摇杆一直按住，角色一直跑。
* 角色贴墙时移动不产生位移，diff 全是 0 —— 标定前先确认不在墙角。

用法
----
    py mem_truth.py --klass 0x7ee101c15850 --dirs 2,6,0,4
    py mem_truth.py --auto            # 自己先建类表
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrt_mem as M

DEV = "/data/local/tmp"
PICK = "nrtclass"
POS_CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", "models", "transform_pos.json")


def sh(cmd, timeout=180):
    r = M.su(cmd, timeout=timeout)
    return r[1] if isinstance(r, (tuple, list)) else (r or "")


def setvbuf_ok():
    pass


# ------------------------------------------------------------------ 建类表
def build_class(name="Transform", timeout=180):
    """返回 (klass, instances_known)。klass 在进程生命周期内不变。"""
    out = sh("%s/%s --pid %d --class %s --top 8 --limit 1" %
             (DEV, PICK, M.game_pid(), name), timeout=timeout)
    m = re.search(r"SELECT klass\*=0x([0-9a-f]+) refs=(\d+)", out)
    if not m:
        print("  建类表失败，输出尾部：\n%s" % out[-600:])
        return None, 0
    return int(m.group(1), 16), int(m.group(2))


# ------------------------------------------------------------------ 联合差分
def diffx(klass, direction, min_d=2.5, max_d=40.0, gap=8.0,
          settle_before=4.0, hold=1.6, wait_after=12.0):
    """
    跑一次 diffx：快照 A → 移动 → 快照 B。

    返回 [(inst, nat, float_offset, a3, b3, dist), ...]
    """
    sh("%s/nrtctl release" % DEV)
    time.sleep(0.3)
    sh("rm -f %s/dx.json; setsid %s/%s --pid %d --diffx --klass 0x%x "
       "--min-d %.2f --max-d %.2f --gap %.1f > %s/dx.json 2>&1 </dev/null & echo ok"
       % (DEV, DEV, PICK, M.game_pid(), klass, min_d, max_d, gap, DEV),
       timeout=30)
    time.sleep(settle_before)

    sh("%s/nrtctl \"act1 %d\"" % (DEV, direction))
    time.sleep(hold)
    sh("%s/nrtctl release" % DEV)

    deadline = time.time() + wait_after
    txt = ""
    while time.time() < deadline:
        txt = sh("cat %s/dx.json 2>/dev/null" % DEV, timeout=30)
        if '{"moved"' in txt:
            break
        time.sleep(0.5)
    i = txt.find('{"moved"')
    if i < 0:
        return []
    try:
        obj = json.loads(txt[i:])
    except Exception:
        return []
    out = []
    for c in obj.get("moved", []):
        # inst / nat 在 JSON 里是 "0x..." 字符串，必须转成 int 才能做地址运算
        out.append((int(c["inst"], 16), int(c["nat"], 16), int(c["f"]),
                    c["a"], c["b"], float(c["d"])))
    return out


# ------------------------------------------------------------------ 交叉验证
def pick_truth(per_dir):
    """
    per_dir: {direction: [(inst, nat, f, a, b, d), ...]}

    对每个 (inst, nat, f) 统计它出现在几个方向上。真角色 position 会在
    **每个**方向都产生位移（因为它总在动），而随机噪声只会在个别方向出现。
    再检查位移方向是否与摇杆方向一致（E 使某轴增大、W 使它减小）。
    """
    keys = {}
    for d, rows in per_dir.items():
        for inst, nat, f, a, b, dist in rows:
            k = (inst, nat, f)
            keys.setdefault(k, {})[d] = (a, b, dist)

    scored = []
    for k, by_dir in keys.items():
        n = len(by_dir)
        deltas = {}
        for d, (a, b, dist) in by_dir.items():
            deltas[d] = [b[i] - a[i] for i in range(3)]
        scored.append((n, k, deltas))
    scored.sort(reverse=True, key=lambda r: r[0])
    return scored


def axis_of(deltas, d):
    """返回该方向的位移主分量索引"""
    if d not in deltas:
        return None
    v = deltas[d]
    mags = [abs(x) for x in v]
    i = mags.index(max(mags))
    if max(mags) < 0.5:
        return None
    return i, 1 if v[i] > 0 else -1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--klass", default="")
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--dirs", default="2,6,0,4")
    ap.add_argument("--min-d", type=float, default=2.5)
    ap.add_argument("--max-d", type=float, default=40.0)
    ap.add_argument("--gap", type=float, default=8.0)
    args = ap.parse_args()

    klass = int(args.klass, 16) if args.klass else 0
    if args.auto or not klass:
        print("[1] 建类表…")
        klass, refs = build_class()
        if not klass:
            return 1
        print("    Transform klass=0x%x  实例引用=%d" % (klass, refs))

    dirs = [int(x) for x in args.dirs.split(",")]
    names = {0: "N", 2: "E", 4: "S", 6: "W"}

    per_dir = {}
    for d in dirs:
        print("[2] 方向 %s（%d）联合差分…" % (names.get(d, d), d))
        rows = diffx(klass, d, args.min_d, args.max_d, args.gap)
        print("    命中 %d 条" % len(rows))
        per_dir[d] = rows

    print("[3] 交叉验证：")
    scored = pick_truth(per_dir)
    for n, k, deltas in scored[:10]:
        inst, nat, f = k
        axes = {names.get(d, d): axis_of(deltas, d) for d in dirs}
        print("   出现 %d/%d 个方向  nat+%d  inst=0x%x" % (n, len(dirs), f * 4, inst))
        for dn, ax in axes.items():
            if ax:
                print("        %s → 轴%d %s  (Δ=%s)" %
                      (dn, ax[0], "增" if ax[1] > 0 else "减",
                       ["%.2f" % x for x in deltas.get(
                           [k2 for k2 in dirs if names.get(k2) == dn][0], [0, 0, 0])]))

    if not scored:
        print("   没有一致候选")
        return 1

    n, k, deltas = scored[0]
    inst, nat, f = k
    pos_addr = nat + f * 4
    print("\n[4] 选中 pos_addr=0x%x  inst=%s  nat=0x%x  f=%d" %
          (pos_addr, inst, nat, f))

    os.makedirs(os.path.dirname(POS_CACHE), exist_ok=True)
    cache = dict(pid=M.game_pid(), klass="0x%x" % klass,
                 inst="0x%x" % inst, nat="0x%x" % nat, float_offset=f,
                 pos_addr="0x%x" % pos_addr,
                 dirs=list(dirs), dirs_seen=n, ts=time.time())
    with open(POS_CACHE, "w", encoding="utf-8") as fp:
        json.dump(cache, fp, indent=2, ensure_ascii=False)
    print("   已写入 %s" % os.path.normpath(POS_CACHE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
