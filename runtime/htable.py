#!/usr/bin/env python
"""定位「哪张 fighter table 是我方、哪张是对手」，并落盘 models/hp_side.json。

为什么要单独做这件事
------------------
训练场里用血条颜色（红）比对就能分清左右，但**实战 HUD 两条血条颜色一样、位置
也不同**，`hp_bar.red_ratio` 在实战里读不到我方（读成 0）。所以实战必须换判据。

判据（按可靠性排序，逐条尝试）
------------------------------
P1  **技能探针**：对两张表读出 cur → 放一发技能 → 再读。掉血的那张 = opp，
    另一张 = self。最直接，但技能可能落空。
P2  **结构差分**：两张表 0x400 字节逐 4 字节比对，找「稳定不同」的偏移。
    实测 0x0F8/0x100/0x198/0x1B8 是结构指纹（两边相同），
    阵营/槽位类字段会在某个偏移上取 0/1 或 1/2/3 —— 用它做映射，
    再用 P1 或人工确认一次方向。
P3  **地址顺序**（兜底）：同进程内 self/opp 的相对大小是固定的，
    记下来后同进程内复用（`models/hp_side.json` 里带 pid）。

用法
----
    py htable.py --probe          # 走 P1+P2，打印所有差异偏移，写 models/hp_side.json
    py htable.py --show           # 只读当前映射与两张表的血量
"""
import os
import sys
import json
import time
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrt_state as S

MODELS = os.path.join(HERE, "..", "models")
SIDE = os.path.join(MODELS, "hp_side.json")
HP_FULL = 3105960
FINGERPRINT = {0x0F8: 124238, 0x100: 256, 0x198: 1, 0x1B8: 65792}


def _pid():
    return int(S._pid_int())


def tables(rd=None, pid=None):
    """返回 [(base, cur, max)]，只保留指纹对得上的真 fighter table。"""
    rd = rd or S.reader()
    pid = pid or _pid()
    copies = S.find_max_copies()
    bases = []
    for m in copies:
        b = int(m) - 0x20
        bases.append(b)
    # 去重
    bases = sorted(set(bases))
    out = []
    for b in bases:
        try:
            buf, bad = rd.read_block(b, 0x200)
            if bad:
                continue
            ok = True
            for off, want in FINGERPRINT.items():
                if struct.unpack_from("<I", buf, off)[0] != want:
                    ok = False
                    break
            if not ok:
                continue
            cur = struct.unpack_from("<i", buf, 0x18)[0]
            mx = struct.unpack_from("<i", buf, 0x20)[0]
            if mx != HP_FULL:
                continue
            out.append((b, cur, mx))
        except Exception:
            continue
    return out


def diff_fields(rd, a, b, span=0x400, base_off=0x18):
    """两张表逐 4 字节比对，返回 (偏移, a值, b值) 列表（只保留两边都像小整数的）。"""
    bufa, _ = rd.read_block(a, span)
    bufb, _ = rd.read_block(b, span)
    out = []
    for off in range(base_off, span - 4, 4):
        va = struct.unpack_from("<i", bufa, off)[0]
        vb = struct.unpack_from("<i", bufb, off)[0]
        if va == vb:
            continue
        if -10000 < va < 10000 and -10000 < vb < 10000:
            out.append((off, va, vb))
    return out


