#!/usr/bin/env python
"""
nrtnet.py —— 设备侧 Daemon 的 PC 客户端（TCP 长连接）

解决的核心问题：每帧起一个 `adb exec-out screencap` 要 1.5s。
改为常驻连接后，帧率由设备侧 screencap 决定（实测 7 fps 左右）。

前置（一次性）：
    adb -s 127.0.0.1:16416 forward tcp:9701 tcp:9701    # nrtact 控制
    adb -s 127.0.0.1:16416 forward tcp:9702 tcp:9702    # nrtcap 视频流
    adb shell "su -c 'setsid /data/local/tmp/nrtact --tcp 9701 </dev/null >/data/local/tmp/act.log 2>&1 &'"
    adb shell "su -c 'setsid /data/local/tmp/nrtcap --tcp 9702 --fps 20 </dev/null >/data/local/tmp/cap.log 2>&1 &'"

用法：
    from nrtnet import ActClient, CapClient
    act = ActClient(); act.send('act1 10')
    cap = CapClient(); cap.connect()
    ts, frame = cap.next_frame()      # frame = uint8[90,160,3]
"""
import json
import os
import socket
import struct
import time

import numpy as np

HOST = "127.0.0.1"
ACT_PORT = 9701
CAP_PORT = 9702

MAGIC = 0x4E525431
FW, FH, FC = 160, 90, 3
REC = 8 + FW * FH * FC      # 每帧字节数


# 摇杆几何（见 runtime/nrt_stick.py 与 docs/STICK_GEOMETRY.md）
# kmp ClassKeyboardDisc origin=(1709,7672) radius=772 / 10000 归一化 →
#   cx=1709/10000*2560=437.5  cy=7672/10000*1440=1104.8  r=772/10000*2560=197.6
# nrtact 出厂默认 (400,1120,150) 是错的：中心偏 (-37.5,+15.2) 把 8 向各旋转
# -15.6°~+12.8°；半径 150 只有盘半径的 77%。
# 注意 r 取「真实盘半径」而非更小值：这样直向(推程 r)与斜向(推程 r*√2)
# 都会被盘缘 clamp 到 100% 行程，天然同速，不依赖固件里的 √2 补偿。
STICK_CX, STICK_CY, STICK_R = 437, 1105, 198
_AUTO_STICK = os.environ.get("NRT_NO_STICK_ENSURE", "") != "1"

# ---------------------------------------------------------------- CD 事件日志
# 训练场实测**根本不消耗技能 CD**（连放两次 skill1 都是满额伤害），内存里也没有
# 可用的倒计时字段 → 面板的 CD 只能靠「动作下发时刻」自管估值。
# 这里把每次 `act1 <idx>` 的时刻写进 models/cd_usage.json，dashboard 读它算剩余。
_CD_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "cd_usage.json")
_CD_IDX = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
           13: "sub", 15: "summon", 16: "scroll",
           17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a",
           # 27 槽扩展（2026-11-07）：长按派生。它们不是设备原生命令，
           # 由 nrt_hold.press() 用 tap+combo 拼出来，但 CD 记账仍要认。
           22: "ult_a", 23: "ult_b", 24: "ult_c", 25: "c1La", 26: "c3La"}


def _note_action(idx):
    """记录一次技能下发的时刻（best-effort，失败不影响动作）。"""
    name = _CD_IDX.get(idx)
    if not name:
        return
    try:
        try:
            with open(_CD_LOG, "r", encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            d = {}
        d[name] = time.time()
        tmp = _CD_LOG + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, _CD_LOG)
    except Exception:
        pass


