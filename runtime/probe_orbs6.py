"""多轮收敛找奥义点字段

利用两个确定性事件反复震荡同一个字段：
  复位      → 敌人奥义点 = 4
  面板奥义  → 敌人奥义点 = 0（我方不受影响）

流程：
  复位 → 采样 int32 ∈ [3,4] → 面板奥义 → refine [0,0] → 复位 → refine [3,4] → 再打一轮 …
每轮候选都大幅减少，最后剩 1~3 个。

    py probe_orbs6.py           默认 3 轮
    py probe_orbs6.py 4
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import orbs_hud as O
import panel as P
import relaunch as R

BIN = "/data/local/tmp/orb6.bin"
LOCAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap", "orb6.bin")


def run(args, timeout=240):
    out = S.sh("%s --pid %s %s" % (S.HUNT, S.pid(), args), timeout=timeout)
    for ln in out.splitlines():
        ln = ln.strip()
        if ln.startswith("[") or ln.startswith("{"):
            print("    " + ln)
    return out


def count_of(bin_path):
    subprocess = __import__("subprocess")
    subprocess.run([S.ADB, "-s", S.SERIAL, "pull", bin_path, LOCAL], capture_output=True)
    try:
        d = open(LOCAL, "rb").read()
    except OSError:
        return None, []
    m, cnt, r, h = struct.unpack("<IIII", d[:16])
    if cnt == 0:
        return 0, []
    addrs = struct.unpack("<%dQ" % cnt, d[16:16 + 8 * cnt])
    return cnt, list(addrs)


def main():
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    P.set_switch(P.SW_INF_FIRE, False, verbose=False)
    P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
    P.set_switch(P.SW_NO_REGEN, True, verbose=False)

    print("[1] 复位，敌人奥义点应满 4")
    R.tap(*P.HUD_RESET)
    time.sleep(1.4)
    im = O.grab()
    print("    HUD opp %d/4" % O.read(im, "opp")[0])

    print("[2] 全内存采样 int32 ∈ [3,4]")
    run("--i32 --sample 2.0 --hz 2 --range 3,4 --out %s" % BIN)
    cnt, _ = count_of(BIN)
    print("    候选 %s" % cnt)

    for k in range(rounds):
        print("\n--- 第 %d 轮 ---" % (k + 1))
        print("  面板奥义（敌人 4 → 0）")
        P.cast("奥义", wait_after=2.2)
        time.sleep(1.0)
        im = O.grab()
        print("  HUD opp %d/4" % O.read(im, "opp")[0])
        run("--refine %s --lo 0 --hi 0 --out %s" % (BIN, BIN))
        cnt, _ = count_of(BIN)
        print("  → %s 个" % cnt)
        if cnt == 0:
            print("  全灭，结束")
            return
        if cnt <= 4:
            break

        print("  复位（敌人 0 → 4）")
        R.tap(*P.HUD_RESET)
        time.sleep(1.4)
        im = O.grab()
        print("  HUD opp %d/4" % O.read(im, "opp")[0])
        run("--refine %s --lo 3 --hi 4 --out %s" % (BIN, BIN))
        cnt, _ = count_of(BIN)
        print("  → %s 个" % cnt)
        if cnt == 0:
            print("  全灭，结束")
            return

    print("\n=== 最终候选 ===")
    cnt, addrs = count_of(BIN)
    print("共 %d 个" % cnt)
    if addrs:
        v = S.read_words(addrs)
        rec = S.load()
        sb = rec["self_cur"] - 0x18 if rec else 0
        ob = rec["opp_cur"] - 0x18 if rec else 0
        for a, x in zip(addrs, v):
            val = S.sgn(x)
            where = ""
            if ob and ob <= a < ob + 0x20000:
                where = "（OPP 表 +0x%X）" % (a - ob)
            elif sb and sb <= a < sb + 0x20000:
                where = "（SELF 表 +0x%X）" % (a - sb)
            print("  0x%x  = %d%s" % (a, val, where))


if __name__ == "__main__":
    main()
