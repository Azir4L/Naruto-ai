# -*- coding: utf-8 -*-
"""HUD 数据源：尾部读 .cap/live/ 里 mtime 最新的 live-*.jsonl。

采集器 runtime/live_collect.py:530-531 每写一行就 flush，所以尾部读
能拿到「刚刚那一拍」，延迟 = 采集周期（10 Hz 约 100 ms）。

不读内存、不重建链 —— HUD 只是采集器的旁路消费者，采集器停了 HUD 就
变灰，不会去抢 pid 或干扰对局。
"""
import glob
import json
import os
import time

OUTDIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    ".cap", "live")


class Tail(object):
    """增量读最新 jsonl 的最后一条「有效拍」。"""

    def __init__(self, outdir=None, pattern="live-*.jsonl"):
        self.dir = outdir or OUTDIR
        self.pat = pattern
        self.path = None
        self.off = 0
        self.last = None          # 最近一条有效拍（跨调用保留，避免闪烁）
        self.last_t = 0.0         # 读到 last 的本地时间
        self.sig = None           # 最近一次「有意义」状态签名（防冻结行装作新鲜）
        self.sig_t = time.time()

    # ------------------------------------------------------------------
    def _pick(self):
        try:
            fs = glob.glob(os.path.join(self.dir, self.pat))
        except OSError:
            return None
        if not fs:
            return None
        try:
            return max(fs, key=lambda p: os.path.getmtime(p))
        except OSError:
            return None

    def _parse(self, chunk):
        """从一段字节里取最后一个可用的拍。"""
        cut = chunk.rfind(b"\n")
        if cut < 0:
            return None, 0
        body = chunk[:cut + 1]
        got = None
        for line in reversed(body.splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line.decode("utf-8", "ignore"))
            except Exception:
                continue
            if isinstance(d, dict) and ("aid" in d) and ("pos" in d):
                got = d
                break
        return got, len(body)

    # ------------------------------------------------------------------
    def poll(self):
        """返回 (row, age)。row 可能是缓存的上一拍；None 表示从未读到。"""
        p = self._pick()
        if p is None:
            return self.last, 999.0
        if p != self.path:
            # 换文件（新一局）：从头读，一次读满
            self.path = p
            self.off = 0
            self.sig = None
            self.sig_t = time.time()
        try:
            sz = os.path.getsize(p)
            mt = os.path.getmtime(p)
        except OSError:
            return self.last, 999.0
        if sz < self.off:
            self.off = 0
        if sz > self.off:
            try:
                with open(p, "rb") as f:
                    f.seek(self.off)
                    chunk = f.read(sz - self.off)
            except OSError:
                return self.last, time.time() - mt
            row, used = self._parse(chunk)
            if used:
                self.off += used
            if row is not None:
                self.last = row
                self.last_t = time.time()
                _now = time.time()
                _sig = (row.get("frame"), row.get("rd"), row.get("aid"),
                        str(row.get("pos")), str(row.get("cdo")))
                if _sig != self.sig:
                    self.sig = _sig
                    self.sig_t = _now
        age = time.time() - mt
        if self.sig is not None:
            age = max(age, time.time() - self.sig_t)
        return self.last, age


# ---------------------------------------------------------------- helpers
FPS = 30.0

# 对手 HUD 要显示的槽，按「越常看越靠上」排序。
# 用户 2026-12-13 明确要：技能 / 秘卷 / 通灵 / 替身（含对手替身 CD）。
SLOTS = [
    ("sub", "替身"),
    ("skill1", "一技能"),
    ("skill2", "二技能"),
    ("skill3", "三技能"),
    ("ult", "奥义"),
    ("scroll", "秘卷"),
    ("summon", "通灵"),
    ("sub2", "替身2"),
]


def slot_of(cd_dict, name):
    """{slot: [left,total,ready]} → (left_sec, total_sec, ready) 或 None。"""
    if not isinstance(cd_dict, dict):
        return None
    v = cd_dict.get(name)
    if v is None:
        return None
    try:
        if isinstance(v, dict):
            left = float(v.get("left") or 0)
            total = float(v.get("total") or 0)
            ready = bool(v.get("ready"))
        else:
            left = float(v[0] or 0)
            total = float(v[1] or 0)
            ready = bool(v[2]) if len(v) > 2 else (left <= 0)
    except Exception:
        return None
    if total <= 0:
        # total==0 ⇒ 这个槽本角色没有/不可用（实测 attack 恒 0、skill3 常 0）
        return None
    # ★ left 的单位是「帧」，judge() 里就是 tot-(frame-last)，30 fps。
    return left / FPS, total / FPS, ready or (left <= 0)


def uv_of(p):
    """(x,y,z) → (x, z*√2)。越界/NaN 返 None。

    口径与 runtime/monitor.py:700-712 的 uv_of() 一致：模型 y = z + √2·h，
    直接用 y 会把跳跃画成纵深位移。
    """
    try:
        if not p or len(p) < 3:
            return None
        x, z = float(p[0]), float(p[2])
        if x != x or z != z:          # NaN
            return None
        if abs(x) > 1e9 or abs(z) > 1e9:
            return None
        if abs(x) > 30.0 or abs(z) > 30.0:
            return None
        return x, z * 1.4142135623730951
    except Exception:
        return None


def sides(row):
    """一拍 → (self_uv, opp_uv, dist, hp_s, hp_o, hmax, orb)。"""
    pos = row.get("pos") or []
    su = uv_of(pos[0]) if len(pos) > 0 else None
    ou = uv_of(pos[1]) if len(pos) > 1 else None
    hp = row.get("hp") or []
    hs = hp[0] if len(hp) > 0 else None
    ho = hp[1] if len(hp) > 1 else None
    return su, ou, row.get("dist"), hs, ho, row.get("hmax"), row.get("orb")