def probe(verbose=True):
    rd = S.reader()
    pid = _pid()
    ts = tables(rd, pid)
    if len(ts) < 2:
        raise SystemExit("只找到 %d 张 fighter table（需要 2 张）；先进战斗再跑" % len(ts))
    ts = ts[:2]
    (b0, c0, m0), (b1, c1, m1) = ts
    if verbose:
        print("[table] pid=%d" % pid)
        for b, c, m in ts:
            print("   %#x  cur=%d (%.3f)" % (b, c, c / m))

    # ---- P2 结构差分 ----
    dd = diff_fields(rd, b0, b1)
    if verbose:
        print("[diff] 0x18..0x400 之间不同的偏移 %d 个：" % len(dd))
        for off, va, vb in dd[:20]:
            print("   +%#05x  a=%d  b=%d" % (off, va, vb))

    # ---- P1 技能探针 ----
    import nrt_state  # noqa
    from nrtnet import ActClient
    # 2026-11-04 修：以前直接放技能，距离远就落空 → 两张表都不掉血 → 「探针未分出」。
    # 训练场可以先把敌人传送到身边（「改变敌人位置」），保证必中。
    try:
        import panel as P
        P.summon_enemy()
        if verbose:
            print("[probe] 已召唤敌人贴身")
    except Exception as e:
        print("[probe] 召唤失败（继续盲打）: %r" % (e,))
    act = ActClient()
    a0, a1 = c0, c1
    act.send("act1 10")          # 一技能
    time.sleep(1.1)
    rd2 = S.reader()
    na = struct.unpack_from("<i", rd2.read_block(b0, 0x40)[0], 0x18)[0]
    nb = struct.unpack_from("<i", rd2.read_block(b1, 0x40)[0], 0x18)[0]
    if verbose:
        print("[probe] 放一发技能：%#x %d->%d    %#x %d->%d"
              % (b0, a0, na, b1, a1, nb))

    if nb < a1 and na == a0:
        self_b, opp_b = b0, b1
        how = "技能探针(b1 掉血)"
    elif na < a0 and nb == a1:
        self_b, opp_b = b1, b0
        how = "技能探针(b0 掉血)"
    else:
        self_b, opp_b = None, None
        how = "探针未分出（技能可能落空）"

    if self_b is None:
        print("[probe] %s —— 请手动指定：py htable.py --set self=0x... opp=0x..." % how)
        return None

    data = {"pid": pid, "self": self_b, "opp": opp_b, "how": how, "t": time.time()}
    with open(SIDE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print("[table] 已保存 → %s  self=%#x  opp=%#x  (%s)"
          % (SIDE, self_b, opp_b, how))
    return data


def load_side():
    try:
        with open(SIDE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if int(d.get("pid", 0)) == _pid():
            return d
    except Exception:
        pass
    return None


def read_pair(rd=None):
    """按 models/hp_side.json 读双方血量，返回 (self_ratio, opp_ratio, raw)。

    实战 HUD 两条血条同一套颜色定义、`hp_bar.red_ratio` 会把我方读成 0，
    所以实战一律走这个函数，不再靠血条颜色分左右。
    """
    d = load_side()
    if not d:
        return None
    rd = rd or S.reader()
    try:
        # **不要用 read_block / block_bin**（2026-11-04）：设备侧 nrtread 是单连接串行
        # 服务，B 命令一旦遇到未映射页就会把整条连接拖到 socket 超时（实测 20 s），
        # 20 Hz 的面板循环会被直接卡死。这里只要 4 个 int32，走一次 R 命令即可，
        # 实测 0.5 ms。
        s_base, o_base = int(d["self"]), int(d["opp"])
        v = rd.read_i32([s_base + 0x18, s_base + 0x20, o_base + 0x18, o_base + 0x20])
        s_cur, s_max, o_cur, o_max = v
        if not (0 < s_max < 20000000 and 0 < o_max < 20000000):
            return None
        if not (0 <= s_cur <= s_max and 0 <= o_cur <= o_max):
            return None
        return (s_cur / s_max, o_cur / o_max, (s_cur, s_max, o_cur, o_max))
    except Exception:
        return None


def show():
    rd = S.reader()
    d = load_side()
    print("[side] cache:", d)
    for b, c, m in tables(rd):
        tag = ""
        if d:
            if b == int(d["self"]):
                tag = " ← self"
            elif b == int(d["opp"]):
                tag = " ← opp"
        print("   %#x  cur=%d  ratio=%.4f%s" % (b, c, c / m, tag))
    print("[read_pair]", read_pair(rd))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--set", default=None, help="self=0xAAA,opp=0xBBB")
    args = ap.parse_args()

    if args.show or not (args.probe or args.set):
        show()
        return
    if args.set:
        kv = dict(x.split("=") for x in args.set.split(","))
        d = {"pid": _pid(), "self": int(kv["self"], 16), "opp": int(kv["opp"], 16),
             "how": "manual", "t": time.time()}
        with open(SIDE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        print("[table] 已保存 →", SIDE, d)
        return
    probe()


if __name__ == "__main__":
    main()
