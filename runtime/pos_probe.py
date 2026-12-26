#!/usr/bin/env python
"""找 fighter table 里的「位置」字段（读内存定位，不用视觉）。

思路：
  1. fighter table 已知布局：base+0x18 cur_hp / base+0x20 max_hp
  2. 在 ±0x4000 里找符合世界坐标特征的 float32（|v| < 3000，且成三元组）
  3. 因果验证：按住方向键移动 → 位置字段必须跟着变；松手不动 → 必须不动
  4. 更强判据：用面板「改变敌人位置」把对手传送到我方身边
     → 对手的 pos 字段应该跳到和 我方 pos 非常接近的值（这是几乎无法伪装的信号）

用法：
  py pos_probe.py --dump            # 打印 table 里的 float 候选
  py pos_probe.py --move            # 移动前后差分，列出变化槽
  py pos_probe.py --summon          # 改变敌人位置，验证「跳到重合」
"""
import os
import sys
import time
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np
import nrt_state as S
import panel as P
import relaunch as R
from nrtnet import ActClient

SPAN = 0x4000          # ±16 KB
POS_LIMIT = 3000.0     # 世界坐标绝对值上限（尺度未知，先宽）
MIN_ABS = 0.01


def reader():
    rd = S.reader()
    if not rd:
        raise SystemExit("nrtread 不可用")
    pid = S._pid_int()
    if rd.pid() != pid:
        rd.set_pid(pid)
    return rd, pid


def _addr(v):
    """cache 里的地址可能是 int，也可能是 '0x...' 字符串，两种都接。"""
    if isinstance(v, int):
        return v
    s = str(v)
    return int(s, 16) if s.lower().startswith("0x") else int(s)


def bases():
    rec = S.load()
    return _addr(rec["self_cur"]) - 0x18, _addr(rec["opp_cur"]) - 0x18


def read_f32(rd, addr, nwords):
    """按 float32 读 nwords 个 4 字节字。"""
    out = []
    CH = 200
    for i in range(0, nwords, CH):
        chunk = min(CH, nwords - i)
        vals = rd.read_f32([addr + 4 * (i + k) for k in range(chunk)])
        out.extend(vals)
    return np.array(out, dtype=np.float64)


def read_i32(rd, addr, nwords):
    out = []
    CH = 200
    for i in range(0, nwords, CH):
        chunk = min(CH, nwords - i)
        vals = rd.read_i32([addr + 4 * (i + k) for k in range(chunk)])
        out.extend(vals)
    return np.array(out, dtype=np.int64)


def plausible(v):
    return np.isfinite(v) & (np.abs(v) < POS_LIMIT) & (np.abs(v) > MIN_ABS)


def dump():
    rd, pid = reader()
    sb, ob = bases()
    print("pid %d\nself base %#x\nopp  base %#x\n" % (pid, sb, ob))
    for tag, b in (("SELF", sb), ("OPP", ob)):
        n = SPAN * 2 // 4
        f = read_f32(rd, b - SPAN, n)
        offs = np.arange(n) * 4 - SPAN
        ok = plausible(f)
        # 三元组：连续 3 个都是 plausible
        tri = ok[:-2] & ok[1:-1] & ok[2:]
        idx = np.where(tri)[0]
        print("--- %s  连续 3 个 plausible float 的三元组起点: %d ---" % (tag, len(idx)))
        for i in idx[:40]:
            print("  %+#08x  [%10.4f %10.4f %10.4f]" % (offs[i], f[i], f[i + 1], f[i + 2]))
        # 顺便报一下 ±0x100 的 int32，看有没有明显的枚举/tag
        print()


def snapshot(rd, base):
    n = SPAN * 2 // 4
    return read_f32(rd, base - SPAN, n), read_i32(rd, base - SPAN, n)


def move():
    """按住某个方向，比较前后每个槽的变化。"""
    rd, pid = reader()
    sb, ob = bases()
    act = ActClient()
    R.tap(*P.HUD_RESET)
    time.sleep(1.0)

    f0, i0 = snapshot(rd, sb)
    act.send("act1 2")          # E 方向，按住 0.6 s
    time.sleep(0.6)
    act.send("act1 8")          # 松手
    time.sleep(0.35)
    f1, i1 = snapshot(rd, sb)

    df = np.abs(f1 - f0)
    chg = np.where(df > 1e-4)[0]
    offs = np.arange(len(f0)) * 4 - SPAN
    print("=== SELF 移动后 float 变化槽: %d 个 ===" % len(chg))
    for i in chg[:60]:
        print("  %+#08x  %.4f -> %.4f" % (offs[i], f0[i], f1[i]))

    di = np.abs(i1 - i0)
    chi = np.where(di > 0)[0]
    print("\n=== SELF 移动后 int32 变化槽: %d 个 ===" % len(chi))
    for i in chi[:40]:
        print("  %+#08x  %d -> %d" % (offs[i], i0[i], i1[i]))


def summon():
    """把敌人传送到我方位置，验证 pos 字段重合。"""
    rd, pid = reader()
    sb, ob = bases()
    R.tap(*P.HUD_RESET)
    time.sleep(1.2)
    fs0, _ = snapshot(rd, sb)
    fo0, _ = snapshot(rd, ob)

    P.summon_enemy()
    time.sleep(1.2)
    fs1, _ = snapshot(rd, sb)
    fo1, _ = snapshot(rd, ob)

    offs = np.arange(len(fo0)) * 4 - SPAN
    # 对手变化量
    d = np.abs(fo1 - fo0)
    chg = np.where(d > 1e-4)[0]
    print("=== OPP 被传送后变化槽: %d 个 ===" % len(chg))
    for i in chg[:60]:
        print("  %+#08x  %.4f -> %.4f" % (offs[i], fo0[i], fo1[i]))

    # 重合检测：传送后 我方值 ≈ 对手值（同偏移）
    eq = (np.abs(fs1 - fo1) < 0.5) & plausible(fs1)
    idx = np.where(eq)[0]
    print("\n=== 传送后 SELF/OPP 同偏移重合（|差|<0.5）: %d 个 ===" % len(idx))
    for i in idx[:60]:
        print("  %+#08x  self=%10.4f  opp=%10.4f" % (offs[i], fs1[i], fo1[i]))


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else "--dump"
    if arg == "--dump":
        dump()
    elif arg == "--move":
        move()
    elif arg == "--summon":
        summon()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
