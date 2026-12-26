# -*- coding: utf-8 -*-
"""move360.py —— 连续角度走位（motionevent 真摇杆注入）

为什么不再用八向
----------------
2026-12-12 实测（.tmp/_jg3.py / _jg4.py / _jg6.py）：
  * WASD 走模拟器 Disc 映射层，单轴很准但**对角会塌成轴向**（NE→纯 E、SW→纯 W，miss 45°），
    分级按下 / 交替按下都救不回来。
  * motionevent 直接拖 guest 摇杆，八向 max miss 23.5°、mean 11.4°，对角不塌。
  * 24 向肉眼校准（用户 m04667：「24向我肉眼看着挺标准的，就先这样吧」）—— 定稿。

几何（权威来源 = 雷电键位文件 .kmp 的 ClassKeyboardDisc）
---------------------------------------------------------
    origin{x:1709, y:7672} radius:772   在 10000 归一化画布上
    → 2560x1440 上：盘心 (437.5, 1104.8)，RX=197.6，RY=111.2
（旧 touch_stick.py 的 (470,1300,320) 是 1.80.80.8 时代的猜测值，已作废，见 docs/DEAD_ENDS.md。）

用法
----
    import move360
    move360.toward_opp()               # 朝对手精确方向走
    move360.move(37.5, ms=300)         # 任意角度（0=正东，逆时针为正，与游戏一致）
    move360.move_dir("NE")             # 八向兼容入口
    move360.hold(angle) / move360.stop()

注意
----
* 触点幅度 f 在 0.2~1.0 之间**速度恒定 5.54 单位/秒**（实测），f>1.0 反而掉速 ⇒ 默认 f=0.8。
* 每次 MOVE 之前必须先 DOWN 在盘心，否则游戏识别不到摇杆。
* 位移是**持续量**：move(angle, ms) 是指「按住这么久」，不是「走这么远」。
"""
from __future__ import annotations

import math
import time

import adb_shell

# ---- 摇杆几何（kmp 权威值，别再改） ----
CX, CY = 437.5, 1104.8
RX, RY = 197.6, 111.2

# ---- 实测校正表：请求角度 → 游戏实际角度（24 向，.tmp/_jg6.py，pid=3265） ----
# key = 期望角度（数学角，0=正东逆时针），value = 实测得到的角度。
# 用于 toward() 时反查「该请求多少度才能走到想要的方向」。None = 该向几乎不动（贴边界/量化死区）。
CAL = {
    15.0: 90.0,   30.0: 90.0,   45.0: 90.0,   60.0: 90.0,   75.0: 90.0,
    105.0: 180.0, 120.0: 180.0, 135.0: 180.0, 150.0: 180.0, 165.0: 180.0,
    180.0: 180.0,
    195.0: -168.6, 210.0: -163.4, 225.0: -158.5,
    240.0: -102.2, 255.0: -90.0,
    285.0: 0.0,   300.0: 0.0,   315.0: 0.0,   330.0: 0.0,   345.0: 0.0,
    0.0: None, 90.0: None, 270.0: None,
}

DIRS8 = {"N": 90.0, "NE": 45.0, "E": 0.0, "SE": -45.0,
         "S": -90.0, "SW": -135.0, "W": 180.0, "NW": 135.0, "STILL": None}

DEFAULT_F = 0.8
DEFAULT_MS = 300


def _sh():
    return adb_shell.get()


def point(angle_deg, f=DEFAULT_F):
    """角度 + 幅度 → 设备触点坐标。angle：0=正东，90=正北（屏幕上方），逆时针为正。"""
    a = math.radians(float(angle_deg))
    x = CX + f * RX * math.cos(a)
    y = CY - f * RY * math.sin(a)
    return x, y


def point_xy(dx, dy, f=DEFAULT_F):
    """方向向量（游戏世界 dx, dz）→ 触点坐标。dz 正方向映射到屏幕上方。"""
    m = math.hypot(dx, dy)
    if m < 1e-9:
        return CX, CY
    return point(math.degrees(math.atan2(dy, dx)), f)


def down(x=None, y=None):
    _sh().run("input motionevent DOWN %d %d" % (int(round(CX if x is None else x)),
                                                int(round(CY if y is None else y))), timeout=6.0)
    time.sleep(0.05)


def move_to(x, y):
    _sh().run("input motionevent MOVE %d %d" % (int(round(x)), int(round(y))), timeout=6.0)


