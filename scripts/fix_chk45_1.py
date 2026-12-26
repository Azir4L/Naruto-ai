# -*- coding: utf-8 -*-
"""fix_chk45_1.py — 断言串必须来自源码真实字面量。

`probe_lockmove.py` 里没有 `pick_skill`（它只做现场位移测试），
真正的可断言字面量是 `combo_lock` / `_cb4.py` / `_cb5.py`。
"""
import ast
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(HERE, "_chk_pack.py")

OLD = '''    ("naruto-ai/.tmp/probe_lockmove.py", [
        "pick_skill", "combo_lock"]),'''
NEW = '''    ("naruto-ai/.tmp/probe_lockmove.py", [
        "combo_lock", "_cb4.py", "_cb5.py"]),'''


def main():
    s = io.open(P, encoding="utf-8").read()
    if NEW in s:
        print("[fix45] 已修，跳过")
        return
    assert s.count(OLD) == 1, ("old", s.count(OLD))
    out = s.replace(OLD, NEW)
    ast.parse(out)
    io.open(P, "w", encoding="utf-8", newline="\n").write(out)
    print("[fix45] %d -> %d" % (len(s), len(out)))


if __name__ == "__main__":
    main()
