"""pos_window —— 判断「攻击期间坐标读到垃圾」是「偏移变了」还是「地址被复用」。

现象（2026-11-08）：
    空闲时 self=(-7.68,-1.20,-1.20) h=0.000 / opp=(-7.70,-0.65,-0.75) h=0.074，一切正常；
    一旦连续平A攻击，self 出现 (-10.543,-1.20,-1.20)（出场地！），
    opp 出现 (-6.804,+3.446,-0.754)（高度 2.97，正常击飞只有 0.49）。

    我方是**攻击方**、站着不动，hself 却从 0 漂到 0.804 ——
    不可能是被打飞，只能说明这两个地址在读别的东西。

两种可能：
    A. 位置三元组的**偏移**在战斗态下不是 +0/+4/+8（对象重排 / 字段移动）；
    B. 地址本身被**对象池复用**（同一槽位现在装的是弹道/特效）。

判据：把 addr 前后 ±0x80 按 float32 全打出来，看有没有别的偏移给出
「x∈[-8.6,8.6] & y∈[-3.5,0.5] & z∈[-3.5,0.5]」的合理三元组。
    → 有  ⇒ A（偏移问题，改 POS_OFF 即可）
    → 没有 ⇒ B（地址失效，必须重定位）

跑法（cwd=runtime/）：
    py -u pos_window.py --secs 14 --pattern attack
"""
import os
import sys
import time
import struct
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SPAN_LO, SPAN_HI = -8.6, 8.6
Y_LO, Y_HI = -3.5, 0.5
Z_LO, Z_HI = -3.5, 0.5


def _plausible(x, y, z):
    if not all(-1e6 < v < 1e6 for v in (x, y, z)):
        return False
    if abs(y - z) > 2.0:        # 站立时 y≈z
        return False
    return (SPAN_LO <= x <= SPAN_HI) and (Y_LO <= y <= Y_HI) and (Z_LO <= z <= Z_HI)


def scan(nrt_read, addr, half=0x80):
    """在 addr±half 里找所有合理的 (x,y,z) 三元组，返回 [(off, x, y, z)]。"""
    base = addr - half
    n = (2 * half) // 4 + 3
    try:
        vals = nrt_read(base, n)
    except Exception as e:
        return [("ERR", str(e), 0.0, 0.0)]
    out = []
    for i in range(len(vals) - 2):
        x, y, z = vals[i], vals[i + 1], vals[i + 2]
        if _plausible(x, y, z):
            out.append((i * 4 - half, x, y, z))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=float, default=14.0)
    ap.add_argument("--pattern", default="attack")
    ap.add_argument("--samples", type=int, default=6)
    a = ap.parse_args()

    import pos_live as PL
    import nrtread
    import nrt_hold as NH
    import nrtnet

    rd = nrtread.open_reader()
    pid = PL.refresh_pid()

    def read_floats(addr, n):
        # 用 block_bin 拿裸字节再解 f32（这里只看诊断，慢一点没关系）
        raw = rd.block_bin(addr, n * 4)
        return list(struct.unpack("<%df" % n, raw))

    act = None
    if a.pattern != "idle":
        try:
            act = nrtnet.ActClient()
        except Exception as e:
            print("[warn] ActClient: %s" % e)

    sa, oa = PL.SELF_ADDR, PL.OPP_ADDR
    print("pid=%s self=0x%x opp=0x%x" % (pid, sa, oa))

    t0 = time.time()
    last = 0.0
    got = 0
    while time.time() - t0 < a.secs and got < a.samples:
        now = time.time()
        if act is not None and now - last >= 0.45:
            last = now
            try:
                NH.press(act, 9 if a.pattern == "attack" else 12)
            except Exception:
                pass
        st = PL.read()
        s, o = st["self"], st["opp"]
        print("\n[t=%5.2f] 当前读数 self=%s opp=%s hself=%.3f"
              % (now - t0, s, o, st["hself"]))
        if abs(s[0]) <= 8.6 and -3.5 <= s[1] <= 0.5:
            time.sleep(0.15)
            continue        # 正常帧不用扫
        got += 1
        for tag, addr in (("SELF", sa), ("OPP", oa)):
            cand = scan(read_floats, addr, half=0x80)
            # 只报和我们已知位置接近的（同段同族），并限制条数
            keep = [c for c in cand if isinstance(c[0], int)][:6]
            print("   %s ±0x80 合理三元组 %d 个%s"
                  % (tag, len(keep), "" if keep else "  ← 没有（地址失效）"))
            for off, x, y, z in keep:
                print("      off %+4d  (%+7.3f, %+7.3f, %+7.3f)" % (off, x, y, z))
        time.sleep(0.15)

    if got == 0:
        print("\n!! 整轮没抓到异常帧 —— 这次攻击没触发脏读（可以重跑或加长）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
