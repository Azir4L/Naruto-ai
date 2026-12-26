# -*- coding: utf-8 -*-
"""adb_act.py —— 用 adb 通道替换已失效的 nrtact（uinput 注入）动作下发。

═══ 为什么要这一层（2026-11-15） ═══
游戏更新到 1.80.80.8 之后，`nrtact` 的 uinput 注入**整体失效**：

    nrtact move 6   frame_diff 0.73   （待机基线 0.62~0.85 → 完全等于待机）
    nrtact move 2   frame_diff 0.80   （同上）
    nrtact act1 9   frame_diff 0.78   （技能键也没触发，变化像素 3904 = 待机 4456）

而同样的动作走 adb 就有效（判据 `act_guard.frame_diff`，1.79 标定值：
待机 0.6~1.2、真实位移 27~32）：

    input motionevent DOWN/MOVE  → 按住期间 32.7 → 49.8（8/8 采样有效）
    adb tap 一技能键             → 变化像素 14064（vs 待机 4456）
    adb tap 秘卷键               → frame_diff 18.04 / 变化像素 88697 ★
    input swipe / input tap      → 均有效

所以本模块把 nrtact 的命令词表**原样实现**在 adb 之上，`send()` 签名与
`nrtnet.ActClient` 完全一致 —— 上层（`nrt_hold.press` / `nrt_env.step` /
`autoplay`）一行不用改，只要换掉构造出来的对象。

═══ 命令词表（与 device/nrtact.c 对齐） ═══
    move <0..7|8>        0..7 = 按住摇杆该方向；8 = 抬杆回中（持续性动作）
    act1 <idx>           动作索引 9..26（见 nrt_actions）：单键 / 划 / 长按派生
    tap <btn>            按钮号 0..7 短按（55 ms）
    hold <btn>           按下不放
    release              松开当前按住的键
    combo <btn> <ms>     按下-按住 ms-松开
    setstick x y r       摇杆几何（这里只记录，实际坐标由 touch_stick 决定）
    reset                抬杆 + 清空所有按住状态
    probe                返回一句状态（调试用）

═══ 关键设计 ═══
1. **摇杆是按住式**：`move <d>` 只在方向变化时下发一次 DOWN/MOVE，
   之后保持不动（游戏侧持续走位）。`move 8` 才抬杆。
   这和 nrtact 的语义一致 —— 它也是记 `g_cur_dir` 只在变化时 `finger_move`。
2. **走常驻 adb shell**（`adb_shell.py`，2026-12-12 起）：每条命令 p50 7.39 ms，
   而旧的「每次 `subprocess.run` 起新进程」是 p50 39.8 ms（慢 5.4×）。
   30 Hz 闭环实测：60 步 / 目标 2.00 s / 实际 2.00 s / 单步 mean 33.4 ms。
3. **坐标是 logic 2560x1440**，`input tap` 直接吃，不做旋转换算
   （`relaunch.py:7` 已确认）。
4. 所有 adb 调用统一走 `mem_dd._adb()`，它带 `-s SERIAL`，避免多设备时
   报 `more than one device/emulator` 并静默返回空（第 8 个静默失效）。
"""
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrt_actions as A      # noqa: E402
import touch_stick as TS     # noqa: E402
import adb_shell as _ADS    # noqa: E402

_SH = _ADS.get()             # 进程内单例常驻 shell

# ── 按钮逻辑坐标（device/nrtact.c:65-79 的 nrt_btn_pos，2560x1440） ──
BTN_POS = [
    (2289, 1182),   # 0 普攻
    (2002, 1280),   # 1 一技能
    (2035, 993),    # 2 二技能
    (2303, 869),    # 3 三技能 / 奥义
    (1734, 1288),   # 4 替身
    (1900, 1180),   # 5 备用（环内侧安全区）
    (2303, 345),    # 6 通灵
    (2303, 587),    # 7 密卷
]

TAP_MS = 55          # 短按按住时长（nrtact 的 g_hold_ms 默认值）
PAIR_GAP_MS = 120    # 「划」的两个键间隔（实测窗口 90~160 ms）

_SERIAL = os.environ.get("LD_SERIAL") or __import__("adb_path").find_serial()
_ADB = os.environ.get("LD_ADB") or __import__("adb_path").find_adb()


def _adb(args, timeout=8.0):
    cmd = [_ADB, "-s", _SERIAL] + list(args)
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return p.returncode, p.stdout.decode(errors="replace"), \
            p.stderr.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return -9, "", "timeout"
    except Exception as e:      # noqa: BLE001
        return -1, "", repr(e)


def shell(line, timeout=8.0):
    return _adb(["shell", line], timeout=timeout)


