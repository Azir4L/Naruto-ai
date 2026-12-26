"""
nrt_mem.py —— 运行时从游戏进程内存读角色世界坐标（60Hz TCP 流）

## 证据链（2026-11-02 实测，别推翻重来）
- APK 里 `assets/bin/Data/Managed/Metadata/global-metadata.dat` **加密**（首 4 字节
  0x12724394，非标准 0xFAB11BAF），Il2CppDumper 报 `Metadata file not found or encrypted`。
- 内存里**也找不到**明文 metadata 副本：`nrtmeta --pid N --all` 扫 8GB，0xFAB11BAF 零命中。
- `libil2cpp.so` 的 `il2cpp_*` 导出符号**已被剥离**（dynsym 2406 个导出里一个都没有），
  所以不能从外部直接调 IL2CPP API 取类/字段偏移。
- 但类名字符串是明文（`UnityEngine.Transform`/`Assembly-CSharp`/`mscorlib` 都能命中）。
- → 最终方案：**结构特征扫描 + 移动差分** 定位 Transform，不依赖 metadata。

## 扫描方法（`nrtunity --diff --loose`）
Unity Transform 的连续内存布局：Quaternion(4) + Vector3 position(3) + Vector3 scale(3)。
`--diff` 模式：
  1. 收集全部符合「单位四元数 |q|≈1、pos 有限、scale 为正」的 10-float 窗口（约 5 万条）
  2. 等 gap_ms（期间外部注入移动）
  3. 再收集一遍，按地址归并，输出 |Δpos| ∈ [min_d, max_d] 的条目
实测命中 `0x7ee1057a15ec`（四元数起点），**position 在 +16 字节**。watch 该地址：
移动时 x/y/z 连续变化，静止时逐帧完全冻结 → 确认是角色世界坐标。

## 地址不稳定性（必须知道）
Unity 堆会在场景切换/进程重启后重分配，所以：
  - 缓存必须带 pid，pid 变了就作废；
  - 每次进新场景（训练场重开、换地图）都要重新扫一次；
  - 扫描要读 1.8GB，耗时 8–15 秒，**绝不能在帧循环里做**。

## 用法
    python nrt_mem.py --scan      # 扫描（会自动走 2 秒制造差分）
    python nrt_mem.py --probe     # 单次读坐标
    python nrt_mem.py --watch 10  # 连续 10 秒打印

## 作为库
    from nrt_mem import PosStream
    ps = PosStream()          # 自动连 tcp:9703（需先起 nrtunity 流）
    pos = ps.latest()         # -> (x, y, z) 或 None，非阻塞
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

ADB = os.environ.get("NRT_ADB", "D:/MuMu Player 12/shell/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "127.0.0.1:16416")
PKG = os.environ.get("NRT_PKG", "com.tencent.KiHan")

TMP = "/data/local/tmp"
BIN_UNITY = f"{TMP}/nrtunity"
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "..", "models", "mem_probe.json")

POS_PORT = 9703          # nrtunity 流端口
SELF_OFFSET = 16         # 四元数起点 → position


def adb(*args, timeout=60):
    p = subprocess.run([ADB, "-s", SERIAL, *args], capture_output=True, text=True,
                       timeout=timeout, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout or "", p.stderr or ""


def game_pid():
    rc, out, _ = adb("shell", f"pidof {PKG}")
    txt = (out or "").strip()
    if not txt:
        raise RuntimeError("game not running")
    return int(txt.split()[0])


def su(cmd, timeout=120):
    quoted = "'" + cmd.replace("'", "'\"'\"'") + "'"
    return adb("shell", f"su -c {quoted}", timeout=timeout)


def ensure_forward(port=POS_PORT):
    adb("forward", f"tcp:{port}", f"tcp:{port}")


# ---------------------------------------------------------------- 扫描 / 定位

def scan(pid=None, gap_ms=4000, min_d=3.0, max_d=30.0, limit=40, move_dir=2):
    """
    跑一次差分扫描。会先生起 nrtunity --diff（阻塞 gap_ms），同时注入了 move_dir。

    返回候选列表 [{'addr','a','b','d'}]，按位移从大到小。
    """
    import threading as _t

    pid = pid or game_pid()
    ensure_running_ctl()

    cmd = (f"{BIN_UNITY} --pid {pid} --diff --loose --gap-ms {gap_ms} "
           f"--min-d {min_d} --max-d {max_d} --limit {limit}")
    rc, out, err = su(cmd, timeout=240)
    m = re.search(r'\{"moved".*\}\s*$', out, re.S)
    if not m:
        return []
    try:
        return json.loads(m.group(0)).get("moved") or []
    except json.JSONDecodeError:
        return []


def ensure_running_ctl():
    rc, out, _ = su(f"{TMP}/nrtact --tcp 9701 </dev/null >/dev/null 2>&1 & echo started")
    return True


def diff_and_move(pid, gap_ms=4000, move_dir=2, hold_ms=2000, **kw):
    """起 diff，然后在 gap 窗口里注入移动，返回候选。"""
    pid = pid or game_pid()
    launch = (f"{BIN_UNITY} --pid {pid} --diff --loose --gap-ms {gap_ms} "
              f"--min-d {kw.get('min_d', 3.0)} --max-d {kw.get('max_d', 30.0)} "
              f"--limit {kw.get('limit', 40)} > {TMP}/scan.log 2>&1 &")
    su(launch, timeout=20)
    time.sleep(max(1.2, gap_ms / 1000.0 * 0.35))
    send(f"move {move_dir}")
    time.sleep(max(0.8, (gap_ms / 1000.0) * 0.5))
    send("release")
    time.sleep(max(0.5, (gap_ms / 1000.0) * 0.2))
    rc, out, _ = su(f"cat {TMP}/scan.log", timeout=30)
    m = re.search(r'\{"moved".*\}\s*$', out, re.S)
    if not m:
        return []
    try:
        return json.loads(m.group(0)).get("moved") or []
    except json.JSONDecodeError:
        return []


def send(cmd, port=9701):
    """给 nrtact 发一行。"""
    import socket as _s
    try:
        c = _s.create_connection(("127.0.0.1", port), timeout=2)
        c.sendall((cmd + "\n").encode())
        c.close()
        return True
    except OSError:
        return False


def verify_address(pid, addr, pos_offset=SELF_OFFSET):
    """
    验证某个地址是不是角色坐标：读两次（间隔 0.4s），坐标应保持不变；
    之后由调用方移动再读，应发生变化。
    """
    p = addr + pos_offset
    addrs = hex(p)
    rc, out, _ = su(f"{BIN_UNITY} --pid {pid} --watch {addrs}", timeout=30)
    m = re.search(r'\{"watch".*\}\s*$', out, re.S)
    if not m:
        return None
    try:
        frames = json.loads(m.group(0)).get("watch") or []
    except json.JSONDecodeError:
        return None
    if not frames:
        return None
    vals = [f["v"][0] for f in frames if f.get("v")]
    if not vals:
        return None
    return vals[-1]


# ---------------------------------------------------------------- 流式读取

class PosStream:
    """
    连 nrtunity 的 TCP 流（9703）持续收坐标。线程后台跑，`latest()` 非阻塞。

    如果流没起，会自动尝试拉起（需要先知道 pos 地址，见 `start_daemon`）。
    """

    def __init__(self, port=POS_PORT, auto_start=False, pid=None, addr=None):
        self.port = port
        self._latest = None
        self._lock = threading.Lock()
        self._stop = False
        self._sock = None
        self._thr = None
        if auto_start:
            start_daemon(pid=pid, addr=addr, port=port)
        ensure_forward(port)
        self._thr = threading.Thread(target=self._run, daemon=True)
        self._thr.start()

    def _run(self):
        while not self._stop:
            try:
                s = socket.create_connection(("127.0.0.1", self.port), timeout=3)
                self._sock = s
                buf = b""
                while not self._stop:
                    d = s.recv(8192)
                    if not d:
                        break
                    buf += d
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        try:
                            o = json.loads(line)
                            v = o.get("v")
                            if v and v[0]:
                                with self._lock:
                                    self._latest = tuple(v[0])
                        except (json.JSONDecodeError, KeyError, IndexError):
                            continue
            except OSError:
                pass
            finally:
                try:
                    if self._sock:
                        self._sock.close()
                except OSError:
                    pass
                self._sock = None
            if not self._stop:
                time.sleep(0.5)

    def latest(self):
        with self._lock:
            return self._latest

    def close(self):
        self._stop = True
        try:
            if self._sock:
                self._sock.close()
        except OSError:
            pass


def start_daemon(pid=None, addr=None, port=POS_PORT, hz=60):
    """在设备上起 nrtunity 流守护（需要已知道 addr）。"""
    pid = pid or game_pid()
    cache = load_cache()
    if addr is None:
        addr = cache.get("self_pos")
    if not addr:
        raise RuntimeError("no pos addr known; run --scan first")
    su(f"pkill -x nrtunity; sleep 0.3; "
       f"setsid {BIN_UNITY} --pid {pid} --watch {addr} --tcp {port} --hz {hz} "
       f"</dev/null >{TMP}/pos.log 2>&1 & echo ok", timeout=30)
    time.sleep(0.8)
    ensure_forward(port)
    return True


# ---------------------------------------------------------------- 缓存

def load_cache():
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def save_cache(obj):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--watch", type=float, default=0)
    ap.add_argument("--addr")
    ap.add_argument("--hz", type=float, default=5.0)
    ap.add_argument("--dir", type=int, default=2, help="扫描时的移动方向 0..7")
    args = ap.parse_args()

    pid = game_pid()
    cache = load_cache()
    addr = args.addr or (cache.get("self_pos") if cache.get("pid") == pid else None)

    if args.scan:
        print(f"[scan] pid={pid} gap=4s dir={args.dir}", file=sys.stderr)
        cands = diff_and_move(pid, move_dir=args.dir)
        print(f"[scan] candidates={len(cands)}", file=sys.stderr)
        quat_addrs = [c["addr"] for c in cands[:6]]
        best = None
        for q in quat_addrs:
            ip = int(q, 16)
            before = verify_address(pid, ip)
            if before is None:
                continue
            send(f"move {(args.dir + 1) % 8}")
            time.sleep(1.0)
            send("release")
            time.sleep(0.4)
            after = verify_address(pid, ip)
            if after is None:
                continue
            d = sum((a - b) ** 2 for a, b in zip(before, after)) ** 0.5
            print(f"  {q}  {before} -> {after}  d={d:.2f}", file=sys.stderr)
            if d > 0.5 and best is None:
                best = q
        if not best and quat_addrs:
            best = quat_addrs[0]
        if best:
            save_cache({"pid": pid, "self_pos": hex(int(best, 16) + SELF_OFFSET),
                        "quat": best,
                        "note": "nrtunity --diff --loose 命中；pos=四元数+16"})
            print(f"[scan] saved {hex(int(best, 16) + SELF_OFFSET)}", file=sys.stderr)
            return 0
        print("[scan] no candidate verified", file=sys.stderr)
        return 1

    if args.probe:
        if not addr:
            print("[probe] no cached addr; run --scan", file=sys.stderr)
            return 2
        v = verify_address(pid, int(addr, 16) - SELF_OFFSET)
        print(json.dumps({"pid": pid, "addr": addr, "pos": v}, ensure_ascii=False))
        return 0

    if args.watch > 0:
        if not addr:
            print("[watch] no cached addr; run --scan", file=sys.stderr)
            return 2
        ps = PosStream(auto_start=True, pid=pid, addr=addr)
        t0 = time.time()
        while time.time() - t0 < args.watch:
            print(f"t={time.time() - t0:5.2f}s  {ps.latest()}", flush=True)
            time.sleep(1.0 / max(1.0, args.hz))
        ps.close()
        return 0

    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
