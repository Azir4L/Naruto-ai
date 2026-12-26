#!/usr/bin/env python
"""
nrtread.py —— 设备侧常驻读取服务（nrtread --tcp 9703）的 PC 客户端

为什么要有它：
    `nrthunt --watch --rounds 1` 每次要 fork + `adb shell su -c`，往返 ~400 ms，
    状态读取卡在 2.4 Hz。nrtread 是常驻进程，单次读 4 个地址实测 **0.51 ms**（1950 Hz），
    足够 30 Hz 决策循环。

协议（一行一条）：
    R <addr>,<addr>,...   → "OK 0x...,0x..."   按 int32
    F <addr>,...          → "OK <f>,<f>"       按 float32
    W <addr>,<len>        → "OK <hexbytes>"
    P                     → "OK <pid>"
    S <pid>               → 换目标进程
    Q                     → 退出

用法：
    from nrtread import Reader
    r = Reader()                     # 自动连 127.0.0.1:9703
    cur, mx = r.read_i32([a1, a2])
"""
import socket

HOST = "127.0.0.1"
PORT = 9703
MAXBIN = 256 * 1024

# 设备侧 nrtread 的 accept 循环是串行的：`serve(c); close(c);` —— 同一时刻只服务
# 一条连接。所以进程内必须共用同一个 Reader，否则第二个实例会卡在 accept 队列里
# 干等到 socket 超时（实测报 TimeoutError: timed out）。
#
# ★ 2026-11-16：加 `key` 形参（默认 "default"）。朋友的 `addr_live.py` 会
#   `NR.open_reader("item", timeout=2.0)` 给道具后台线程开**第二条**连接 —— 主循环
#   和道具线程共用一条 socket 时，任一方卡住会让另一方等锁 2 秒，累积成「跑一段
#   就冻住」。默认 key 的行为与本文件旧版逐位一致，不给 key 就是共享单例。
_SHARED = {"reader": None}
_BYKEY = {}

# ★ 2026-11-16：设备侧 nrtread 是**阻塞式串行 accept**（我们这版 .c 还是旧版，
#   本机没有编译器改成 fork 版）。所以「开第二条连接」不能靠同一个端口排队 ——
#   必须跑第二个 nrtread 进程、换一个端口。key → port 映射如下：
#       default → 9703     （主循环：坐标 / 血量 / 奥义点 / CD）
#       item    → 9704     （道具后台线程：通灵 / 秘卷 / 陷阱框）
#   对应设备侧命令：nrtread --tcp 9704 --pid <pid>，再 adb forward tcp:9704 tcp:9704
_KEY_PORT = {"default": 9703, "item": 9704, "carve": 9705}


# ★ code-audit N3（2026-11-16）：设备侧毒值。device/nrtread.c:74 `v = 0x7BADBAD`、
#   :93 `v = -12345.0f` —— 它们是「这条读失败」的标记，不是数据。Python 侧必须
#   显式识别，否则会被下游当成合法血量/坐标（全项目最深的静默失效）。
TOXIC_I32 = 0x7BADBAD        # 129686445（审计报告误写 207477933）
TOXIC_F32 = -12345.0

# 本次进程内命中的毒值条数（只增不减；探针/断言用）
_TOXIC = {"n": 0, "loud": True}


def toxic_hits():
    return _TOXIC["n"]


def _note_toxic(what, n=1):
    _TOXIC["n"] += n
    if _TOXIC["loud"]:
        print("[nrtread] ⚠ 读到设备毒值 %s ×%d（累计 %d）—— 该地址读失败，"
              "不是数据" % (what, n, _TOXIC["n"]), flush=True)


def key_port(key):
    """key 对应的本地端口。

    ★ code-audit N3（2026-11-16）：旧版是 `_KEY_PORT.get(key or "default", PORT)`，
      未登记的 key **静默落到 9703**。后果：调用方以为连上了自己的分流口
      （如 "item" → 9704），实际连的是主循环端口；若那个 daemon 没起，
      ConnectionRefused 会被上层吞掉，表现成「道具/CD 一直读不到」。
      现在未登记 key 直接抛 KeyError —— 打错字立刻炸，而不是静默走错端口。
    """
    k = key or "default"
    if k not in _KEY_PORT:
        raise KeyError("nrtread: 未登记的 reader key %r（已知：%s）。"
                       "要加分流口请同时改 _KEY_PORT 和设备侧 "
                       "`nrtread --tcp <port>` + `adb forward`"
                       % (k, ", ".join(sorted(_KEY_PORT))))
    return _KEY_PORT[k]


