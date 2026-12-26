# -*- coding: utf-8 -*-
"""patch_chk45.py — 给 scripts/_chk_pack.py 补第四十四/四十五章的断言组。

断言只能引用**源码里真实存在的字面量**（第 4 次踩「断言引用运行输出」的坑）。
"""
import ast
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(HERE, "_chk_pack.py")

ANCHOR = '    ("naruto-ai/README_DELIVER_LOCAL.md", ["第四十三条", "0.106412", "27.872", "hp_sanity.py"]),\n'

BLOCK = '''    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
        "## 四十四、", "44.1", "44.4", "44.5", "44.6", "44.7",
        "44.8", "44.9", "44.11", "44.12", "第 12 个静默失效",
        "0x7c596d11b6e0", "0x7c596409ab60", "RLock",
        "## 四十五、", "45.1", "45.4", "45.5", "45.7", "45.8",
        "45.9", "45.10", "第 13 个静默失效",
        "COOLDOWN_INF", "ULT_NAMES", "GATE_BANDS", "GATE_COMBO_N",
        "combo_cast", "combo_walk", "0.1045", "0.0572", "1.83",
        "每命中伤害"]),
    ("naruto-ai/runtime/touch_stick.py", [
        "470", "1300", "320", "DOWN_OVERRIDE", "_clamp", "1438",
        "motionevent", "DIFF_MOVED", "def push(", "def pull_away("]),
    ("naruto-ai/runtime/adb_act.py", [
        "class AdbActClient", "RLock", "BTN_POS", "TAP_MS",
        "def frame_diff_of(", "def _do_index(", "SERIAL"]),
    ("naruto-ai/runtime/nrtnet.py", [
        "LD_ACT", "AdbActClient", "adb 后端"]),
    ("naruto-ai/runtime/autoplay.py", [
        "SKILL_GATE", "GATE_WANT", "GATE_BANDS", "GATE_COMBO_N",
        "ULT_NAMES", "_skill_allowed", "SKILL_PULL",
        "combo_cast", "combo_walk", "--skill-gate", "--atk-cd"]),
    ("naruto-ai/runtime/_doc_ch45.py", [
        "ANCHOR", "cut = doc[:pos + 1] if nxt < 0", "MUST", "自检"]),
    ("naruto-ai/runtime/_ch45.md", [
        "45.1", "45.10", "S1", "E1", "O1", "0.1045"]),
    ("naruto-ai/.tmp/h32_patch_gatebands2.py", [
        "bands", "GATE_BANDS", "skill_gate"]),
    ("naruto-ai/.tmp/probe_lockmove.py", [
        "pick_skill", "combo_lock"]),
    ("naruto-ai/.tmp/probe_atkavail.py", [
        "attack", "last_atk"]),
    ("naruto-ai/.tmp/h32_unified.py", [
        "PASS", "backend"]),
'''


def main():
    s = io.open(P, encoding="utf-8").read()
    if '"## 四十五、"' in s:
        print("[chk45] 已存在，跳过")
        return
    assert s.count(ANCHOR) == 1, ("anchor", s.count(ANCHOR))
    out = s.replace(ANCHOR, ANCHOR + BLOCK)
    ast.parse(out)
    io.open(P, "w", encoding="utf-8", newline="\n").write(out)
    print("[chk45] %d -> %d 字符" % (len(s), len(out)))


if __name__ == "__main__":
    main()
