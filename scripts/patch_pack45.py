# -*- coding: utf-8 -*-
"""patch_pack45.py — 把第四十四/四十五章的复现脚本加进 pack_deliver 的 keep_tmp。"""
import ast
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(HERE, "pack_deliver.py")

NAMES = [
    "h32_patch_skillgate.py", "h32_wire_skillgate.py",
    "h32_patch_gateband.py", "h32_patch_ultfix.py",
    "h32_patch_atkprimary2.py", "h32_patch_combocast.py",
    "h32_patch_combowalk.py", "h32_patch_gatebands2.py",
    "probe_atkavail.py", "probe_cross.py", "probe_picknone.py",
    "probe_lockmove.py", "probe_cdtrace.py", "probe_ult3.py",
    "probe_clock.py", "audit_adb2.py",
    "h32_unified.py", "h32_e2e.py", "h32_owner2.py",
]

HEAD = ("                # 第四十四/四十五章：走位通道破案 + 技能闸门"
        "（见 docs \u00a744 \u00a745）\n")
ANCHOR = "                # 第三十七章：受击场"


def main():
    s = io.open(P, encoding="utf-8").read()
    todo = [n for n in NAMES if '"%s"' % n not in s]
    if not todo:
        print("[pack45] 已全部在册，无需改动")
        return
    assert s.count(ANCHOR) == 1, ("anchor", s.count(ANCHOR))
    block = HEAD
    for n in todo:
        block += '                "%s",\n' % n
    block += "\n"
    out = s.replace(ANCHOR, block + ANCHOR)
    ast.parse(out)
    io.open(P, "w", encoding="utf-8", newline="\n").write(out)
    print("[pack45] 新增 %d 个  %d -> %d 字符" % (len(todo), len(s), len(out)))


if __name__ == "__main__":
    main()