def open_reader(key="default", **kw):
    """进程内共享 Reader（新代码一律用这个，不要直接 Reader()）。

    key 用于分流出独立连接（"default" / "item" / ...）；同一 key 复用同一实例。
    每个 key 走各自端口（见 `_KEY_PORT`），因此不会在设备侧串行 accept 上互堵。
    """
    if "port" not in kw:
        kw["port"] = key_port(key)
    if key in (None, "", "default"):
        r = _SHARED["reader"]
        if r is None:
            r = Reader(**kw)
            _SHARED["reader"] = r
        return r
    r = _BYKEY.get(key)
    if r is None:
        r = Reader(**kw)
        _BYKEY[key] = r
    return r


def reset_reader(key="default"):
    """连接异常时丢弃共享实例，下次 open_reader() 自动重建"""
    if key in (None, "", "default"):
        r = _SHARED["reader"]
        _SHARED["reader"] = None
    else:
        r = _BYKEY.pop(key, None)
    if r is not None:
        try:
            r.close()
        except Exception:
            pass


class Reader:
    """常驻读取客户端。

    ⚠ 超时与重连（2026-11-03 修）：
      `create_connection(timeout=5.0)` 会把**整条连接**设成 5 秒超时。20 Hz 高频轮询
      叠加 `block_bin` 大块读时，一旦某次超过 5 秒，socket 就进入「timed out」死状态，
      之后每次读都抛 `OSError('cannot read from timed out object')` / `WinError 10053`，
      而且**不会自己恢复** —— 面板上表现为坐标/奥义点永久 None。
      修法：超时放宽到 20 秒，且任一读写失败时自动重连一次再重试。
    """

    def __init__(self, host=HOST, port=PORT, timeout=20.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.s = None
        self.f = None
        # N4：最近一次被重试吞掉的首次失败原因（None = 没失败过 / 已恢复）
        self.last_retry_error = None
        # N2：最近一次 read_block 的失败细节（最多 3 条）
        self.last_block_errors = []
        self._connect()

    def _connect(self):
        for o in (self.f, self.s):
            try:
                if o is not None:
                    o.close()
            except Exception:
                pass
        self.s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.s.settimeout(self.timeout)
        self.f = self.s.makefile("rwb")

    # ---------------------------------------------------------------- 底层

    def _cmd(self, line):
        return self._retry(self._cmd_once, line)

    def _cmd_once(self, line):
        self.f.write((line + "\n").encode())
        self.f.flush()
        rep = self.f.readline().decode(errors="replace").strip()
        if not rep.startswith("OK"):
            raise RuntimeError("nrtread: %s -> %s" % (line[:40], rep))
        return rep[3:]

    def _retry(self, fn, *a, **kw):
        """失败后重连一次再试。

        ★ code-audit N4（2026-11-16）：旧版把首次失败原因整个丢掉 —— 重连后
          如果成功了，调用方永远不知道刚才失败过（现场「偶发读失败」查不出来）；
          如果重连后还失败，报的也只是第二次的错，第一次的真因（比如设备侧
          "ERR args"）彻底消失。现在：
            · 首次失败原因保留在 self.last_retry_error；
            · 重试成功但首次是「非连接类」错误时打一行 WARN（连接类抖动太常见，
              静默按原样处理，避免 20 Hz 刷屏）；
            · 重试也失败 → 抛出带首次原因的链式异常（raise ... from e1）。
        """
        try:
            return fn(*a, **kw)
        except (OSError, RuntimeError, ValueError) as e1:
            self.last_retry_error = "%s: %s" % (type(e1).__name__, e1)
            try:
                self._connect()          # 死连接 → 重连一次再试
            except Exception as e2:
                raise RuntimeError(
                    "nrtread: %s 失败（%s），重连也失败（%s: %s）"
                    % (getattr(fn, "__name__", fn), self.last_retry_error,
                       type(e2).__name__, e2)) from e1
            try:
                r = fn(*a, **kw)
            except Exception as e3:
                raise RuntimeError(
                    "nrtread: %s 重试仍失败；首次原因 %s；本次 %s: %s"
                    % (getattr(fn, "__name__", fn), self.last_retry_error,
                       type(e3).__name__, e3)) from e1
            if not isinstance(e1, OSError):
                print("[nrtread] ⚠ %s 首次失败（%s）后重连成功，已继续"
                      % (getattr(fn, "__name__", fn), self.last_retry_error),
                      flush=True)
            return r

    def pid(self):
        return int(self._cmd("P"))

    def set_pid(self, pid):
        return int(self._cmd("S %d" % int(pid)))

    # ---------------------------------------------------------------- 读

    def read_i32(self, addrs):
        """按 int32 读一批地址，返回 Python int 列表（已做符号位还原）。

        ★ N1：改走 _read_many，短返回不再静默。
        """
        def _parse(rep):
            o = []
            for tok in rep.split(","):
                v = int(tok, 16) & 0xFFFFFFFF
                o.append(v - (1 << 32) if v > (1 << 31) else v)
            return o
        return self._read_many("R", addrs, _parse)

    # ★ code-audit N1（2026-11-16）：设备侧 device/nrtread.c:36 `#define MAXA 512`，
    #   do_read_int / do_read_float 的循环条件都是 `p && n < MAXA` —— **超出 512 个
    #   地址会被静默截断**，回一行不足数的结果。read_i32 早已按 200 分批，
    #   read_u32 / read_f32 却没有 ⇒ 调用方（如 orb_opp_scan.py 整表读）拿到的
    #   列表比请求短，再 zip 就整体错位，值全串到别人身上。
    #   现在三者共用 _read_many：分批 + 对不上就抛（不再静默返回短列表）。
    BATCH = 200

    def _read_many(self, cmd, addrs, parse):
        if not addrs:
            return []
        out = []
        bs = self.BATCH
        for i in range(0, len(addrs), bs):
            part = addrs[i:i + bs]
            rep = self._cmd(cmd + " " + ",".join("0x%x" % int(a) for a in part))
            vals = parse(rep)
            # A1：把设备毒值显式计数（不改返回值 —— 运输层保持兼容，
            # 过滤在 addr_live 的 q64/i32/f64 里做，那里才知道语义）。
            nt = 0
            if cmd.strip() == "R":
                nt = sum(1 for x in vals if x == TOXIC_I32 or x == -TOXIC_I32)
            elif cmd.strip() == "F":
                nt = sum(1 for x in vals if x == TOXIC_F32)
            if nt:
                _note_toxic(cmd.strip(), nt)
            if len(vals) != len(part):
                # 设备侧 MAXA 截断 或 解析异常 —— 静默短返回会让下游 zip 错位
                raise RuntimeError(
                    "nrtread: 批量读返回 %d / 请求 %d（命令 %s，批上限 %d；"
                    "设备侧 MAXA 截断？）"
                    % (len(vals), len(part), cmd.strip(), bs))
            out.extend(vals)
        return out

    def read_u32(self, addrs):
        """按 u32 读一批地址。分批（N1），短返回抛 RuntimeError。"""
        return self._read_many(
            "R", addrs,
            lambda rep: [int(t, 16) & 0xFFFFFFFF for t in rep.split(",")])

    def read_f32(self, addrs):
        """按 f32 读一批地址。分批（N1），短返回抛 RuntimeError。"""
        return self._read_many("F", addrs, lambda rep: [float(t) for t in rep.split(",")])

    def block(self, addr, length):
        rep = self._cmd("W 0x%x,%d" % (addr, length))
        return bytes.fromhex(rep)

    def block_bin(self, addr, length):
        """二进制块读（设备侧 B 命令）：一次最多 256 KB，比 block() 快一个数量级。

        ⚠ **小长度（<= 4 KB）几乎总是比 read_f32 慢**：实测 12 B / 64 B / 4 KB 都是
        ~44 ms（被一次 TCP 往返 + Nagle 拖住），256 KB 才 3.6 ms。所以：
          - 几个标量 → read_f32 / read_i32（0.5 ms）
          - 整段扫描 → block_bin(256 KB)（68 MB/s）
        2026-11-04 面板「pos timed out」的第二个原因就是这里读了 12 字节。
        另外**未映射页会让设备侧 vm_read 直接返回 0**，客户端抛 RuntimeError，
        重连一次即可 —— 但别在 20 Hz 循环里频繁触发。
        """
        return self._retry(self._block_bin_once, addr, length)

    def _block_bin_once(self, addr, length):
        """二进制块读（设备侧 B 命令）：一次最多 256 KB，比 block() 快一个数量级。

        ★ code-audit N5（2026-11-16）：旧版这里有两处毛病 ——
          (a) 长度校验写了两遍（第一遍之后夹着一个位置错误的裸字符串，
              它不是 docstring，只是在函数体里求值后丢掉的常量）；
          (b) 由于 (a)，真正的说明文字没被当成 docstring，help() 看不到。
          现在合并成一条校验 + 一条真 docstring。
        """
        if length <= 0 or length > MAXBIN:
            raise ValueError("block_bin: length %d 越界（1..%d）"
                             % (length, MAXBIN))
        self.f.write(("B 0x%x,%d\n" % (addr, length)).encode())
        self.f.flush()
        hdr = self.f.read(4)
        if len(hdr) != 4:
            raise RuntimeError("nrtread: B short header")
        # ★★★ 2026-11-16：设备侧 `len > MAXB` 时回的是 ASCII "ERR args\n"
        # 而不是 4 字节长度头。若直接 struct 解释，"ERR " → 542265925
        # （≈0.5 GB），随后 f.read(n) 永远等 → 整条连接挂死，被 _retry
        # 重连掩盖成一次「超时」，之后所有读都失败。
        # 实测见 .tmp/t_bin_edge.py 的 E4：
        #     hdr=b'ERR ' → 542265925 (~0.5 GB)，残余 b'args\n'
        # 长度超限是可预期的调用方错误，读干净尾巴 + 抛 ValueError（不重连）。
        if hdr[:3] == b"ERR":
            tail = b""
            try:
                self.f.settimeout(1.0)
            except Exception:
                pass
            try:
                while len(tail) < 16 and not tail.endswith(b"\n"):
                    c = self.f.read(1)
                    if not c:
                        break
                    tail += c
            except Exception:
                pass
            raise ValueError("nrtread: B 0x%x,%d -> 设备拒绝（ERR %s），"
                             "单块上限 %d 字节"
                             % (addr, length,
                                tail.decode("latin-1").strip(), MAXBIN))
        n = hdr[0] | (hdr[1] << 8) | (hdr[2] << 16) | (hdr[3] << 24)
        if n > MAXBIN:
            raise RuntimeError("nrtread: B 0x%x,%d -> 头异常 n=%d（>上限 %d）"
                               % (addr, length, n, MAXBIN))
        if n == 0:
            raise RuntimeError("nrtread: B 0x%x,%d -> unreadable" % (addr, length))
        out = self.f.read(n)
        if len(out) != n:
            raise RuntimeError("nrtread: B short body %d/%d" % (len(out), n))
        return out

    def read_block(self, addr, length, chunk=None):
        """按 block_bin 分块把 [addr, addr+length) 全读出来，读不到的块填 0xFF。

        返回 (bytes, bad)。**bad 是判定「这块数据可信吗」的唯一信号** ——
        ★ code-audit N2（2026-11-16）：全项目 129 处调用里大量丢弃 bad，
          于是「读失败被填了 0xFF」和「内存里真的是 0xFF」不可区分。
          规则（新代码请照此写）：
            · bad == 0        → 数据完整可信
            · bad >  0        → 只有 bad 覆盖的区间是 0xFF 占位，其余可信
            · bad == 块数     → 整段都没读出来，**必须当读取失败处理**
          需要「要么全对要么失败」的调用方请用 read_block_strict()。
        """
        chunk = min(chunk or MAXBIN, MAXBIN)
        buf = bytearray(length)
        bad = 0
        errs = []
        for off in range(0, length, chunk):
            n = min(chunk, length - off)
            try:
                buf[off:off + n] = self.block_bin(addr + off, n)
            except Exception as e:
                bad += 1
                if len(errs) < 3:
                    errs.append("%s: %s" % (type(e).__name__, e))
                buf[off:off + n] = bytes([255]) * n
        self.last_block_errors = errs
        return bytes(buf), bad

    def read_block_strict(self, addr, length, chunk=None):
        """read_block 的 fail-loud 版本：任一块失败就抛，不返回 0xFF 填充。

        ★ N2：给「宁可失败也不能拿假数据」的调用方（面板、判定、写盘）用。
        """
        data, bad = self.read_block(addr, length, chunk)
        if bad:
            raise RuntimeError(
                "nrtread: read_block 0x%x+%d 有 %d 块读取失败（%s）"
                % (addr, length, bad,
                   "; ".join(getattr(self, "last_block_errors", []) or ["无细节"])))
        return data

    def close(self):
        try:
            self._cmd("Q")
        except Exception:
            pass
        try:
            self.f.close()
            self.s.close()
        except Exception:
            pass


def main():
    import argparse
    import time
    ap = argparse.ArgumentParser()
    ap.add_argument("--addrs", default="")
    ap.add_argument("--bench", type=int, default=0)
    args = ap.parse_args()
    r = Reader()
    print("pid", r.pid())
    addrs = [int(x, 0) for x in args.addrs.split(",") if x.strip()]
    if addrs:
        print("i32", r.read_i32(addrs))
    if args.bench:
        a = addrs or [0x7893f0472018, 0x7893f0472020]
        t0 = time.time()
        for _ in range(args.bench):
            r.read_i32(a)
        dt = time.time() - t0
        print("%d reads %.2fs -> %.0f Hz, %.2f ms/read"
              % (args.bench, dt, args.bench / dt, dt / args.bench * 1000))
    r.close()


if __name__ == "__main__":
    main()
