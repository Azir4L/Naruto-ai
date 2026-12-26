# -*- coding: utf-8 -*-
"""2026-12-24：采集器待机期 nrtread 自愈（heal_daemons/check_daemons）单测，不碰真实设备。"""
import os, sys, types
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "runtime"))
import live_collect as LC


def _col():
    c = LC.Collector.__new__(LC.Collector)
    c.pid = 1732
    c._daemon_chk = 0.0
    c._heal_cool = 0.0
    c._heal_fail = 0
    return c


def test_check_throttle_and_success():
    c = _col()
    calls = []
    orig = LC.Collector.heal_daemons
    LC.Collector.heal_daemons = lambda self: (calls.append(1) or True)
    old_ttl = LC.HEAL_CHECK_TTL
    try:
        LC.HEAL_CHECK_TTL = 1000.0
        assert c.check_daemons() is True
        assert c.check_daemons() is True
        assert len(calls) == 1, len(calls)
    finally:
        LC.HEAL_CHECK_TTL = old_ttl
        LC.Collector.heal_daemons = orig


def test_check_backoff_on_failure():
    c = _col()
    calls = []
    orig = LC.Collector.heal_daemons
    LC.Collector.heal_daemons = lambda self: (calls.append(1) or False)
    old_ttl = LC.HEAL_CHECK_TTL
    try:
        LC.HEAL_CHECK_TTL = 10.0
        assert c.check_daemons() is False
        assert c._heal_fail == 1
        assert c._heal_cool > 0
        # 冷却期内（即使把周期节流清掉）不再调用 heal_daemons
        c._daemon_chk = 0.0
        assert c.check_daemons() is False
        assert len(calls) == 1, len(calls)
    finally:
        LC.HEAL_CHECK_TTL = old_ttl
        LC.Collector.heal_daemons = orig


class _R(object):
    def __init__(self, out):
        self.stdout = out; self.stderr = ""


def test_heal_healthy_does_not_restart():
    seen = []
    def fake_run(argv, **kw):
        seen.append(argv)
        cmd = argv[-1]
        if cmd == "pidof nrtread":
            return _R("9170\n")
        if "read.log" in cmd:
            return _R("[nrtread] pid=1732 listening on tcp 9703\n")
        raise AssertionError("unexpected: %r" % (argv,))
    orig = LC.subprocess.run
    LC.subprocess.run = fake_run
    try:
        c = _col()
        assert c.heal_daemons() is True
        assert len(seen) == 2, len(seen)
    finally:
        LC.subprocess.run = orig


def test_heal_dead_restarts_and_forwards():
    state = {"started": False}
    seen = []
    def fake_run(argv, **kw):
        seen.append(list(argv))
        cmd = argv[-1] if argv else ""
        if cmd == "pidof nrtread":
            return _R("" if not state["started"] else "4242\n")
        if "su -c" in cmd and "nrtread --tcp 9703 --pid 1732" in cmd:
            state["started"] = True
            return _R("")
        if "read.log" in cmd:
            return _R("[nrtread] pid=1732 listening on tcp 9703\n" if state["started"] else "")
        if argv[-3:] == ["forward", "tcp:9703", "tcp:9703"]:
            return _R("9703\n")
        raise AssertionError("unexpected: %r" % (argv,))
    orig = LC.subprocess.run
    LC.subprocess.run = fake_run
    try:
        c = _col()
        assert c.heal_daemons() is True
        assert any("forward" in " ".join(a) for a in seen), seen
        assert any("nrtread --tcp 9703 --pid 1732" in " ".join(a) for a in seen), seen
    finally:
        LC.subprocess.run = orig


if __name__ == "__main__":
    test_check_throttle_and_success()
    test_check_backoff_on_failure()
    test_heal_healthy_does_not_restart()
    test_heal_dead_restarts_and_forwards()
    print("test_collect_heal_daemon: PASS")