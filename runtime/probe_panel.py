"""面板按钮差分探针 —— 用无歧义的面板按钮（直接释放技能），找查克拉/奥义点/替身次数

面板真实坐标（2560x1440，2026-11-02 逐像素核对）：
  第一行 y=294: 伤害统计(234) 敌人攻击(444) 无尽火力(656) 关闭暴击(882) 禁止回复(1114)
  第二行 y=395: 普攻(234) 技能一(444) 技能二(656) 奥义(882)
  第三行 y=496: 通灵(234) 秘卷(444) 替身(656) 改变敌人位置(1096)

用法：
    py probe_panel.py 奥义
    py probe_panel.py 技能一
    py probe_panel.py 替身
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrt_state as S
import relaunch as R

PANEL_OPEN = (72, 504)
PANEL_CLOSE = (1344, 392)
BUTTONS = {
    "普攻": (234, 395), "技能一": (444, 395), "技能二": (656, 395), "奥义": (882, 395),
    "通灵": (234, 496), "秘卷": (444, 496), "替身": (656, 496), "召唤": (1096, 496),
}
RANGE = 0x600


def f32(x):
    return struct.unpack("<f", struct.pack("<I", x & 0xFFFFFFFF))[0]


def i32(x):
    return x - (1 << 32) if x > (1 << 31) else x


def snap(base):
    n = RANGE // 4
    v = S.read_words([base + i * 4 for i in range(n)])
    v += [0] * (n - len(v))
    return v


def cast(name):
    """开面板 → 点按钮 → 关面板"""
    R.tap(*PANEL_OPEN)
    time.sleep(0.85)
    R.tap(*BUTTONS[name])
    time.sleep(0.55)
    R.tap(*PANEL_CLOSE)
    time.sleep(0.5)


def diff(a, b, label):
    out = []
    for i in range(min(len(a), len(b))):
        if a[i] != b[i]:
            out.append((i * 4, a[i], b[i]))
    if not out:
        print("  %s: 无变化" % label)
        return out
    print("  %s: %d 处" % (label, len(out)))
    for off, x, y in out:
        print("    +0x%03X  i32 %12d -> %12d (Δ%+d)   f32 %g -> %g"
              % (off, i32(x), i32(y), i32(y) - i32(x), f32(x), f32(y)))
    return out


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "奥义"
    rec = S.load()
    if not rec:
        rec = S.locate()
    sb = rec["self_cur"] - 0x18
    ob = rec["opp_cur"] - 0x18
    print("self 0x%x  opp 0x%x  按钮=%s" % (sb, ob, name))

    for attempt in range(3):
        a_s, a_o = snap(sb), snap(ob)
        time.sleep(1.5)
        b_s, b_o = snap(sb), snap(ob)
        print("\n[第 %d 轮 静置对照 1.5s]" % (attempt + 1))
        st = {o for o, _, _ in diff(a_s, b_s, "SELF")}

        cast(name)
        c_s, c_o = snap(sb), snap(ob)
        print("\n[第 %d 轮 面板 %s]" % (attempt + 1, name))
        ds = diff(b_s, c_s, "SELF")
        print("   —— 其中非「时间戳/单调量」的新增变化：")
        for off, x, y in ds:
            if off in st:
                continue
            print("     SELF +0x%03X  %d -> %d  (Δ%+d)  f32 %g -> %g"
                  % (off, i32(x), i32(y), i32(y) - i32(x), f32(x), f32(y)))
        do = diff(b_o, c_o, "OPP")
        bars = S._bars()
        print("   血条 self=%.4f opp=%.4f" % (bars["self"], bars["opp"]))
        time.sleep(0.4)


if __name__ == "__main__":
    main()
