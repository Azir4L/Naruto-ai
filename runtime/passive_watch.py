#!/usr/bin/env python
"""passive_watch.py —— 纯被动监控：不扫内存、不注入，只读已知的固定地址。

用途
----
用户连续遇到闪退后，需要区分「崩溃与我们的主动操作有关」还是「环境性问题」。
本脚本每拍只做三件事：
    1. 读 2 个血量地址（各 4 字节）
    2. 读 1 个奥义点地址（4 字节）
    3. 读 self/opp 坐标地址（各 12 字节，若缓存有效）
合计不到 60 字节，不触碰任何扫描逻辑。

同时每秒记一次 pid / 前台，这样一旦崩溃就能立刻知道是第几拍、
以及那一拍之前我们做了什么（什么都没做 = 强证据指向环境）。

用法
----
    py passive_watch.py --secs 300
    py passive_watch.py --secs 300 --log ../.cap/passive.jsonl
"""
import os
import sys
import json
import time
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

LOG = os.path.join(HERE, "..", ".cap", "passive.jsonl")


def load_addrs():
    """从缓存里取所有已知地址；缓存失效就返回空表（仍可观察 pid）。"""
    out = {}
    import nrt_state as S
    rec = S.load() or {}
    for key, side, off in (("self_cur", "self", 0x18), ("opp_cur", "opp", 0x18)):
        v = rec.get(key)
        if v:
            v = int(v, 16) if isinstance(v, str) else int(v)
            out["hp_" + side] = v
    try:
        import orb_mem
        a = orb_mem._S.get("addr")
        if a:
            out["orb"] = int(a, 16) if isinstance(a, str) else int(a)
    except Exception:
        pass
    cp = os.path.join(HERE, "..", "models", "pos_field.json")
    if os.path.exists(cp):
        try:
            d = json.load(open(cp, encoding="utf-8"))
            for side in ("self", "opp"):
                a = d.get(side + "_cur")
                if a:
                    out["pos_" + side] = int(a, 16)
        except Exception:
            pass
    return out


def alive():
    import relaunch as R
    p = R.su("pidof com.tencent.KiHan").stdout.strip()
    f = R.focus()
    return p, f


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=int, default=300)
    ap.add_argument("--hz", type=float, default=1.0)
    ap.add_argument("--log", default=LOG)
    a = ap.parse_args()

    import nrt_state as S
    os.makedirs(os.path.dirname(a.log), exist_ok=True)
    fh = open(a.log, "a", encoding="utf-8")

    pid = S._pid_int()
    rd = S.reader()
    if rd and pid:
        rd.set_pid(pid)
    addrs = load_addrs()
    print("[passive] pid=%s  地址 %d 个: %s" % (pid, len(addrs),
                                                ", ".join(sorted(addrs))))
    print("[passive] 纯被动模式：只读固定地址，不扫描、不注入、不截图")

    t0 = time.time()
    n = 0
    crashes0 = None
    try:
        import crash_probe as CP
        crashes0 = CP.crash_count()
        print("[passive] 起始崩溃计数 = %d" % crashes0)
    except Exception:
        CP = None

    while time.time() - t0 < a.secs:
        n += 1
        rec = {"i": n, "t": round(time.time() - t0, 1)}
        p, foc = alive()
        rec["pid"] = p
        rec["focus"] = "KiHan" if "KiHan" in (foc or "") else (foc or "")[:60]
        # 只读固定地址
        for k, addr in addrs.items():
            try:
                if k.startswith("pos_"):
                    buf, _ = rd.read_block(addr, 12)
                    rec[k] = [round(v, 2) for v in struct.unpack("<3f", buf)]
                else:
                    buf, _ = rd.read_block(addr, 4)
                    rec[k] = struct.unpack("<i", buf)[0]
            except Exception as e:
                rec[k] = str(e)[:20]
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()
        if n % 10 == 0:
            print("[passive] %ds  pid=%s  focus=%s  %s"
                  % (rec["t"], p, rec["focus"],
                     {k: v for k, v in rec.items()
                      if k in ("hp_self", "hp_opp", "orb")}))
        if CP and n % 20 == 0:
            c = CP.crash_count()
            if crashes0 is not None and c > crashes0:
                print("[passive] !! 新增游戏崩溃 %d 次（本拍之前我们只做了只读）"
                      % (c - crashes0))
                crashes0 = c
        time.sleep(max(0.05, 1.0 / a.hz))

    fh.close()
    print("[passive] 结束，%d 拍，日志 %s" % (n, a.log))
    if CP and crashes0 is not None:
        print("[passive] 期间新增崩溃 %d 次" % (CP.crash_count() - crashes0))


if __name__ == "__main__":
    main()
