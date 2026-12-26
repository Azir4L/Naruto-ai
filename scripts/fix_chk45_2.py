# -*- coding: utf-8 -*-
"""fix_chk45_2.py — 把不存在于 probe_lockmove.py 的 `_cb5.py` 换成真实字面量。"""
import ast
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(HERE, "_chk_pack.py")

OLD = '"combo_lock", "_cb4.py", "_cb5.py"'
NEW = '"combo_lock", "_cb4.py", "GATE_COMBO_N"'


def main():
    s = io.open(P, encoding="utf-8").read()
    if NEW in s:
        print("[fix45b] 已修，跳过")
        return
    assert s.count(OLD) == 1, ("old", s.count(OLD))
    out = s.replace(OLD, NEW)
    ast.parse(out)
    io.open(P, "w", encoding="utf-8", newline="\n").write(out)
    print("[fix45b] %d -> %d" % (len(s), len(out)))


if __name__ == "__main__":
    main()
