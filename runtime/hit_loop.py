"""闭环命中：定位 → 走到贴身 → 放技能 → 用血条验证。

为什么之前一直打不中：
  * 用 `input tap` 点固定坐标，角色朝向/距离都不对，打出去是空挥
  * 普攻 (2224,1168) 实测 0 伤害（伤害太小 + 距离不够）
  * 对手常常在视野左侧，我方在右侧，中间隔着 0.3 以上的距离

现在三件事都已验证可用：
  * `nrt_ring.locate()` 稳定输出 self_px / opp_px / dist（实测 dist 0.308）
  * `nrt_ring.aim_dir()` 给出 8 向索引，`nrtctl move N` 让角色真的走
  * skill1 (2064,1264) / skill2 (2024,992) / skill3 (2288,904) 实测都能掉血

所以这里做的是：朝对手走 → dist < CLOSE 就放技能 → 血条掉了才算命中。
"""
import time, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hp_bar, nrt_ring, relaunch as R

SKILL1 = (2064, 1264)
SKILL2 = (2024, 992)
SKILL3 = (2288, 904)
RESET = (1024, 88)

CLOSE = 0.20      # 实测 dist<0.3 才稳定命中，0.20 留余量
WALK = 0.45       # 单次摇杆持续时间


def ctl(cmd):
    R.su('/data/local/tmp/nrtctl "%s"' % cmd)


def opp():
    return hp_bar.red_ratio(R.grab(), *hp_bar.OPP_X)


def step_toward(loc, dur=WALK, jitter=0):
    """朝对手走一小步。jitter 用来在被挡住时绕开。"""
    d = nrt_ring.aim_dir(loc)
    if d is None:
        d = 2
    if jitter:
        d = (d + jitter) % 8
    ctl("move %d" % d)
    time.sleep(dur)
    ctl("release")
    time.sleep(0.12)
    return d


def approach(target=CLOSE, tries=10):
    """走到贴身为目。返回最后一帧的 locate 结果。"""
    loc = None
    for i in range(tries):
        loc = nrt_ring.locate(R.grab())
        d = loc.get("dist")
        if d is not None and d <= target:
            print("   贴身 dist=%.3f（%d 步）" % (d, i), flush=True)
            return loc
        # 定位丢了就按扫描式搜一圈
        jitter = 0 if d is not None else (i % 4)
        step_toward(loc, jitter=jitter)
    loc = nrt_ring.locate(R.grab())
    print("   收尾 dist=%s" % (round(loc["dist"], 3) if loc.get("dist") else None), flush=True)
    return loc


def strike(pair=True):
    """放一套技能。skill1 CD 短，skill3 伤害最高。"""
    R.tap(*SKILL3, wait=0.0)
    time.sleep(0.55)
    R.tap(*SKILL1, wait=0.0)
    time.sleep(0.65)
    if pair:
        R.tap(*SKILL2, wait=0.0)
        time.sleep(0.55)
        R.tap(*SKILL1, wait=0.0)
        time.sleep(0.6)


def main(rounds=6):
    b = opp()
    print("起始 opp=%.4f" % b, flush=True)
    total = 0.0
    for r in range(rounds):
        approach()
        before = opp()
        strike()
        after = opp()
        dmg = before - after
        total += max(0.0, dmg)
        print("round %d  %.4f -> %.4f  dmg=%+.4f  累计 %.4f"
              % (r, before, after, dmg, total), flush=True)
        if after < 0.15:
            R.tap(*RESET, wait=1.0)
            print("   已重置", flush=True)
    print("总伤害 %.4f" % total)
    return total


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 6)