class ActClient:
    """nrtact 控制通道（持久 TCP，一行一条命令）

    ══════════════════════════════════════════════════════════════════════
    ★★★ 2026-11-15：后端可切换到 adb（1.80.80.8 上 uinput 注入整体失效）
    ══════════════════════════════════════════════════════════════════════
    实测证据（判据 `act_guard.frame_diff`，1.79 标定：待机 0.6~1.2、真实位移 27~32）：

        nrtact move 6   0.73      ← 等于待机
        nrtact move 2   0.80      ← 等于待机
        nrtact act1 9   0.78      ← 技能键也没触发（变化像素 3904 vs 待机 4456）
        adb input motionevent   32.7 ~ 49.8   ★ 有效
        adb input tap 技能键     frame_diff 12.1~56.0  ★ 有效

    所以这里保留 TCP 通道（`LD_ACT=nrt` 可强制用），但默认把 `send()` 转给
    `adb_act.AdbActClient` —— 命令词表逐字兼容，**上层 300 处调用点一行不用改**
    （autoplay / nrt_env / orb_locate / nrt_hold / 各种标定脚本）。

    为什么不在每个脚本里改：这个项目踩过 11 次「加了新东西但没生效」的静默失效，
    其中两次就是因为「改了一条路径，别的路径还走旧的」。收敛到唯一入口才安全。
    """

    def __init__(self, host=HOST, port=ACT_PORT, timeout=5.0):
        self._adb = None
        back = os.environ.get("LD_ACT", "adb").lower()
        if back != "nrt":
            try:
                import adb_act
                self._adb = adb_act.AdbActClient()
            except Exception as e:      # noqa: BLE001
                print("[nrtnet] adb 后端不可用（%r），回退 nrtact TCP" % (e,), flush=True)
                self._adb = None
        if self._adb is not None:
            self.sock = None
            self.buf = b""
            return
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buf = b""
        # 连接即校正摇杆几何：nrtact 重启会把它重置成源码里的默认值，
        # 每个新连接补一次，脚本就不用各自记得调 setstick。
        if _AUTO_STICK:
            try:
                self.send("setstick %d %d %d" % (STICK_CX, STICK_CY, STICK_R))
            except Exception:
                pass

    def send(self, cmd, read_reply=False):
        # ── adb 后端：命令直接转过去（CD 记账在下面统一补）──
        if self._adb is not None:
            rep = self._adb.send(cmd, read_reply=read_reply)
            if cmd.startswith("act1 "):
                try:
                    _note_action(int(cmd.split()[1]))
                except Exception:
                    pass
            return rep if read_reply else ""
        try:
            self.sock.sendall((cmd + "\n").encode())
        except OSError:
            # 连接被对端关掉（设备侧 daemon 重启 / 上一局 close 过）→ 重连一次。
            # 不重连的话长跑会在第二局直接 WinError 10038 崩掉，整批数据白采。
            self._reconnect()
            self.sock.sendall((cmd + "\n").encode())
        # 技能动作 → 记时刻给面板算 CD（见 _note_action 上方注释）
        if cmd.startswith("act1 "):
            try:
                _note_action(int(cmd.split()[1]))
            except Exception:
                pass
        if read_reply:
            time.sleep(0.02)
            try:
                self.sock.settimeout(0.1)
                return self.sock.recv(4096).decode(errors="replace")
            except socket.timeout:
                return ""
            finally:
                self.sock.settimeout(5.0)

    def _reconnect(self, timeout=5.0):
        if self._adb is not None:
            return self                      # adb 后端无连接可重连
        try:
            self.sock.close()
        except Exception:
            pass
        self.sock = socket.create_connection((HOST, ACT_PORT), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buf = b""
        if _AUTO_STICK:
            try:
                self.sock.sendall(("setstick %d %d %d" % (STICK_CX, STICK_CY, STICK_R)).encode() + b"\n")
            except Exception:
                pass
        return self

    def probe(self):
        return self.send("probe", read_reply=True)

    def note_action(self, idx):
        """让调用方显式记账一次动作（用于 nrt_hold 拼出来的长按派生）。

        `send()` 只在 `cmd.startswith("act1 ")` 时记 CD；而长按派生走的是
        `tap 1` + `combo 2 900` 两条命令，`send()` 认不出这是「ult_a」，
        于是 CD 面板对奥义无记录 → pick_skill 的 cooldown 闸门失效 →
        同一发奥义会被无限重复选中。所以 nrt_hold.press() 要补调这个。
        """
        try:
            _note_action(int(idx))
        except Exception:
            pass

    def close(self):
        # ★ adb 后端：socket 从没建过，close 要转给 AdbActClient（它会抬杆+松键）
        if self._adb is not None:
            try:
                self._adb.close()
            except Exception:
                pass
            return
        try:
            self.sock.close()
        except Exception:
            pass


class CapClient:
    """nrtcap 视频流通道"""

    def __init__(self, host=HOST, port=CAP_PORT, timeout=10.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buf = bytearray()
        self.header = None
        self.frames = 0

    def _read_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(262144)
            if not chunk:
                raise ConnectionError("cap stream closed")
            self.buf.extend(chunk)
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def read_header(self):
        if self.header is None:
            magic, w, h, c = struct.unpack("<IIII", self._read_exact(16))
            if magic != MAGIC:
                raise ValueError(f"bad magic 0x{magic:08X}")
            self.header = (w, h, c)
        return self.header

    def next_frame(self):
        """返回 (ts_us, uint8[h,w,3])"""
        w, h, c = self.read_header()
        rec = self._read_exact(8 + w * h * c)
        ts = struct.unpack("<q", rec[:8])[0]
        arr = np.frombuffer(rec[8:], dtype=np.uint8).reshape(h, w, c)
        self.frames += 1
        return ts, arr

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


if __name__ == "__main__":
    import sys

    print("connecting act…")
    a = ActClient()
    print(a.probe())

    print("connecting cap…")
    c = CapClient()
    print("header", c.read_header())

    t0 = time.time()
    n = 0
    last = None
    while time.time() - t0 < 5.0:
        ts, fr = c.next_frame()
        n += 1
        last = fr
    el = time.time() - t0
    print(f"{n} frames in {el:.2f}s = {n/el:.2f} fps   shape={last.shape}")

    a.send("act1 2")
    time.sleep(0.3)
    a.send("act1 8")
    print("act test sent")
    a.close()
    c.close()
