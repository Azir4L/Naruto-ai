# -*- coding: utf-8 -*-
"""mem_dd_reader.py —— 与 nrtread.Reader 同 API 的「安全通道」读取器（v2，段感知 + 合并往返）。

为什么存在（2026-12-12 20:5x 实测复验）：
  * nrtread 走设备侧 process_vm_readv —— 被 TP(libzyte.so) 盯上，读后数秒进程
    以 signal 9 自杀（DEAD_ENDS Q 节，已三次复现）。
  * toybox dd 读 /proc/<pid>/mem —— 走内核 mmap+read，**不做 ptrace 附加**。
    实测：40 次 × 8 MB 连续直读（320 MB），pid 全程不变、无劣化、游戏不崩。
    吞吐：1 MB 0.06 s / 8 MB 0.20 s / 64 MB 1.45 s ⇒ 稳态 40~44 MB/s。

v2 相对 v1 的两个关键改动（2026-12-12 21:0x）：
  1) **段感知**：先取 /proc/<pid>/maps 的 r* 段表，所有地址按段分组，run 一律裁到
     单个已映射段内 —— 避免 dd 撞上未映射空洞就 EIO 截断（v1 会拿到短块）。
  2) **合并往返（方案 B）**：一次 exec-out 里用 `;` 串多个 dd，每 dd 定长输出，
     按期望长度切分；总长不符就逐段重取（安全兜底）。实测 20 个 dd 串一次
     = 119 ms（6.0 ms/段），独立起 20 次 = 826 ms（41 ms/段）。
     再加 **expand**：若某个段 ≤ 8 MB，就直接整段读（一次 dd），后续同段内
     分散地址全部命中页缓存 —— 指针链多轮读取因此常常只剩 1 次 adb 往返。

用法（与 nrtread 完全同签名，可直接替换）：
    import mem_dd_reader as DR
    rd = DR.open_reader()          # 或 DR.DdReader(pid=...)
    rd.read_i32([0x...])           # 与 nrtread 完全同签名
    rd.set_ttl(0.15)               # 同一帧内多轮读共享缓存

★ 纪律：ttl 默认 0.0（不跨调用复用）。给 0.05~0.20 s 可让一帧内多次读共享；
  给大了会把真实的快速变化（CD 帧号）读成常量 —— opp CD 每 0.5 s 掉 15~18 帧，
  0.2 s 缓存最多晚 6 帧，可接受。
"""
import base64
import bisect
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import mem_dd as MD

PAGE = 4096
MAXSPAN = 8 * 1048576          # 单次 dd 上限（mem_dd.MAX_CHUNK）
BATCH_MAX = 16                 # 单次 exec-out 最多串几个 dd（实测 20 个=119 ms）
EXPAND_MAX = 8 * 1048576       # 段小于此值时整段读（expand）
PKG = "com.tencent.KiHan"


# ---------------------------------------------------------------- 常驻 shell
# 2026-12-12 21:0x 实测（pid 21803，单次 adb 往返）：
#   exec-out 单页 dd                     40 ms   ← 每次都要 fork+握手
#   常驻 shell 单页 dd|base64            11.9 ms
#   常驻 shell 16 页 dd|base64           32.8 ms
#   常驻 shell 256 页(1 MB) dd|base64   447.1 ms   (2.3 MB/s)
#   exec-out 裸字节 8 MB                  200 ms    (40 MB/s)
# ⇒ 小读（一帧指针链那种几十个 4 字节）走常驻 shell，大读（expand/扫描）走 exec-out。
#   base64 是为了让二进制跑在 PTY 上不被 0x0d/0x0a 改写（stty raw 也做了，双保险）。
GAP_DEF = 65536               # 页合并间隙默认值（见 DdReader.__init__ 注释）
SHELL_MAX = 128 * 1024         # 单次走常驻 shell 的字节上限（32 页 ≈ 40~60 ms）