class AdbActClient:
    """`nrtnet.ActClient` 的 adb 版替身 —— send() 接口逐字兼容。"""

    def __init__(self, host=None, port=None, timeout=None):
        # ★ 必须是 RLock：`send("reset")` 在持锁状态下调 `self.reset()`，
        #   而 reset() 自己也要拿锁。用普通 Lock 会直接**死锁**（实测挂起
        #   >300 s 没有任何输出，只能 kill）。这类死锁在所有调用点里都表现为
        #   「程序卡住不动」，和「注入失效」一模一样 —— 又一个静默失效形态。
        self._lock = threading.RLock()
        self._dir = 8                 # 当前摇杆方向（8 = 抬杆）
        self._down_btn = None         # 当前按住不放的按钮号
        self.stick = (TS.CX, TS.CY, TS.R)
        self.n_sent = 0
        self.n_fail = 0
        self.n_sh = 0
        self.sum_ms = 0.0
        TS.ensure()

    # ---------------------------------------------------------------- 底层
    def _sh(self, line):
        # ★ 2026-12-12：常驻 adb shell（adb_shell.py），每条命令 39.8 ms -> 7.4 ms。
        #   原来走 subprocess.run 每次 fork 一个 adb.exe，是单步 460 ms 里的头号浪费。
        try:
            ms = _SH.run(line, timeout=8.0)
            if ms is None:
                self.n_fail += 1
                print("[adb_act] FAIL %s" % line[:70], flush=True)
                return False
            self.sum_ms += ms
            self.n_sh += 1
            return True
        except Exception as e:                       # noqa: BLE001
            self.n_fail += 1
            print("[adb_act] EXC %r on %s" % (e, line[:70]), flush=True)
            return False

    def _tap_at(self, x, y, ms=TAP_MS):
        # `input tap` 固定约 55 ms 按下，正好等于 nrtact 的 g_hold_ms
        if ms <= 80:
            return self._sh("input tap %d %d" % (x, y))
        # 需要更长的长按时用 motionevent（否则 tap 时长不可控）
        self._sh("input motionevent DOWN %d %d" % (x, y))
        time.sleep(ms / 1000.0)
        return self._sh("input motionevent UP %d %d" % (x, y))

    def _btn_tap(self, btn, ms=TAP_MS):
        x, y = BTN_POS[int(btn)]
        return self._tap_at(x, y, ms)

    def _btn_down(self, btn):
        x, y = BTN_POS[int(btn)]
        self._sh("input motionevent DOWN %d %d" % (x, y))
        self._down_btn = int(btn)

    def _btn_up(self):
        if self._down_btn is None:
            return True
        x, y = BTN_POS[self._down_btn]
        ok = self._sh("input motionevent UP %d %d" % (x, y))
        self._down_btn = None
        return ok

    def _stick_to(self, direction):
        """把摇杆切到 direction（0..7 按住，8 抬起）。只在变化时下发。"""
        d = int(direction)
        if d == self._dir:
            return True
        if d == 8:
            TS.still()
            self._dir = 8
            return True
        # 换向：保持按下同时改 MOVE 点（TS.press 内部已处理「同一次触摸内换向」）
        name = A.MOVE_NAMES[d]
        TS.press(name)
        self._dir = d
        return True

    # ---------------------------------------------------------------- 对外
    def send(self, cmd, read_reply=False):
        self.n_sent += 1
        parts = str(cmd).strip().split()
        if not parts:
            return ""
        c = parts[0]
        try:
            with self._lock:
                if c in ("quit", "q"):
                    self.reset()
                elif c == "probe":
                    avg = (self.sum_ms / self.n_sh) if self.n_sh else 0.0
                    rep = ("panel=%dx%d stick=(%d,%d,%d) dir=%d btn=%s sent=%d fail=%d "
                           "sh=%d avg=%.2fms"
                           % (TS.LOGIC_W, TS.LOGIC_H, self.stick[0], self.stick[1],
                              self.stick[2], self._dir, self._down_btn,
                              self.n_sent, self.n_fail, self.n_sh, avg))
                    if read_reply:
                        return rep
                    print(rep, flush=True)
                elif c == "move" and len(parts) >= 2:
                    self._stick_to(int(parts[1]))
                elif c == "reset":
                    self.reset()
                elif c == "setstick" and len(parts) >= 4:
                    self.stick = (int(parts[1]), int(parts[2]), int(parts[3]))
                elif c == "hold" and len(parts) >= 2:
                    self._btn_down(int(parts[1]))
                elif c == "release":
                    self._btn_up()
                elif c == "tap" and len(parts) >= 2:
                    self._btn_tap(int(parts[1]))
                elif c == "combo" and len(parts) >= 3:
                    self._btn_tap(int(parts[1]), ms=int(parts[2]))
                elif c == "pair" and len(parts) >= 3:
                    gap = int(parts[3]) if len(parts) >= 4 else PAIR_GAP_MS
                    self._btn_tap(int(parts[1]))
                    time.sleep(gap / 1000.0)
                    self._btn_tap(int(parts[2]))
                elif c == "seq" and len(parts) >= 2:
                    for s in parts[1:]:
                        self._btn_tap(int(s))
                        time.sleep(0.08)
                elif c == "act1" and len(parts) >= 2:
                    self._do_index(int(parts[1]))
                elif c == "aimup":
                    pass                      # 旧瞄准槽，adb 通道用不上
                else:
                    print("[adb_act] 未支持命令：%s" % cmd, flush=True)
        except Exception as e:               # noqa: BLE001
            self.n_fail += 1
            print("[adb_act] EXC %r on %r" % (e, cmd), flush=True)
        return ""

    # ---------------------------------------------------------------- 动作
    def _do_index(self, idx):
        """动作索引 → adb 下发。语义与 nrtact 的 do_index + nrt_hold 拼装一致。"""
        a = int(idx)
        # 走位索引（0..8）
        if 0 <= a <= 7:
            self._stick_to(a)
            return
        if a == 8:
            self._stick_to(8)
            return
        # 单键 9..16 → 按钮 0..7
        if A.ATTACK <= a <= A.SCROLL:
            b = a - A.ATTACK
            if a in _NEEDS_STILL:
                self._stick_to(8)
            self._btn_tap(b)
            return
        # 「划」式连招 17..21 → 两个按钮间隔 120 ms
        if A.FIRST_COMBO <= a < A.FIRST_HOLD:
            i = a - A.FIRST_COMBO
            b1 = A.COMBO_PAIRS[i][0] - A.ATTACK
            b2 = A.COMBO_PAIRS[i][1] - A.ATTACK
            self._stick_to(8)
            self._btn_tap(b1)
            time.sleep(PAIR_GAP_MS / 1000.0)
            self._btn_tap(b2)
            return
        # 长按派生 22..26 → 前置短按 + 长按
        if A.FIRST_HOLD <= a < A.NUM_ACTIONS:
            pre, btn, hold, gap, _is_ult = A.HOLD_SPEC[a - A.FIRST_HOLD]
            self._stick_to(8)
            if pre is not None:
                self._btn_tap(pre - A.ATTACK)
                time.sleep(gap / 1000.0)
            self._btn_tap(btn - A.ATTACK, ms=int(hold))
            return
        print("[adb_act] 未知动作索引 %d" % a, flush=True)

    def note_action(self, idx):
        """兼容 nrtnet.ActClient.note_action（CD 记账由上层自己维护）。"""
        return None

    def probe(self):
        return self.send("probe", read_reply=True)

    def reset(self):
        with self._lock:
            self._btn_up()
            self._stick_to(8)
            TS.still()
            self._dir = 8
        return True
    def close(self):
        try:
            self.reset()
        except Exception:
            pass


