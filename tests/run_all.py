# -*- coding: utf-8 -*-
"""最小回归套件入口：发现 tests/test_*.py，逐个子进程运行并汇总。"""
import glob, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
tests = sorted(glob.glob(os.path.join(ROOT, "tests", "test_*.py")))
failed = []
for p in tests:
    name = os.path.basename(p)
    r = subprocess.run([sys.executable, p], cwd=ROOT)
    print("[%s] %s" % ("PASS" if r.returncode == 0 else "FAIL", name))
    if r.returncode != 0:
        failed.append(name)
print("tests=%d passed=%d failed=%d" % (len(tests), len(tests) - len(failed), len(failed)))
if failed:
    print("FAILED: " + ", ".join(failed))
    sys.exit(1)