def up(x=None, y=None):
    _sh().run("input motionevent UP %d %d" % (int(round(CX if x is None else x)),
                                              int(round(CY if y is None else y))), timeout=6.0)


def move(angle_deg, ms=DEFAULT_MS, f=DEFAULT_F, settle=0.12):
    """按住某角度 ms 毫秒后松开。返回实际按住时长（秒）。"""
    x, y = point(angle_deg, f)
    down()
    move_to(x, y)
    time.sleep(max(0.0, ms / 1000.0))
    up(x, y)
    if settle:
        time.sleep(settle)
    return ms / 1000.0


def move_dir(name, ms=DEFAULT_MS, f=DEFAULT_F, settle=0.12):
    """八向兼容入口（N/NE/.../STILL）。STILL 只松开不动作。"""
    a = DIRS8.get(str(name).upper())
    if a is None:
        stop()
        if settle:
            time.sleep(settle)
        return 0.0
    return move(a, ms=ms, f=f, settle=settle)


_HOLD = {"down": False, "angle": None}


def hold(angle_deg, f=DEFAULT_F):
    """开始持续走（不等时长，调 stop() 结束）。重复调用只改方向不重按。"""
    x, y = point(angle_deg, f)
    if not _HOLD["down"]:
        down()
        _HOLD["down"] = True
    move_to(x, y)
    _HOLD["angle"] = angle_deg
    return _HOLD


def stop(settle=0.0):
    if _HOLD["down"]:
        up()
        _HOLD["down"] = False
        _HOLD["angle"] = None
    if settle:
        time.sleep(settle)


def corr(angle_deg):
    """按 24 向校正表把「想要的角度」映射成「该请求的角度」。

    只做最近邻 + 残差补偿，不做插值 —— 游戏侧对触点方向本身有量化，
    插值出来的中间值实测会被吃成相邻轴（见 DEAD_ENDS）。
    """
    a = (float(angle_deg) + 540.0) % 360.0 - 180.0
    best, berr = a, 1e9
    for req, got in CAL.items():
        if got is None:
            continue
        r = (req + 540.0) % 360.0 - 180.0
        g = (got + 540.0) % 360.0 - 180.0
        err = abs((g - a + 540.0) % 360.0 - 180.0)
        if err < berr:
            berr, best = err, r
    return best


def toward(x0, z0, x1, z1, ms=DEFAULT_MS, f=DEFAULT_F, corrected=True, settle=0.12):
    """朝 (x1,z1) 走一步。(x0,z0) 是当前位置，(x1,z1) 是目标。"""
    dx, dz = (x1 - x0), (z1 - z0)
    if math.hypot(dx, dz) < 1e-6:
        stop(settle)
        return None
    ang = math.degrees(math.atan2(dz, dx))
    if corrected:
        ang = corr(ang)
    return move(ang, ms=ms, f=f, settle=settle)


def toward_opp(ms=DEFAULT_MS, f=DEFAULT_F, corrected=True, settle=0.12):
    """朝当前对手走一步。需要 live_read 可用。"""
    import live_read as LR
    s = LR.read(with_cd=False)
    a, b = s.get("self") or {}, s.get("opp") or {}
    pa, pb = a.get("pos"), b.get("pos")
    if not pa or not pb:
        return None
    return toward(pa[0], pa[2], pb[0], pb[2], ms=ms, f=f, corrected=corrected, settle=settle)


def away_opp(ms=DEFAULT_MS, f=DEFAULT_F, settle=0.12):
    """朝远离对手的方向走一步。"""
    import live_read as LR
    s = LR.read(with_cd=False)
    a, b = s.get("self") or {}, s.get("opp") or {}
    pa, pb = a.get("pos"), b.get("pos")
    if not pa or not pb:
        return None
    return toward(pa[0], pa[2], pa[0] - (pb[0] - pa[0]), pa[2] - (pb[2] - pa[2]),
                  ms=ms, f=f, settle=settle)


# ======================================================================
# 闭环走位（推荐用法）
# ======================================================================
# 开环查表不可靠：实测同一角度 θ 在不同位置打出来的世界方向能差 40°
# （场地纵深只有 ~2 单位、横向 ~13 单位，v_z=2.05/s vs v_x=5.62/s，
#  游戏又把触点方向量化成有限档 —— 见 .tmp/_k1.py / _ctr1.py）。
# 但 AI 每帧都在读坐标，所以根本不需要开环映射：
# 按住摇杆不放，每 60ms 量一次实际速度方向，按误差反推触点角度即可。
# 这是自校准的，换忍者 / 换场地 / 换模拟器都不用重标。