class ShellRd(object):
    """常驻 adb shell 的二进制读取端。一次往返 ~8 ms，单页 dd ~12 ms。"""

    def __init__(self, adb=None, serial=None):
        import queue
        import threading
        self.adb = adb or MD.ADB
        self.serial = serial if serial is not None else MD.SERIAL
        self._lk = threading.Lock()
        self._n = 0
        self.n_fail = 0
        self._p = None
        self._q = None
        self._prev_tok = 0.0
        self._spawn()

    def _spawn(self):
        import queue
        import subprocess
        import threading
        cmd = [self.adb] + (['-s', self.serial] if self.serial else []) + ['shell']
        self._p = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, bufsize=0)
        self._q = queue.Queue()

        def _rd():
            try:
                for ln in iter(self._p.stdout.readline, b''):
                    self._q.put(ln)
            except Exception:
                pass
            self._q.put(None)
        threading.Thread(target=_rd, daemon=True, name='dd-sh-rd').start()
        self.raw('true', to=8.0, raw=True)      # 预热，吃掉 adb 握手

    def alive(self):
        return self._p is not None and self._p.poll() is None

    def close(self):
        try:
            if self._p:
                self._p.kill()
        except Exception:
            pass
        self._p = None

    def raw(self, cmd, to=6.0, raw=False):
        """执行一条命令，返回 stdout 字节（去掉 token 行）。失败 None。"""
        with self._lk:
            if not self.alive():
                try:
                    self._spawn()
                except Exception:
                    self.n_fail += 1
                    return None
            self._n += 1
            tok = '__T%d__' % self._n
            pre = '' if raw else 'stty raw -echo 2>/dev/null; '
            line = '%s%s\nprintf "\\n"; echo %s\n' % (pre, cmd, tok)
            try:
                self._p.stdin.write(line.encode())
                self._p.stdin.flush()
            except Exception:
                self.n_fail += 1
                self.close()
                return None
            buf = []
            while True:
                try:
                    ln = self._q.get(timeout=to)
                except Exception:
                    self.n_fail += 1
                    self.close()
                    return None
                if ln is None:
                    self.n_fail += 1
                    self.close()
                    return None
                if ln.strip().decode('ascii', 'replace') == tok:
                    break
                buf.append(ln.rstrip(b'\r\n'))
            return b''.join(buf)

    def raw_lines(self, cmd, to=6.0):
        """执行一条命令，返回 [(line_bytes), ...]（已剥 \r\n）。失败 None。"""
        with self._lk:
            if not self.alive():
                try:
                    self._spawn()
                except Exception:
                    self.n_fail += 1
                    return None
            self._n += 1
            tok = '__T%d__' % self._n
            # ★ 不加 printf "\n"：每条 dd 后面自己带 echo，行数严格 = 命令数，
            #   多一个 printf 会让最后多出一行空行（实测 lines 17 != 16）。
            line = 'stty raw -echo 2>/dev/null; %s\necho %s\n' % (cmd, tok)
            try:
                self._p.stdin.write(line.encode())
                self._p.stdin.flush()
            except Exception:
                self.n_fail += 1
                self.close()
                return None
            out = []
            while True:
                try:
                    ln = self._q.get(timeout=to)
                except Exception:
                    self.n_fail += 1
                    self.close()
                    return None
                if ln is None:
                    self.n_fail += 1
                    self.close()
                    return None
                if ln.strip().decode('ascii', 'replace') == tok:
                    break
                out.append(ln.rstrip(b'\r\n'))
            return out

    def read_b64(self, pid, lo, nbytes, to=20.0):
        """读 [lo, lo+nbytes)，走 dd|base64。"""
        import base64
        pages = max(1, (nbytes + PAGE - 1) // PAGE)
        cmd = ('toybox dd if=/proc/%d/mem bs=%d skip=%d count=%d 2>/dev/null'
               ' | base64 -w0' % (int(pid), PAGE, int(lo) // PAGE, pages))
        b = self.raw(cmd, to=to)
        if not b:
            return None
        b = b.strip()
        try:
            d = base64.b64decode(b + b'=' * ((4 - len(b) % 4) % 4))
        except Exception:
            return None
        if len(d) != pages * PAGE:
            return None
        return d[:nbytes]


class BinRd(object):
    """常驻 adb shell，按字节数精确取二进制（不走 base64）。

    为什么比 ShellRd 快（2026-12-12 21:2x 实测，pid 21803）：
      * ShellRd 走 readline + base64：16 个 run / 144 KB = 66~78 ms（其中 base64
        编码与行切分占一半，PTY 上 base64 吞吐只有 2.3 MB/s）。
      * BinRd 走 stty raw + 定长读：并行 dd 落盘 + cat 直出 = 24~27 ms / 144 KB。
    协议：命令尾部紧跟 echo __T<n>__；先读满 nbytes，再扫 token 行收尾。
    """

    def __init__(self, adb=None, serial=None, root=True):
        import queue
        import threading
        self.adb = adb or MD.ADB
        self.serial = serial if serial is not None else MD.SERIAL
        # ★ 2026-12-14 17:0x（闪退第十二期）：会话改成 root。
        #   adb shell 落的是 uid=2000(shell)，而 /proc/<game>/mem 是
        #   -rw------- root root，exec 3</proc/PID/mem 直接 Permission denied，
        #   单 fd 通道根本立不起来（旧实现只能每条 dd 各开一次 fd，于是又回到
        #   「每帧几十次 open」）。实测（同一 adb 通道）：
        #     shell  : can not open /proc/6402/mem: Permission denied
        #     su 0 sh: OPEN=0，随后 dd 正常，且 fd 3 跨命令存活
        #   root=False 可退回旧行为（只读 /data/local/tmp 之类不需要 root 的活）。
        self.root = bool(root)
        self._lk = threading.Lock()
        self._n = 0
        self.n_fail = 0
        self._p = None
        self._q = None
        self._spawn()

    def _spawn(self):
        import queue
        import subprocess
        import threading
        cmd = [self.adb] + (['-s', self.serial] if self.serial else [])
        # su 0 sh：不重启 adbd，只让这条常驻 shell 以 root 跑（DEAD_ENDS 里
        # 「adb root 会重启 adbd」的风险不适用）。su 会再套一层 PTY，所以
        # raw_bin 的 CRLF->LF 还原依然是必需的。
        cmd += (['shell', 'su', '0', 'sh'] if self.root else ['shell'])
        self._p = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, bufsize=0)
        self._q = queue.Queue()

        def _rd():
            try:
                while True:
                    b = self._p.stdout.read(65536)
                    if not b:
                        break
                    self._q.put(b)
            except Exception:
                pass
            self._q.put(None)
        threading.Thread(target=_rd, daemon=True, name='dd-bin-rd').start()
        self.raw_bin(b'echo __BOOT__', 9, to=8.0)

    def alive(self):
        return self._p is not None and self._p.poll() is None

    def close(self):
        try:
            if self._p:
                self._p.kill()
        except Exception:
            pass
        self._p = None

    def raw_bin(self, cmd, nbytes, to=20.0):
        """执行 cmd，读满 nbytes 字节返回；失败 None。"""
        import time
        if isinstance(cmd, str):
            cmd = cmd.encode()
        with self._lk:
            if not self.alive():
                try:
                    self._spawn()
                except Exception:
                    self.n_fail += 1
                    return None
            self._n += 1
            tok = b'__T%d__' % self._n
            try:
                self._p.stdin.write(b'stty raw -echo 2>/dev/null; ' + cmd +
                                    b'\necho ' + tok + b'\n')
                self._p.stdin.flush()
            except Exception:
                self.n_fail += 1
                self.close()
                return None
            buf = bytearray()
            deadline = time.time() + to

            def _eff(bb):
                # 2026-12-12 21:37 真凶：adb shell 这条通道上 stty raw 不生效
                #   （设备侧 tty 报 not a tty，stty 静默失败），二进制流里每个 0x0a
                #   都被 onlcr 改写成 0x0d 0x0a。旧版按原始字节数凑满 nbytes 就把
                #   被撑长的流当数据用 —— 81920 B 的帧有约 1700 处 0x0a，解出来的
                #   指针全错位，于是 locate 一路 scene-bad、CD 读数也是脏的。
                #   实测（pid 21803 单页 4096 B）：裸读 CR=3 LF=5，经通道后 CR=8 LF=5
                #   故只有 onlcr 一种转换，CRLF->LF 可无损还原。
                return len(bb) - bb.count(b'\r\n')

            while _eff(buf) < nbytes:
                left = deadline - time.time()
                if left <= 0:
                    self.n_fail += 1
                    self.close()
                    return None
                try:
                    x = self._q.get(timeout=left)
                except Exception:
                    self.n_fail += 1
                    self.close()
                    return None
                if x is None:
                    self.n_fail += 1
                    self.close()
                    return None
                buf += x
            dec = bytes(buf).replace(b'\r\n', b'\n')
            payload = dec[:nbytes]
            rest = bytearray(dec[nbytes:])
            while tok not in rest:
                left = deadline - time.time()
                if left <= 0:
                    self.n_fail += 1
                    self.close()
                    return None
                try:
                    y = self._q.get(timeout=left)
                except Exception:
                    self.n_fail += 1
                    self.close()
                    return None
                if y is None:
                    self.n_fail += 1
                    self.close()
                    return None
                rest += y.replace(b'\r\n', b'\n')
            return payload


def _ddcmd(pid, lo, hi):
    return ('toybox dd if=/proc/%d/mem bs=%d skip=%d count=%d 2>/dev/null'
            % (int(pid), PAGE, lo // PAGE, max(1, (hi - lo) // PAGE)))


class DdReader(object):
    def __init__(self, pid=None, ttl=0.0, verbose=False, expand=False,
                 maps_ttl=8.0, gap=GAP_DEF):
        self._pid = int(pid) if pid else (MD.cur_pid() or 0)
        self.ttl = float(ttl)
        self.verbose = verbose
        self.expand = bool(expand)
        self.maps_ttl = float(maps_ttl)
        # 页合并间隙：相邻 run 的洞 <= gap 时并成一次 dd（多读几百 KB 换更少 dd）。
        # 实测（.tmp/_mg.py，expand=False，19 runs / 76 KB）：gap=0 -> 19 run/76 KB；
        #   64 KB -> 16 run/144 KB；512 KB -> 11 run/1360 KB；4 MB -> 7 run/9628 KB。
        # 取 64 KB 是性价比拐点；纯指针链调用方可以调大。
        self.gap = int(gap)
        self.calls = 0                 # adb 往返计数（性能自检用）
        self.dds = 0                   # dd 进程计数
        self.opens = 0                 # /proc/<pid>/mem open 次数（TP 判据，见 fp_scan.grep_fd）
        self.gated = 0                 # 被 live_guard 挡下的取数次数（主动不读，不是失败）
        self.bytes_read = 0
        self.last_errors = []
        self._cache = {}               # page_addr -> (ts, bytes)
        self._seg = (0.0, [])          # (ts, [(lo,hi)])
        self.t_last = 0.0              # 上一次 read 的耗时（ms）
        # 给「扫描型」调用方的块大小提示：cd_live.locate 按 64 KB 块遍历 140 MB
        # 会变成 2200 次 dd（~12 s）；4 MB/次只需 ~35 次（~3.5 s）。
        self.hint_chunk = 4 * 1048576
        self._sh = None                # 常驻 adb shell（懒建）
        self._fd_pid = 0               # 单 fd 通道当前指向的 pid（0=未开）
        self._fd_cur = 0               # fd 3 当前文件位置（字节，只增不减）
        self._fd_scope = 0             # >0 时 _fetch 结束不关 fd（一帧多轮复用）

    # ---------------------------------------------------------------- 基础
    def pid(self):
        return self._pid

    def set_pid(self, pid):
        self._pid = int(pid)
        self._cache.clear()
        self._seg = (0.0, [])
        return self._pid

    def set_ttl(self, ttl):
        self.ttl = float(ttl)

    def alive(self):
        return MD.alive(self._pid)

    def close(self):
        self._cache.clear()
        if self._sh:
            try:
                self._sh.close()
            except Exception:
                pass
        self._sh = None
        # ★ 2026-12-14 20:3x：shell 没了，fd3 也不在了 —— 状态必须归零，
        #   否则下一次 _fetch_fd 以为 fd 还在（_fd_pid==_pid）直接发 dd。
        self._fd_pid = 0
        self._fd_cur = 0

    def maps(self, force=False):
        """可读段表 [(lo, hi)]，按 lo 升序。maps_ttl 内复用。"""
        ts, segs = self._seg
        now = time.time()
        if segs and not force and (now - ts) < self.maps_ttl:
            return segs
        try:
            txt = MD.sh_text_su('cat /proc/%d/maps' % self._pid)
        except Exception:
            txt = ''
        out = []
        for ln in txt.splitlines():
            p = ln.split()
            if len(p) < 2:
                continue
            try:
                lo, hi = [int(x, 16) for x in p[0].split('-')]
            except Exception:
                continue
            if not p[1].startswith('r') or hi <= lo:
                continue
            out.append((lo, hi))
        out.sort()
        self._seg = (now, out)
        return out

    # ------------------------------------------------------------- run 规划
    def _plan(self, addrs, size):
        """地址集合 -> [(run_lo, run_hi)]，全部落在已映射段内。"""
        segs = self.maps()
        if not segs:
            # 没有 maps：退回逐页（极端兜底）
            runs, seen = [], set()
            for a in addrs:
                for off in range(0, size, PAGE):
                    p = ((int(a) + off) // PAGE) * PAGE
                    if p not in seen:
                        seen.add(p)
                        runs.append((p, p + PAGE))
            return sorted(runs)
        los = [s[0] for s in segs]
        bucket = {}
        for a in addrs:
            a = int(a)
            lo, hi = a, a + size
            i = bisect.bisect_right(los, lo) - 1
            if i < 0:
                i = 0
            while i < len(segs) and segs[i][0] < hi:
                s_lo, s_hi = segs[i]
                if s_hi > lo:
                    p0 = (max(lo, s_lo) // PAGE) * PAGE
                    p1 = ((min(hi, s_hi) - 1) // PAGE) * PAGE + PAGE
                    bucket.setdefault(i, set()).update(range(p0, p1, PAGE))
                i += 1
        runs = []
        for i, pages in bucket.items():
            s_lo, s_hi = segs[i]
            if self.expand and (s_hi - s_lo) <= EXPAND_MAX:
                ps = list(range((s_lo // PAGE) * PAGE, s_hi, PAGE))
            else:
                ps = sorted(pages)
            if not ps:
                continue
            s = prev = ps[0]
            for p in ps[1:]:
                if p == prev + PAGE:
                    prev = p
                    continue
                runs.append((s, prev + PAGE))
                s = prev = p
            runs.append((s, prev + PAGE))
        # 相邻 run 合并（洞 <= gap）；再按 MAXSPAN 切分
        # ★ 只允许在**同一个已映射段内**合并：跨段合并会把 dd 指向未映射空洞，
        #   内核返回 EIO 截断（v1 的短块就是这么来的）。
        out = []
        g = max(0, int(getattr(self, 'gap', 0)))
        cur = None
        for lo, hi in sorted(runs):
            if cur and lo - cur[1] <= g and self._same_seg(cur[0], hi):
                cur = (cur[0], hi)
            else:
                if cur:
                    out.append(cur)
                cur = (lo, hi)
        if cur:
            out.append(cur)
        fin = []
        for lo, hi in out:
            o = lo
            while o < hi:
                n = min(MAXSPAN, hi - o)
                fin.append((o, o + n))
                o += n
        fin.sort()
        return fin

    def _same_seg(self, lo, hi):
        """[lo, hi) 是否完整落在同一个可读段内。"""
        segs = self.maps()
        i = bisect.bisect_right([s[0] for s in segs], lo) - 1
        return i >= 0 and segs[i][0] <= lo and hi <= segs[i][1]

    # -------------------------------------------------------------- 取数据
    def _put(self, lo, b, ts):
        n = 0
        for i in range(0, len(b), PAGE):
            self._cache[lo + i] = (ts, b[i:i + PAGE])
            n += 1
        self.bytes_read += len(b)
        return n

    def _fresh(self, run, now):
        if self.ttl <= 0:
            return False
        lo, hi = run
        p = lo
        while p < hi:
            c = self._cache.get(p)
            if not c or (now - c[0]) > self.ttl:
                return False
            p += PAGE
        return True

    def _shell(self):
        if self._sh is None:
            try:
                self._sh = BinRd()
            except Exception:
                self._sh = False
        return self._sh or None

    # ---------------------------------------------------- 单 fd 内存通道
    def _fd_open(self, sh):
        if self._fd_pid:
            self._fd_close(sh)
        ok = sh.raw_bin('exec 3</proc/%d/mem; printf 1' % self._pid, 1, to=10.0)
        self.opens += 1
        if ok != b'1':
            self._fd_pid = 0
            self._fd_cur = 0
            return False
        self._fd_pid = self._pid
        self._fd_cur = 0
        return True

    def _fd_close(self, sh):
        if self._fd_pid and sh is not None:
            try:
                sh.raw_bin('exec 3<&-; printf 0', 1, to=5.0)
            except Exception:
                pass
        self._fd_pid = 0
        self._fd_cur = 0

    def fd_scope(self):
        """一帧内多次 read_i32 共用一个 fd（只 open 一次）。"""
        self._fd_scope += 1
        return self

    def fd_release(self):
        if self._fd_scope > 0:
            self._fd_scope -= 1
        if self._fd_scope == 0 and self._fd_pid:
            sh = self._shell()
            if sh is not None:
                self._fd_close(sh)

    def _addr_mapped(self, a):
        try:
            segs = self.maps()
        except Exception:
            return False
        i = bisect.bisect_right([s[0] for s in segs], a) - 1
        return i >= 0 and segs[i][0] <= a < segs[i][1]

    def _fetch_fd(self, sh, grp, now):
        """单 fd 通道：同一 fd 上按 lo 升序串行 dd（skip 是 SEEK_CUR）。

        ★ 2026-12-14 20:3x（闪退第十四期）：向后跳不再重开 fd。
          旧实现 grp[0][0] < _fd_cur 就 _fd_open，而 frame() 两轮读
          （轮1 地址低、轮2 值地址 0x4000xxxx 也低于布局？实测每帧重开）⇒ 每帧 ~2 次 open。
          现在用 toybox xxd -s (lo-1) -l 1 做**绝对 seek**（实测 -s 是 SEEK_SET，
          读完 1 字节后 fd 位置正好落在 lo），再 dd skip=0 从页首读。
          前提 lo-1 必须可读（xxd 真读到那 1 字节位置才前进）；不可读时在持久 shell
          里 exec 3</proc/PID/mem 重开兜底（极少见）。整局只 open 一次 fd。
        """
        if self._fd_pid != self._pid:
            if not self._fd_open(sh):
                return False
        tot = sum(hi - lo for lo, hi in grp)
        cur = self._fd_cur
        parts = []
        for lo, hi in grp:
            cnt = (hi - lo) // PAGE
            if lo >= cur:
                sk = (lo - cur) // PAGE
            elif lo > 0 and self._addr_mapped(lo - 1):
                parts.append('toybox xxd -s %d -l 1 <&3 >/dev/null 2>&1' % (lo - 1))
                sk = 0
            else:
                parts.append('exec 3</proc/%d/mem' % self._pid)
                self.opens += 1
                sk = lo // PAGE
            parts.append('toybox dd bs=%d skip=%d count=%d <&3 2>/dev/null'
                         % (PAGE, sk, cnt))
            cur = hi
        b = sh.raw_bin('; '.join(parts), tot, to=60.0)
        if b is None or len(b) != tot:
            self.last_errors.append('fd len %s != %d'
                                    % (None if b is None else len(b), tot))
            self._fd_close(sh)
            return False
        self._fd_cur = cur
        self.calls += 1
        self.dds += len(grp)
        o = 0
        for lo, hi in grp:
            n = hi - lo
            self._put(lo, b[o:o + n], now)
            o += n
        if self._fd_scope == 0:
            self._fd_close(sh)
        return True

    def _fetch(self, runs):
        """一次往返取回全部 run。

        ★ 2026-12-14 16:5x（闪退第十一期）：改走「单 fd、单次 open」通道。
          旧实现在一个 grp 里并排起 N 条 `toybox dd if=/proc/PID/mem`，
          **每条 dd 各 open 一次 /proc/PID/mem**。一帧 `live_fast.frame()`
          两轮读、每轮几十个分散 run ⇒ 每帧几十次 open，10 Hz 就是几百次/秒，
          这正是「日常采集.cmd 一开就崩」的机制（DEAD_ENDS AV 节：对局内
          300 opens 1.25 s 死；桌面态 600 opens 2 分钟活）。
          实测（.tmp/_hzo.py pid=6402，10 Hz × 300 s = 2384 拍）：每拍只 open 1 次
          + 少量 dd 完全存活。.tmp/_fd4.py 证明同一 fd 上 dd 的 skip 是
          SEEK_CUR（相对当前位置）⇒ 按 lo 升序用 delta skip 串行 dd 即可。

        2026-12-12 21:2x 定稿（pid 21803，实测）：
          * 旧 ShellRd（串行 dd|base64 按行切）16 run / 144 KB = 66~78 ms；
          * 新 BinRd（并行 dd 落盘 + cat 直出定长读）16 run / 144 KB = **24~27 ms**；
          * 再往外绕一层 exec-out 反而慢（88~96 ms，每次 fork 握手）。
        所以：全部 run 合成一条命令 -> 一条 cat -> 读满 sum(exp) 字节。
        某个 dd 失败会让 cat 变短 -> 长度不符 -> 逐段 exec-out 兜底重取（绝不按偏移硬切）。
        """
        now = time.time()
        need = [r for r in runs if not self._fresh(r, now)]
        if not need:
            return
        # ★★ 2026-12-14 18:3x（闪退第十三期）：DdReader 是所有读取的公共出口，
        #   这里漏一道闸，上层再怎么限速都能被一次「按段聚合」放大成灾难：
        #   _plan 会把同一段里的地址合成一个 run，而 run 的长度上限是 MAXSPAN=8 MB，
        #   一帧几十个地址跨十几个段就是几十 MB —— 10 Hz 下 300 MB/s。
        #   判据分两档（见 live_guard）：>1 MB 算 scan，否则算 tick。
        _mb = sum(hi - lo for lo, hi in need) / 1048576.0
        _kind = "scan" if _mb > 1.0 else "tick"
        try:
            import live_guard as _LGd
            _okd, _whyd = _LGd.may_read(self._pid, _mb, _kind, count=False)
            if not _okd:
                self.last_errors.append('guard: %s' % _whyd)
                self.gated += 1
                return
        except Exception:
            _LGd = None
        need.sort()
        sh = self._shell()
        if sh is not None and self._fetch_fd(sh, need, now):
            if _LGd is not None:
                try:
                    _LGd.note_read(self._pid, _mb, 1, _kind)
                except Exception:
                    pass
            return
        i = 0
        while i < len(need):
            grp = need[i:i + BATCH_MAX]
            exp = [hi - lo for lo, hi in grp]
            tot = sum(exp)
            sh = self._shell()
            if sh is not None:
                self._tmpn = getattr(self, '_tmpn', 0) + 1
                tag = 'n%d' % self._tmpn
                parts = []
                paths = []
                for k, (lo, hi) in enumerate(grp):
                    p = '/data/local/tmp/_%s%d' % (tag, k)
                    paths.append(p)
                    parts.append('toybox dd if=/proc/%d/mem bs=%d skip=%d count=%d '
                                 'of=%s </dev/null 2>/dev/null'
                                 % (self._pid, PAGE, lo // PAGE, (hi - lo) // PAGE, p))
                cmd = ' & '.join(parts) + ' & wait; cat ' + ' '.join(paths)
                b = sh.raw_bin(cmd, tot, to=60.0)
                self.calls += 1
                self.dds += len(grp)
                if b is not None and len(b) == tot:
                    o = 0
                    for (lo, hi), n in zip(grp, exp):
                        self._put(lo, b[o:o + n], now)
                        o += n
                    i += len(grp)
                    continue
                self.last_errors.append('bin len %s != %d'
                                        % (None if b is None else len(b), tot))
            # 兜底：逐段 exec-out（慢但绝不混淆）
            for lo, hi in grp:
                self.calls += 1
                self.dds += 1
                b2 = MD.sh_bytes_raw(_ddcmd(self._pid, lo, hi), to=120)
                if b2:
                    self._put(lo, b2, now)
                else:
                    self.last_errors.append('dd fail @%#x+%d' % (lo, hi - lo))
            i += len(grp)

    def _at(self, a, size):
        """从页缓存里拼出 [a, a+size) 的字节；★ 允许跨页（4 字节字段骑页边界）。"""
        a = int(a)
        if a % PAGE + size <= PAGE:
            c = self._cache.get((a // PAGE) * PAGE)
            if not c:
                return None
            return c[1][a % PAGE:a % PAGE + size]
        out = bytearray()
        p = a
        while p < a + size:
            pg = (p // PAGE) * PAGE
            c = self._cache.get(pg)
            if not c:
                return None
            st = p - pg
            n = min(a + size - p, len(c[1]) - st)
            if n <= 0:
                return None
            out += c[1][st:st + n]
            p += n
        return bytes(out[:size])

    def _extract(self, addrs, size, fmt):
        t0 = time.time()
        runs = self._plan(addrs, size)
        self._fetch(runs)
        vals = []
        miss = []
        for a in addrs:
            b = self._at(a, size)
            if b is None:
                miss.append(a)
                continue
            vals.append(struct.unpack(fmt, b)[0])
        if miss:
            raise RuntimeError('DdReader: %d/%d 个地址取不到（首个 %#x），'
                               '进程可能已退出' % (len(miss), len(addrs), miss[0]))
        self.t_last = (time.time() - t0) * 1000.0
        return vals

    # ------------------------------------------------------- nrtread 兼容 API
    def read_i32(self, addrs):
        return self._extract(list(addrs), 4, '<i')

    def read_u32(self, addrs):
        return self._extract(list(addrs), 4, '<I')

    def read_f32(self, addrs):
        return self._extract(list(addrs), 4, '<f')

    def read_i64(self, addrs):
        return self._extract(list(addrs), 8, '<q')

    def read_u64(self, addrs):
        return self._extract(list(addrs), 8, '<Q')

    def block(self, addr, length):
        addr = int(addr)
        length = int(length)
        runs = self._plan([addr], length)
        self._fetch(runs)
        out = bytearray()
        p = addr
        end = addr + length
        while p < end:
            b = self._at(p, min(end - p, PAGE))
            if b is None:
                break
            out += b
            p += len(b)
        return bytes(out)

    def block_bin(self, addr, length):
        b = self.block(addr, length)
        if len(b) != int(length):
            raise RuntimeError('DdReader.block_bin %#x+%d -> %d B'
                               % (addr, length, len(b)))
        return b

    def read_block(self, addr, length, chunk=None):
        b = self.block(addr, length)
        return b + bytes([255]) * (int(length) - len(b)),             (0 if len(b) == int(length) else 1)

    def read_block_strict(self, addr, length, chunk=None):
        b = self.block(addr, length)
        if len(b) != int(length):
            raise RuntimeError('DdReader.read_block_strict %#x+%d -> %d B'
                               % (addr, length, len(b)))
        return b


_ONE = {}


def open_reader(key='default', **kw):
    """与 nrtread.open_reader 同名的单例入口。"""
    r = _ONE.get(key)
    if r is None:
        if 'pid' not in kw:
            p = MD.cur_pid()
            if p:
                kw['pid'] = p
        r = DdReader(**kw)
        _ONE[key] = r
    return r


def reset_reader(key='default'):
    r = _ONE.pop(key, None)
    if r is not None:
        try:
            r.close()
        except Exception:
            pass


if __name__ == '__main__':
    rd = open_reader()
    print('pid', rd.pid(), 'alive', rd.alive(), 'maps', len(rd.maps()))
    segs = rd.maps()
    a = segs[0][0] if segs else 0x12c00000
    t0 = time.time()
    b = rd.block(a, 64)
    print('block@%#x -> %d B  %.0f ms' % (a, len(b), (time.time() - t0) * 1000))
    print('  ', b[:32].hex())
    t0 = time.time()
    v = rd.read_i32([a + 8, a + 12, a + 16, a + 20])
    print('read_i32 4 个标量 ->', [hex(x & 0xFFFFFFFF) for x in v],
          '%.0f ms' % ((time.time() - t0) * 1000))
    # 分散地址压测：在最大 r 段里撒 60 个地址
    big = max(segs, key=lambda s: s[1] - s[0]) if segs else (a, a + 65536)
    span = min(big[1] - big[0] - 64, 4 * 1048576)
    addrs = [big[0] + 4096 + i * max(4096, span // 60) for i in range(60)]
    rd._cache.clear()
    t0 = time.time()
    rd.read_i32(addrs)
    dt = (time.time() - t0) * 1000
    print('read_i32 60 个分散地址 -> %.1f ms  calls=%d dds=%d'
          % (dt, rd.calls, rd.dds))
    print('calls', rd.calls, 'bytes', rd.bytes_read, 'err', rd.last_errors[:3])
