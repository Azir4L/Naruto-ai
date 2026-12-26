# -*- coding: utf-8 -*-
"""P0-4 续：输入侧车 1Hz 部分快照与 stop 最终落盘（不依赖真实窗口/模拟器）。"""
import os, sys, tempfile, threading
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "runtime"))
import live_input as LI


class _FakeKT(object):
    def __init__(self):
        self.events = [[100.0, "down", 65, "A"], [100.7, "up", 65, "A"]]
        self.current = set()
    def stop(self): pass
    def join(self, timeout=1.0): pass


class _FakeMT(object):
    def __init__(self):
        self.clicks = []
        self.moves = []
    def stop(self): pass
    def join(self, timeout=1.0): pass


def test_partial_then_final():
    d = tempfile.mkdtemp(prefix="li_")
    rec = LI.InputRecorder.__new__(LI.InputRecorder)
    rec.t0 = 100.0
    rec.out = os.path.join(d, "live-x.input.jsonl")
    rec.kt = _FakeKT()
    rec.mt = _FakeMT()
    rec.hwnd = 1
    rec.ksrc = "test"
    rec.keymap = {}
    rec.hz = 250
    rec.long_s = 0.5
    rec.enabled = True
    rec.reason = ""
    rec.started_at = 100.0
    rec._lock = threading.Lock()
    rec._wake = threading.Event()
    rec._writer = None
    rec._stopped = False
    rec._last_summary = None
    rec._last_write_error = None

    rec._write(False)
    meta, events = LI.load_input_file(rec.out)
    assert meta.get("partial") is True and "_end" not in meta
    keys = [e for e in events if e.get("k") == "key"]
    assert len(keys) == 2
    assert keys[1]["ev"] == "up" and keys[1]["long"] is True
    assert not os.path.exists(rec.out + ".tmp")

    s = rec.stop("unit-test")
    meta2, events2 = LI.load_input_file(rec.out)
    assert meta2.get("partial") is False and meta2.get("_end", {}).get("close_reason") == "unit-test"
    assert s.get("keys") == 2
    assert meta2.get("_end", {}).get("keys") == 2
    assert not os.path.exists(rec.out + ".tmp")


if __name__ == "__main__":
    test_partial_then_final()
    print("OK test_live_input_stream")
