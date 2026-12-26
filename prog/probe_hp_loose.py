# -*- coding: utf-8 -*-
"""用技能探针判定两张 fighter table 谁是我方、谁是对手。

为什么需要：2026-11-13 设备重启后 pid 从 12875 变 2159，`FINGERPRINT` 的
`0x198:1 / 0x1B8:65792` 两个槽在这一局里读成 0（新版本加载期的中间态），
旧的四槽全等判据把两张真表都踢掉，`htable.tables()` 只剩 1 张。
实测只留 `0x0F8:124238 / 0x100:256` 两槽就能稳定选中那两张（31 个 max
候选里恰好命中 2 个），所以探针按「两槽判据 + max==HP_FULL」取候选。
"""
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "runtime"))

import nrt_state as S      # noqa: E402
import htable as H         # noqa: E402

LOOSE = {0x0F8: 124238, 0x100: 256}


def candidates(rd):
    out = []
    copies = sorted(set(int(m) - 0x20 for m in S.find_max_copies()))
    for b in copies:
        try:
            buf, bad = rd.read_block(b, 0x200)
            if bad:
                continue
            ok = all(struct.unpack_from("<I", buf, o)[0] == w for o, w in LOOSE.items())
            if not ok:
                continue
            mx = struct.unpack_from("<i", buf, 0x20)[0]
            if mx != H.HP_FULL:
                continue
            out.append(b)
        except Exception:
            continue
    return out


def cur(rd, b):
    return struct.unpack_from("<i", rd.read_block(b, 0x40)[0], 0x18)[0]


def main():
    rd = S.reader()
    pid = H._pid()
    cands = candidates(rd)
    print("[cand] pid=%d  两槽判据命中 %d 张" % (pid, len(cands)))
    for b in cands:
        print("   0x%x cur=%d" % (b, cur(rd, b)))
    if len(cands) < 2:
        raise SystemExit("候选不足 2 张，先复位/召唤再跑")

    before = {b: cur(rd, b) for b in cands}
    try:
        import panel as P
        P.summon_enemy()
        print("[probe] 已召唤敌人贴身")
    except Exception as e:
        print("[probe] 召唤失败（继续盲打）: %r" % (e,))
    time.sleep(1.0)

    from nrtnet import ActClient
    act = ActClient()
    act.send("act1 10")          # 一技能
    time.sleep(1.3)
    after = {b: cur(rd, b) for b in cands}
    for b in cands:
        print("   0x%x  %d -> %d" % (b, before[b], after[b]))

    dropped = [b for b in cands if after[b] < before[b] - 1]
    if len(dropped) == 1:
        opp = dropped[0]
        self_b = [b for b in cands if b != opp][0]
        how = "技能探针(单张掉血)"
    else:
        raise SystemExit("探针未分出（掉血的表 %d 张），请手动 --set" % len(dropped))

    import json
    data = {"pid": pid, "self": self_b, "opp": opp, "how": how, "t": time.time()}
    json.dump(data, open(H.SIDE, "w", encoding="utf-8"), ensure_ascii=False)
    print("[table] 已保存 → %s" % H.SIDE)
    print("   self=0x%x  opp=0x%x  (%s)" % (self_b, opp, how))


if __name__ == "__main__":
    main()
