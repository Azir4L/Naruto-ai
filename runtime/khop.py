#!/usr/bin/env python
"""khop.py —— 按 B 站教程给的偏移链，从 KHPlayerActor 对象取世界坐标。

来源（B站 BV1fFhH66EoP 置顶评论）：
    数组类名：KHPlayerActor[]
    坐标:  对象 -> 0x280 -> 0x20 -> 0x60 -> 0x18
    矩阵:  对象 -> 0x38 -> 0x18 -> 0x38 -> 0x20 -> 0x10 -> 0x90 -> 0x10 -> 0x2E4

本脚本做三件事：
  1. 用 nrtclass 找到 KHPlayerActor 的 klass* 和全部实例对象地址；
  2. 对每个实例按坐标链逐级解引用，把末级当 3 个 float32 读出来；
  3. 过滤掉非法的（指针不在堆区、坐标全 0、超出决斗场包围盒）。

用法：
    py khop.py --class KHPlayerActor            # 列出所有实例的坐标
    py khop.py --chain 0x280,0x20,0x60,0x18     # 换链
"""
import os
import sys
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrt_state as S
import relaunch as R

PTR_LO = 0x7da000000000
PTR_HI = 0x7da900000000
BOX = 20.0


def _rd():
    return S.reader(), S._pid_int()


def klass_of(name="KHPlayerActor"):
    """返回 (klass, [inst...])"""
    p = S._pid_int()
    out = R.su("/data/local/tmp/nrtclass --pid %d --class %s 2>&1" % (p, name)).stdout or ""
    klass = None
    insts = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("[class] SELECT klass*="):
            klass = int(line.split("klass*=")[1].split()[0], 16)
        elif line.startswith("obj="):
            try:
                insts.append(int(line.split("obj=")[1], 16))
            except Exception:
                pass
    return klass, insts


def _u64(rd, addr):
    buf, _ = rd.read_block(addr, 8)
    if len(buf) < 8:
        return None
    return struct.unpack("<Q", buf[:8])[0]


def deref(rd, addr, depth_chain):
    """逐级解引用（64 位指针）；返回 (最终地址, 中间值列表)。失败返回 (None, vals)。"""
    vals = []
    a = addr
    for off in depth_chain:
        nxt = _u64(rd, a + off)
        if nxt is None:
            return None, vals
        vals.append(nxt)
        if not (PTR_LO <= nxt < PTR_HI):
            return None, vals
        a = nxt
    return a, vals


def read_vec3(rd, addr):
    try:
        buf, _ = rd.read_block(addr, 12)
    except Exception:
        return None
    if len(buf) < 12:
        return None
    return struct.unpack("<3f", buf[:12])


def scan_chain(chain=(0x280, 0x20, 0x60, 0x18), name="KHPlayerActor", show=40):
    rd, pid = _rd()
    klass, insts = klass_of(name)
    print("[khop] pid=%d klass=%s 实例 %d 个" % (pid, hex(klass) if klass else None, len(insts)))
    rows = []
    for o in insts:
        end, vals = deref(rd, o, chain)
        if end is None:
            continue
        v = read_vec3(rd, end)
        if v is None:
            continue
        x, y, z = v
        if not (-BOX < x < BOX and -BOX < y < BOX and -BOX < z < BOX):
            continue
        if x == 0.0 and y == 0.0 and z == 0.0:
            continue
        rows.append((o, end, v, vals))
    print("[khop] 合法坐标 %d 个" % len(rows))
    for o, end, v, vals in rows[:show]:
        print("   obj=%#x  end=%#x  pos=[%.3f, %.3f, %.3f]  chain=%s"
              % (o, end, v[0], v[1], v[2], [hex(x) for x in vals]))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cls", default="KHPlayerActor")
    ap.add_argument("--chain", default="0x280,0x20,0x60,0x18")
    ap.add_argument("--show", type=int, default=40)
    a = ap.parse_args()
    chain = tuple(int(x, 0) for x in a.chain.split(","))
    scan_chain(chain=chain, name=a.cls, show=a.show)


if __name__ == "__main__":
    main()
