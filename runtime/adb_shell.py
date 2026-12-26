# -*- coding: utf-8 -*-
"""adb_shell.py —— 常驻 adb shell 通道（把每命令 ~40 ms 降到 ~7 ms）

=== 为什么要有这一层（2026-12-12 实测） ===

    subprocess.run([adb, 'shell', 'input', 'tap', ...])    p50 39.8 ms   （每次新起 adb 进程）
    常驻 adb shell 上 input tap                             p50  7.39 ms  （本模块）
    常驻 adb shell 上 echo 往返                             p50  0.98 ms

5.4 倍差距全部来自「每次 fork 一个 adb.exe + 建连接」。控制流本来就是串行的，
没有任何理由为每条命令付这个代价。

=== Windows 上的两个坑（都已踩过） ===

1. 不能用 select.select([pipe]) 等输出：
       OSError: [WinError 10093] 应用程序没有调用 WSAStartup，或者 WSAStartup 失败。
   Windows 的 select 只吃 socket。必须用后台线程 iter(f.readline, b'') + queue.Queue。

2. 不能用 p.stdout.read(n) 等定长：管道是行缓冲的语义，读定长会永久阻塞。
   一律按行读，靠 echo token 对齐。

=== 用法 ===

    import adb_shell
    SH = adb_shell.get()                 # 进程内单例
    SH.run("input tap 1280 720")         # 返回耗时 ms，失败 None
    out = SH.cmd_out("pidof com.tencent.KiHan")

注意 input motionevent DOWN/MOVE/UP 三段可以跨进程续接（touch_stick 的历史结论），
所以常驻 shell 不会破坏按住式摇杆的语义。反过来，常驻 shell 反而更安全：
所有命令严格串行，不会出现两条命令交错下发。
"""
import os
import queue
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    import adb_path as _ap
    _ADB = os.environ.get("LD_ADB") or _ap.find_adb()
    _SERIAL = os.environ.get("LD_SERIAL") or _ap.find_serial()
except Exception:                                    # noqa: BLE001
    _ADB = os.environ.get("LD_ADB") or "adb"
    _SERIAL = os.environ.get("LD_SERIAL") or ""


class Shell:
    """一条常驻的 adb shell。所有方法线程安全（内部 RLock 串行化）。"""

    def __init__(self, adb=None, serial=None, auto_spawn=True):
        self.adb = adb or _ADB
        self.serial = serial if serial is not None else _SERIAL
        self._p = None
        self._q = None
        self._lk = threading.RLock()
        self._n = 0
        self.n_cmd = 0
        self.n_fail = 0
        self.sum_ms = 0.0
        self.last_ms = 0.0
        if auto_spawn:
            self.spawn()

    # ------------------------------------------------------------ 进程
    def spawn(self):
        with self._lk:
            self._kill_locked()
            cmd = [self.adb] + (["-s", self.serial] if self.serial else []) + ["shell"]
            self._p = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, bufsize=0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._q = queue.Queue()
            threading.Thread(target=self._reader, args=(self._p, self._q),
                             daemon=True, name="adb-shell-rd").start()
            self._n = 0
            self.run("true", timeout=6.0)     # 预热：吃掉第一条的 adb 握手
        return self

    @staticmethod
    def _reader(p, q):
        try:
            for ln in iter(p.stdout.readline, b""):
                q.put(ln)
        except Exception:                            # noqa: BLE001
            pass
        q.put(None)                                  # EOF 哨兵

    def alive(self):
        return self._p is not None and self._p.poll() is None

    def _kill_locked(self):
        if self._p is not None:
            try:
                self._p.kill()
            except Exception:                        # noqa: BLE001
                pass
            self._p = None

    def close(self):
        with self._lk:
            self._kill_locked()

    # ------------------------------------------------------------ 执行
    def run(self, cmd, timeout=5.0):
        """执行一条命令，返回耗时 ms；超时/进程死返回 None。不解析输出。"""
        ok, _out, ms = self._exec(cmd, timeout)
        return ms if ok else None

    def cmd_out(self, cmd, timeout=5.0):
        """执行并返回输出文本（去掉 token 行）；失败返回 None。"""
        ok, out, _ms = self._exec(cmd, timeout)
        return out if ok else None

    def _exec(self, cmd, timeout):
        with self._lk:
            if not self.alive():
                try:
                    self.spawn()
                except Exception:                    # noqa: BLE001
                    self.n_fail += 1
                    return False, None, 0.0
            self._n += 1
            tok = "__TOK%d__" % self._n
            line = "%s; echo %s\n" % (cmd, tok)
            t0 = time.time()
            try:
                self._p.stdin.write(line.encode())
                self._p.stdin.flush()
            except Exception:                        # noqa: BLE001
                self.n_fail += 1
                self._kill_locked()
                return False, None, (time.time() - t0) * 1000.0

            buf = []
            while True:
                left = timeout - (time.time() - t0)
                if left <= 0:
                    self.n_fail += 1
                    # 超时：进程状态未知，直接重开，避免后续命令错位
                    self._kill_locked()
                    return False, None, (time.time() - t0) * 1000.0
                try:
                    ln = self._q.get(timeout=min(left, 0.5))
                except queue.Empty:
                    continue
                if ln is None:                       # EOF：adb 死了
                    self.n_fail += 1
                    self._kill_locked()
                    return False, None, (time.time() - t0) * 1000.0
                s = ln.decode("utf-8", "replace").strip()
                if s == tok:
                    break
                buf.append(s)

            ms = (time.time() - t0) * 1000.0
            self.n_cmd += 1
            self.sum_ms += ms
            self.last_ms = ms
            return True, ("\n".join(buf) if buf else ""), ms

    # ------------------------------------------------------------ 便捷
    def tap(self, x, y):
        return self.run("input tap %d %d" % (int(x), int(y)))

    def motion(self, kind, x, y):
        return self.run("input motionevent %s %d %d" % (kind, int(x), int(y)))

    def key(self, code):
        return self.run("input keyevent %d" % int(code))

    def stat(self):
        avg = (self.sum_ms / self.n_cmd) if self.n_cmd else 0.0
        return ("[adb_shell] cmds=%d fail=%d avg=%.2f ms last=%.2f ms alive=%s"
                % (self.n_cmd, self.n_fail, avg, self.last_ms, self.alive()))


_SH = None
_SH_LK = threading.Lock()


def get(auto_spawn=True):
    """进程内单例。所有模块共用一条 shell —— 串行化反而保证命令顺序。"""
    global _SH
    with _SH_LK:
        if _SH is None or not _SH.alive():
            _SH = Shell(auto_spawn=auto_spawn)
        return _SH


def run(cmd, timeout=5.0):
    return get().run(cmd, timeout)


def cmd_out(cmd, timeout=5.0):
    return get().cmd_out(cmd, timeout)


def close():
    global _SH
    with _SH_LK:
        if _SH is not None:
            _SH.close()
            _SH = None


if __name__ == "__main__":
    sh = get()
    print(sh.stat())
    for i in range(5):
        print("  echo  %6.2f ms" % sh.run("echo a"))
    for i in range(5):
        print("  tap   %6.2f ms" % sh.tap(1280, 720))
    print(sh.cmd_out("pidof com.tencent.KiHan"))
    print(sh.stat())