# 冲刺型技能出招前要摇杆静止（models/skill_stick.json 实测：skill3 按住仅 1/5 命中）
_NEEDS_STILL = frozenset([A.ATTACK, A.SKILL1, A.SKILL2, A.SKILL3])


def make_client(prefer_adb=True):
    """按可用性返回动作客户端。

    `LD_ACT=adb|nrt` 可强制选择；默认 adb（1.80.80.8 上 nrtact uinput 已失效）。
    """
    want = os.environ.get("LD_ACT", "adb" if prefer_adb else "nrt").lower()
    if want == "nrt":
        import nrtnet
        return nrtnet.ActClient()
    return AdbActClient()


def _gray():
    """取一帧灰度小图（[::4,::4]），与 act_guard._frame 同口径。"""
    import numpy as np
    import shot
    im = shot.full(tries=2)
    g = (im[:, :, 0].astype(np.int16) + im[:, :, 1] + im[:, :, 2]) // 3
    return g[::4, ::4]


def frame_diff_of(fn, secs=0.9):
    """执行 fn() 前后各取一帧，返回平均绝对差。

    与 `act_guard.frame_diff` 同一判据（[::4,::4] 灰度均值差）：
    1.79 标定值 = 待机 0.6~1.2、真实位移 27~32、>12 视为动了。
    这里自己实现一份而不是调 act_guard，是因为后者内部写死
    `ActClient(port=ACT_PORT)` —— 走 nrtact uinput，在本版本恒等于待机。
    """
    import numpy as np
    a = _gray()
    if a is None:
        return -1.0
    fn()
    time.sleep(secs)
    b = _gray()
    if b is None or a.shape != b.shape:
        return -1.0
    return float(np.abs(a - b).mean())


if __name__ == "__main__":
    c = AdbActClient()
    print(c.probe())
    which = sys.argv[1] if len(sys.argv) > 1 else "probe"
    if which == "--check":
        print("\n=== 逐动作自检（判据 frame_diff，待机 0.6~1.2 / 真实 >12）===")
        base = frame_diff_of(lambda: None, secs=0.8)
        print("  待机基线 %.2f" % base)
        cases = (("still", "move 8"), ("E", "move 2"), ("W", "move 6"),
                 ("S", "move 4"), ("N", "move 0"), ("NE", "move 1"),
                 ("attack", "act1 9"), ("skill1", "act1 10"),
                 ("skill2", "act1 11"), ("still2", "move 8"))
        for nm, cmd in cases:
            c.send("move 8")          # ★ 每个 case 前先抬杆：否则基线帧是在走的时候取的
            time.sleep(0.45)
            t0 = time.time()
            d = frame_diff_of(lambda: c.send(cmd), secs=0.9)
            print("  %-8s %-9s diff %6.2f   %.0f ms"
                  % (nm, cmd, d, (time.time() - t0) * 1000), flush=True)
            time.sleep(0.35)
        c.send("move 8")
    else:
        c.send(which)
    c.close()
