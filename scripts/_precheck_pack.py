# -*- coding: utf-8 -*-
"""打包前先在本机文件上验一遍 `_chk_pack.py` 的断言。

为什么要这个：`_chk_pack.py` 检查的是 zip 里的内容，而打 zip 要几十秒。
如果断言写错（比如文档里的负号是 U+2212 而断言写成 ASCII `-`，或者标题里的
反引号没算上），打完才发现要改断言再打一次。这个脚本在打包之前就报错。

用法：py -u scripts/_precheck_pack.py
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                 # naruto-ai/
UP = os.path.dirname(ROOT)                   # <CLOUD_WORKSPACE>/

sys.path.insert(0, HERE)
from _chk_pack import CHECKS  # noqa: E402


def resolve(rel):
    """`naruto-ai/xxx` -> 本机真实路径。"""
    assert rel.startswith("naruto-ai/"), rel
    return os.path.join(ROOT, rel[len("naruto-ai/"):].replace("/", os.sep))


bad = 0
nmiss = 0
for path, pats in CHECKS:
    full = resolve(path)
    if not os.path.exists(full):
        print("MISS %s" % path)
        nmiss += 1
        bad += 1
        continue
    try:
        text = io.open(full, encoding="utf-8", errors="replace").read()
    except Exception as e:
        print("ERR  %s  %s" % (path, e))
        bad += 1
        continue
    miss = [p for p in pats if p not in text]
    if miss:
        print("FAIL %s -> %s" % (path, miss))
        bad += 1
    else:
        print("OK   %s -> %d 项" % (path, len(pats)))

print("\n[precheck] 断言组 %d  MISS %d  bad=%d" % (len(CHECKS), nmiss, bad))
sys.exit(1 if bad else 0)
