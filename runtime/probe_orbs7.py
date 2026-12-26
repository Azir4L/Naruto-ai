"""多轮收敛找奥义点字段（带 HUD 校验，避免误筛）

两个确定性事件反复震荡同一字段：
  复位      → 敌人奥义点 = 4
  面板奥义  → 敌人奥义点 = 0（我方不受影响）

**关键：每次 refine 前必须用 HUD 确认状态真的变了**，否则会把字段误筛掉。

    py probe_orbs7.py           默认 4 轮
"""
import os
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import orbs_hud as O
import panel as P
import relaunch as R

BIN = "/data/local/tmp/orb7.bin"
LOCAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap", "orb7.bin")
SNAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap", "orb7_list.txt")


def run(args, timeout=240, quiet=False):
    out = S.sh("%s --pid %s %s" % (S.HUNT, S.pid(), args), timeout=timeout)
    for ln in out.splitlines():
        ln = ln.strip()
        if ln.startswith("[") and not quiet:
            print("    " + ln)
    return out


def opp_orbs():
    return O.read(O.grab(), "opp")[0]


def ensure_reset(want=4, tries=3):
    for i in range(tries):
        R.tap(*P.HUD_RESET)
        time.sleep(1.4)
        n = opp_orbs()
        print("    复位后 HUD opp %d/4" % n)
        if n >= want:
            return True
    return False


def ensure_ult(tries=4):
    for i in range(tries):
        P.cast("奥义", wait_after=2.4)
        time.sleep(0.8)
        n = opp_orbs()
        print("    奥义后 HUD opp %d/4" % n)
        if n == 0:
            return True
        # 有时候面板没打开，重试
        time.sleep(0.5)
    return False


def pull():
    subprocess.run([S.ADB, "-s", S.SERIAL, "pull", BIN, LOCAL], capture_output=True)
    try:
        d = open(LOCAL, "rb").read()
    except OSError:
        return 0, []
    m, cnt, r, h = struct.unpack("<IIII", d[:16])
    if cnt == 0:
        return 0, []
    return cnt, list(struct.unpack("<%dQ" % cnt, d[16:16 + 8 * cnt]))


def save(addrs, tag):
    with open(SNAP, "a") as f:
        f.write("# %s %d\n" % (tag, len(addrs)))
        for a in addrs:
            f.write("0x%x\n" % a)


def main():
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    open(SNAP, "w").close()
    P.set_switch(P.SW_INF_FIRE, False, verbose=False)
    P.set_switch(P.SW_ENEMY_ATK, False, verbose=False)
    P.set_switch(P.SW_NO_REGEN, True, verbose=False)

    if not ensure_reset(4):
        print("复位没能让敌人奥义点满，退出")
        return

    print("[采样] 全内存 int32 ∈ [3,4]")
    run("--i32 --sample 1.5 --hz 2 --range 3,4 --out %s" % BIN)
    cnt, addrs = pull()
    print("  候选 %d" % cnt)
    save(addrs, "init")

    for k in range(rounds):
        print("\n--- 第 %d 轮 ---" % (k + 1))
        if not ensure_ult():
            print("  奥义没生效，跳过本轮")
            continue
        run("--refine %s --lo 0 --hi 0 --out %s" % (BIN, BIN))
        cnt, addrs = pull()
        print("  → %d 个" % cnt)
        save(addrs, "ult%d" % (k + 1))
        if cnt == 0:
            print("  全灭")
            break
        if cnt <= 3:
            break

        if not ensure_reset(4):
            print("  复位没生效，跳过本轮")
            continue
        run("--refine %s --lo 3 --hi 4 --out %s" % (BIN, BIN))
        cnt, addrs = pull()
        print("  → %d 个" % cnt)
        save(addrs, "reset%d" % (k + 1))
        if cnt == 0:
            print("  全灭")
            break
        if cnt <= 3:
            break

    print("\n=== 最终候选 ===")
    cnt, addrs = pull()
    print("共 %d 个" % cnt)
    rec = S.load()
    sb = rec["self_cur"] - 0x18 if rec else 0
    ob = rec["opp_cur"] - 0x18 if rec else 0
    for a in addrs:
        where = ""
        if ob and ob <= a < ob + 0x20000:
            where = "（OPP 表 +0x%X）" % (a - ob)
        elif sb and sb <= a < sb + 0x20000:
            where = "（SELF 表 +0x%X）" % (a - sb)
        print("  0x%x %s" % (a, where))


if __name__ == "__main__":
    main()