class Seeker:
    """闭环走位：hold 住摇杆，按实际位移方向纠偏。

        sk = Seeker()
        sk.down()
        sk.seek_to(tx, tz, secs=1.0)   # 朝世界坐标 (tx,tz) 走 1 秒
        sk.up()

    seek_to 内部每 tick：
      1. 读 self.pos，算实际速度方向（EMA 平滑）
      2. 与「期望方向」比较，按 err * gain 修触点角度
      3. 用修好的角度重新发 motionevent MOVE（不用松开再按）
    """

    def __init__(self, f=0.85, tick=0.06, gain=0.9, ema=0.5):
        self.f = f
        self.tick = tick
        self.gain = gain
        self.ema = ema
        self.angle = 0.0
        self._down = False
        self._v = None          # EMA 速度方向（度）
        self.hist = []

    # ---- 摇杆 ----
    def down(self):
        if not self._down:
            down()
            self._down = True
            move_to(*point(self.angle, self.f))
            time.sleep(self.tick)
        return self

    def up(self):
        if self._down:
            up()
            self._down = False
        return self

    def __enter__(self):
        return self.down()

    def __exit__(self, *a):
        self.up()
        return False

    def _set(self, ang):
        self.angle = (float(ang) + 540.0) % 360.0 - 180.0
        move_to(*point(self.angle, self.f))

    # ---- 位置 ----
    @staticmethod
    def _pos():
        import live_read as LR
        p = LR.read(with_cd=False)["self"].get("pos")
        return (p[0], p[2]) if p else None

    def seek_to(self, tx, tz, secs=1.0, stop_at=0.35):
        """朝 (tx,tz) 走。距目标 < stop_at 就提前停。返回走完的位置。"""
        self.down()
        t_end = time.time() + max(0.05, secs)
        p0 = self._pos()
        if not p0:
            self.up()
            return None
        last, last_t = p0, time.time()
        while time.time() < t_end:
            time.sleep(self.tick)
            p = self._pos()
            if not p:
                continue
            now = time.time()
            dt = max(1e-3, now - last_t)
            dx, dz = p[0] - last[0], p[1] - last[1]
            last, last_t = p, now

            want = math.degrees(math.atan2(tz - p[1], tx - p[0]))
            if math.hypot(tx - p[0], tz - p[1]) < stop_at:
                break
            if math.hypot(dx, dz) < 1e-4:
                # 没测到位移（可能是这次 tick 撞到边界或 MOVE 还没生效）——
                # 小幅抖一下角度，避免死锁在某个被量化为 0 的方向上
                self._set(self.angle + 8.0)
                continue
            got = math.degrees(math.atan2(dz, dx))
            # 与 EMA 融合，抑制单帧噪声
            if self._v is None:
                self._v = got
            else:
                e = (got + 540.0) % 360.0 - 180.0
                self._v = (self._v + self.ema * ((e - self._v + 540.0) % 360.0 - 180.0) + 540.0) % 360.0 - 180.0
            err = (want - self._v + 540.0) % 360.0 - 180.0
            self._set(self.angle + self.gain * err)
            self.hist.append((round(now, 2), round(p[0], 2), round(p[1], 2), round(want, 1), round(self._v, 1), round(err, 1)))
        self.up()
        return self._pos()

    def seek_opp(self, secs=0.6, stop_at=0.9):
        """朝对手走。"""
        import live_read as LR
        s = LR.read(with_cd=False)
        b = (s.get("opp") or {}).get("pos")
        if not b:
            return None
        return self.seek_to(b[0], b[2], secs=secs, stop_at=stop_at)

    def flee_opp(self, secs=0.6):
        """背对对手走。"""
        import live_read as LR
        s = LR.read(with_cd=False)
        a = (s.get("self") or {}).get("pos")
        b = (s.get("opp") or {}).get("pos")
        if not a or not b:
            return None
        return self.seek_to(a[0] - (b[0] - a[0]) * 3.0, a[2] - (b[2] - a[2]) * 3.0, secs=secs)


if __name__ == "__main__":
    import sys
    print("摇杆盘心 (%.1f, %.1f)  RX=%.1f RY=%.1f" % (CX, CY, RX, RY))
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    if n:
        for th in range(0, 360, 360 // n):
            x, y = point(th)
            print("  %3d° -> (%.1f, %.1f)" % (th, x, y))
    else:
        print("用法: py -u runtime/move360.py [N]   # N=角度分段数，如 24")