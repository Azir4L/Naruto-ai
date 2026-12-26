# -*- coding: utf-8 -*-
"""用 nrtact 走位：py -u act_go.py <dir> [秒]"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import nrtnet  # noqa: E402


def main():
    d = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    sec = float(sys.argv[2]) if len(sys.argv) > 2 else 2.5
    a = nrtnet.ActClient()
    a.send("reset")
    time.sleep(0.3)
    a.send("move %d" % d)
    time.sleep(sec)
    a.send("move 8")
    time.sleep(0.4)
    a.send("reset")
    a.close()
    print("[ok] move %d for %.1fs" % (d, sec))


if __name__ == "__main__":
    main()
