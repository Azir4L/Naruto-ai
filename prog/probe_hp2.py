# -*- coding: utf-8 -*-
"""probe_hp2.py — 用「adb tap 打招」探针判定两张 fighter table 谁是我方。

为什么不用 prog/probe_hp_loose.py：
  它下发的是 `ActClient().send("act1 10")`，而 2026-11-15 实测 nrtact 的
  uinput 注入在 1.80.80.8 上**整体失效**（move / act1 / rawdown 全部等于待机，
  `act1 9` diff 0.93 = 待机 0.95，见 .tmp/h32_act1.py），技能根本放不出来。
  走位与出招现在只能走 adb（`input motionevent` / `input tap`）。

候选判据沿用宽松两槽（新版本 `0x198`/`0x1B8` 读成 0，四槽全等判据会全踢掉）：
    LOOSE = {0x0F8: 124238, 0x100: 256} 且 max(0x20) == HP_FULL

探针：
    1. panel.summon_enemy() 把敌人拉到我方身上
    2. adb tap 一技能键（命中谁就掉谁的血）
    3. 掉血的表 = 对手；另一张 = 我方
"""
import json
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "runtime"))

import nrt_state as S      # noqa: E402
import htable as H         # noqa: E402

LOOSE = {0x0F8: 124238, 0x100: 256}

# HUD 技能键（2560x1440，runtime/panel.py:59-62 的权威值）
HUD_SKILL1 = (2064, 1264)


def candidates(rd):
    out = []
    copies = sorted(set(int(m) - 0x20 for m in S.find_max_copies()))
    for b in copies:
        try:
            buf, bad = rd.read_block(b, 0x200)
            if bad:
                continue
            ok = all(struct.unpack_from("<I", buf, o)[0] == w
                     for o, w in LOOSE.items())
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


def tap(x, y):
    import relaunch as R
    R.tap(x, y)


def main():
    rd = S.reader()
    pid = H._pid()
    cands = candidates(rd)
    print("[cand] pid=%d  两槽判据命中 %d 张" % (pid, len(cands)), flush=True)
    for b in cands:
        print("   0x%x cur=%d" % (b, cur(rd, b)), flush=True)
    if len(cands) < 2:
        raise SystemExit("候选不足 2 张，先复位/召唤再跑")

    before = {b: cur(rd, b) for b in cands}
    try:
        import panel as P
        P.summon_enemy()
        print("[probe] 已召唤敌人贴身", flush=True)
    except Exception as e:
        print("[probe] 召唤失败（继续盲打）: %r" % (e,), flush=True)
    time.sleep(1.2)

    print("[probe] adb tap 一技能键 %s" % (HUD_SKILL1,), flush=True)
    tap(*HUD_SKILL1)
    time.sleep(1.6)
    after = {b: cur(rd, b) for b in cands}
    for b in cands:
        print("   0x%x  %d -> %d  (Δ%+d)" % (b, before[b], after[b],
                                             after[b] - before[b]), flush=True)

    dropped = [b for b in cands if after[b] < before[b] - 1]
    if len(dropped) == 1:
        opp = dropped[0]
        self_b = [b for b in cands if b != opp][0]
        how = "adb tap 技能探针(单张掉血)"
    elif len(dropped) == 0:
        raise SystemExit("探针未掉血：技能没放出来（CD 未好 / 召唤未贴身 / 按钮坐标错）")
    else:
        raise SystemExit("探针分出 %d 张掉血，无法判定" % len(dropped))

    data = {"pid": pid, "self": self_b, "opp": opp, "how": how, "t": time.time()}
    with open(H.SIDE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print("[table] 已保存 → %s" % H.SIDE, flush=True)
    print("   self=0x%x  opp=0x%x  (%s)" % (self_b, opp, how), flush=True)


if __name__ == "__main__":
    main()
