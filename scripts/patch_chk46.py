# -*- coding: utf-8 -*-
"""patch_chk46.py — 给 _chk_pack.py 补第四十六章断言组 + pack 白名单补脚本。"""
import ast
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CHK = os.path.join(HERE, "_chk_pack.py")
PACK = os.path.join(HERE, "pack_deliver.py")

TMP_NAMES = [
    "h45_build_eval.py", "h45_why_nosub.py", "h45_audit_probe.py",
    "h45_patch_closeswing.py", "h45_patch_combostill.py",
    "h46_ab.py",
]

CHK_ANCHOR = '    ("naruto-ai/runtime/_ch45.md", [\n        "45.1", "45.10", "S1", "E1", "O1", "0.1045"]),\n'
CHK_BLOCK = '''    ("naruto-ai/runtime/_ch46.md", [
        "46.1", "46.5", "46.6", "46.8", "H32-2", "0.3353",
        "第 14 个静默失效", "第 15 个静默失效"]),
    ("naruto-ai/runtime/_ch46b.md", [
        "46.9", "46.10", "0.1042", "0.0138", "分布外坍缩"]),
    ("naruto-ai/runtime/_doc_ch46.py", [
        "ANCHOR", "cut = doc[:pos + 1] if nxt < 0", "MUST"]),
    ("naruto-ai/runtime/_doc_ch46b.py", [
        "ANCHOR", "cut = doc[:pos + 1] if nxt < 0", "插入 46.9/46.10"]),
    ("naruto-ai/.tmp/h45_patch_closeswing.py", [
        "BAND_ATK_TOL", "SKILL_GATE", "_NEAR_EXIT"]),
    ("naruto-ai/.tmp/h45_patch_combostill.py", [
        "combo_cast", "SKILL_GATE", "pick_skill"]),
    ("naruto-ai/.tmp/h45_audit_probe.py", [
        "replay", "real_avail", "now恒0"]),
    ("naruto-ai/.tmp/h46_ab.py", [
        "paired", "per_hit", "bc_arm"]),
    ("naruto-ai/.tmp/h45_build_eval.py", [
        "pooled", "arm_incr", "<CLOUD_WORKSPACE>"]),
'''

PACK_ANCHOR = '                # 第四十四/四十五章：走位通道破案 + 技能闸门（见 docs \u00a744 \u00a745）'


def main():
    s = io.open(CHK, encoding="utf-8").read()
    if '"## 四十六、"' in s or '"_ch46.md"' in s or '"naruto-ai/runtime/_ch46.md"' in s:
        print("[chk46] 已存在，跳过断言组")
    else:
        assert s.count(CHK_ANCHOR) == 1, ("anchor", s.count(CHK_ANCHOR))
        s2 = s.replace(CHK_ANCHOR, CHK_ANCHOR + CHK_BLOCK)
        ast.parse(s2)
        io.open(CHK, "w", encoding="utf-8", newline="\n").write(s2)
        print("[chk46] _chk_pack.py %d -> %d" % (len(s), len(s2)))

    p = io.open(PACK, encoding="utf-8").read()
    todo = [n for n in TMP_NAMES if '"%s"' % n not in p]
    if not todo:
        print("[chk46] pack_deliver 已全在册")
        return
    assert p.count(PACK_ANCHOR) == 1, ("pack anchor", p.count(PACK_ANCHOR))
    block = '                # 第四十六章：闸门数据三把尺子 + 近身空转（见 docs \u00a746）\n'
    for n in todo:
        block += '                "%s",\n' % n
    block += "\n"
    p2 = p.replace(PACK_ANCHOR, block + PACK_ANCHOR)
    ast.parse(p2)
    io.open(PACK, "w", encoding="utf-8", newline="\n").write(p2)
    print("[chk46] pack_deliver %d -> %d（新增 %d 个）"
          % (len(p), len(p2), len(todo)))


if __name__ == "__main__":
    main()
