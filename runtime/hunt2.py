"""纯掉血反馈的猎人：完全不依赖视觉定位（对手常常不在画面内）。

为什么不用 locate：
- 实测截图里对手佩恩·六道根本不在视野，`nrt_ring.locate()` 只能给我方，
  `dist` 恒 None，任何基于 dist 的「贴近再打」都会退化成乱走。
- 但对照实验证明：站在合适的距离按普攻，hp_opp 会稳定掉 0.04~0.14。
  也就是说命中判定在游戏侧自动完成（锁定最近目标），我们只需要
  「换个方向走一点再打」来撞进攻击范围。

算法：
  1. 朝方向 d 走 step_secs，松开停稳。
  2. 连点普攻 swings 次，间隔 0.13s（普攻无 CD，能连段）。
  3. 连拍 hp_opp 取最小，算出这一轮的 dmg。
  4. dmg > eps → 说明撞上了，打一套 burst 并重置方向计数。
  5. dmg ≈ 0 → d = (d+1) % 8，下一轮。
"""
import subprocess, time, sys, os
import numpy as np
from PIL import Image

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar

_TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap", "_hunt.png")

ATTACK = (2340, 1200)
SKILL1 = (2115, 1285)
SKILL2 = (2013, 1070)
SKILL3 = (2285, 900)


def grab(tries=4):
    last = None
    for _ in range(tries):
        try:
            with open(_TMP, "wb") as f:
                subprocess.run([ADB, "-s", S, "exec-out", "screencap", "-p"],
                               stdout=f, stderr=subprocess.DEVNULL, timeout=20)
            im = Image.open(_TMP)
            im.load()
            return np.asarray(im.convert("RGB"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.1)
    raise RuntimeError(f"screencap failed: {last}")


def itap(pt, ms=40):
    subprocess.run([ADB, "-s", S, "shell", f"input tap {pt[0]} {pt[1]}"],
                   capture_output=True, timeout=15)


def ctl(c, timeout=15):
    subprocess.run([ADB, "-s", S, "shell", f"su -c '/data/local/tmp/nrtctl {c}'"],
                   capture_output=True, timeout=timeout)


def hp():
    return hp_bar.red_ratio(grab(), *hp_bar.OPP_X)


def walk(d, secs):
    ctl(f"move {d}")
    time.sleep(secs)
    ctl("release")
    time.sleep(0.12)


def swings(n=4, gap=0.13):
    for _ in range(n):
        itap(ATTACK)
        time.sleep(gap)


def burst():
    """撞上之后打一套：普攻×3 → 一技能 → 一技能划普攻 → 二技能 → 普攻×2"""
    swings(3)
    itap(SKILL1); time.sleep(0.16)
    itap(ATTACK); time.sleep(0.35)
    swings(2)
    itap(SKILL2); time.sleep(0.2)
    itap(SKILL3); time.sleep(0.25)
    swings(2)


def main(seconds=120):
    eps = 0.02
    d = 2                       # 从 E 开始
    t0 = time.time()
    hits = 0
    total = 0.0
    h_prev = hp()
    print(f"start hp_opp={h_prev:.4f}", flush=True)
    while time.time() - t0 < seconds:
        walk(d, 0.42)
        h0 = hp()
        swings(4)
        low = h0
        for _ in range(4):
            low = min(low, hp())
        dmg = h0 - low
        total += max(0.0, dmg)
        if dmg > eps:
            hits += 1
            print(f"  [{time.time()-t0:5.1f}s] dir={d} 命中 dmg={dmg:+.4f} -> burst",
                  flush=True)
            burst()
            # 命中后保持方向，继续压
        else:
            d = (d + 1) % 8
            print(f"  [{time.time()-t0:5.1f}s] dir={d} 打空 换向", flush=True)
    print(f"\n共命中 {hits} 次，累计掉血 {total:.4f}", flush=True)


if __name__ == "__main__":
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    main(secs)
