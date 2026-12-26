# -*- coding: utf-8 -*-
"""用设备侧 `toybox dd if=/proc/PID/mem` 读内存，替代 nrtread 的 process_vm_readv。

为什么：实测 `_klass_probe.grab()` 用 nrtread 的 read_block 读了 89 个分散小段
（187.5 MB / 10 s）后 17 秒，游戏以 `SIGSEGV fault addr 0x4000206a5b80`
（libzyte.so 内部，腾讯 TP）自杀；而 `_dbg_readload.py` 用 toybox dd 从单个
384 MB 段顺序读 6×64 MB 完全安全。差别不在「读了多少」，在「用什么系统调用、
访问了多少个不同地址区域」—— process_vm_readv 被 TP 盯上了。

所以本模块只用 dd（走 mmap+read /proc/pid/mem），并且：
  * 单次 dd 上限 8 MB，块间 sleep 0.05 s；
  * 遇到读失败（进程死/地址无效）返回 None；
  * 提供 alive() 供调用方随时止损。
"""
import os
import subprocess
import time

ADB = os.environ.get("LD_ADB") or __import__("adb_path").find_adb()
PKG = "com.tencent.KiHan"
MAX_CHUNK = 8 * 1048576

# ★ 2026-11-13：多设备下的静默失效（第 8 个）。
#   只写 `[ADB, "shell", c]` 时，一旦 `adb devices` 里出现第二台设备
#   （本轮插了真机 3B166200JRE00000），adb 直接报
#   "more than one device/emulator" 并退出，stdout 为空 →
#   sh_bytes 返回 b""、cur_pid() 返回 None、read() 返回 None。
#   表现是「坐标不动了 / 血量表读不出来」，而日志里只有一整片 None，
#   看不出是 adb 在挑设备。修法：显式钉 -s，SERIAL 可用 LD_SERIAL 覆盖。
SERIAL = os.environ.get("LD_SERIAL") or __import__("adb_path").find_serial()


def _adb(args):
    return [ADB, "-s", SERIAL] + list(args)


def sh_bytes(c, to=120):
    r = subprocess.run(_adb(["shell", c]), capture_output=True, timeout=to)
    return r.stdout or b""


def sh_bytes_raw(c, to=120):
    """二进制安全读取：必须用 `exec-out`。

    ★ 2026-11-11 决定性发现：`adb shell` 会给 stdout 做 PTY 行尾转换
      （每个 0x0a 变成 0x0d 0x0a）。实测读 16 KB 时插入了 323 个 0x0d，
      于是所有后续字节错位 —— 这正是「klass 只在单次 0x20 读取时对得上、
      整段扫描永远 0 命中」的真因（读到 0x76523275616000 这种左移 8 位的值
      是因为 klass 的最后一字节 0x60 之后被塞进了 0x0d 0x0a）。
      `adb exec-out` 不做这层转换，长度与内容均正确。
    """
    r = subprocess.run(_adb(["exec-out", c]), capture_output=True, timeout=to)
    return r.stdout or b""


def sh_text(c, to=120):
    return sh_bytes(c, to).decode("utf-8", "replace")


# ===== 2026-12-08：无 root 通道（su 0）=====
# 背景：relocate.cmd 原来第一步 adb root。实测崩溃栈全在第三方
# （libhoudini / libzyte / libtersafe），但 adb root 会重启 adbd、并让整个
# 会话以 root 身份跑扫描 —— 属于「可以不要就别要」的高风险动作。
# 设备侧本来就有 su（/system/bin/su），普通 shell 走 su 0 即可读 /proc/PID/*。
#
# ★ 关键坑（2026-12-08 实测，决定性）：su 内部套了一层 PTY，
#   任何经 su 的 stdout 都会把 0x0a 变成 0x0d 0x0a。
#   实测：造一个含 8 个 0x0a 的 2048 字节文件，
#     exec-out cat          -> 2048 B 与原文完全相等
#     exec-out su 0 cat     -> 2056 B，多出 8 个 0x0d，字节错位
#     exec-out su -c cat    -> 2056 B，同上
#   exec-out 只解决 adb 自己那层 PTY，解决不了 su 那层。
#   所以二进制读必须走「su 侧直接落到文件 + 普通 cat 取回」：
#     su 0 toybox dd if=/proc/PID/mem ... of=/data/local/tmp/_md_su_PID.bin
#     exec-out cat /data/local/tmp/_md_su_PID.bin     <- 不经 su，干净
#   实测 8 MB：dd 0.12 s + cat 0.20 s 约 0.32 s，与原来 root 直读的 0.31 s 等速，
#   长度精确 8,388,608（dd 的 of= 默认截断，复用同一路径不会残留上一轮尾字节）。
#
# ★ 另一个坑：su -c 接多词命令不可靠 —— 实测 su -c "toybox dd ..."
#   被 su 当成 Unknown id: dd（只回 16 字节）。**多词命令一律写成
#   su 0 <cmd> <arg...>（不加引号、不用 -c）**。

SU_TMP = "/data/local/tmp/_md_su_%d.bin"
_ROOT = None          # None=未探测, True=adb 已是 root
_USE_SU = None        # None=未探测, True/False


def is_root(to=15):
    """adb 自身是否已是 root（缓存）。root 时走原来的快路径，不碰 su。"""
    global _ROOT
    if _ROOT is None:
        try:
            _ROOT = "uid=0" in sh_text("id", to=to)
        except Exception:
            _ROOT = False
    return _ROOT


def su_available(to=15):
    """su 0 是否可用（缓存）。"""
    global _USE_SU
    if _USE_SU is None:
        try:
            r = subprocess.run(_adb(["exec-out", "su", "0", "id"]),
                               capture_output=True, timeout=to)
            _USE_SU = b"uid=0" in (r.stdout or b"")
        except Exception:
            _USE_SU = False
    return _USE_SU


def reset_su_state():
    """pid 变更 / 重新 root 后调一次，让下一次读取重新判定通道。"""
    global _ROOT, _USE_SU
    _ROOT = None
    _USE_SU = None


def sh_text_su(c, to=120):
    """读文本（/proc/PID/maps 之类）的 su 版本。

    文本里被 su 插进来的 \\r 只落在行尾，调用方 splitlines()+strip() 不受影响。
    """
    if is_root():
        return sh_text(c, to)
    if not su_available():
        return sh_text(c, to)
    r = subprocess.run(_adb(["exec-out", "su", "0"] + c.split()),
                       capture_output=True, timeout=to)
    return (r.stdout or b"").decode("utf-8", "replace")


def _dd_addr(addr, n, page=4096):
    """把 [addr, addr+n) 换算成 toybox dd 的 skip / count / 页内偏移。"""
    skip = addr // page
    pre = addr % page
    cnt = (n + pre + page - 1) // page
    return skip, pre, cnt, page


def _chunk_direct(pid, addr, n, to=90):
    skip, pre, cnt, page = _dd_addr(addr, n)
    cmd = ("toybox dd if=/proc/%d/mem bs=%d skip=%d count=%d 2>/dev/null"
           % (pid, page, skip, cnt))
    return sh_bytes_raw(cmd, to=to), pre


def _chunk_su(pid, addr, n, to=90):
    """无 root 版：su 落文件 + 普通 cat 取回（二进制安全）。"""
    skip, pre, cnt, page = _dd_addr(addr, n)
    tmp = SU_TMP % int(pid)
    subprocess.run(_adb(["exec-out", "su", "0", "toybox", "dd",
                         "if=/proc/%d/mem" % int(pid), "of=" + tmp,
                         "bs=%d" % page, "skip=%d" % skip,
                         "count=%d" % cnt]),
                   capture_output=True, timeout=to)
    return sh_bytes_raw("cat " + tmp, to=to), pre


def cur_pid():
    s = sh_text("pidof " + PKG).strip()
    return int(s.split()[0]) if s else None


def alive(pid):
    """pid 是否仍存活。

    ★ 2026-11-11 修：以前直接 `cur_pid() == pid`，而 `relaunch.pid()`
      返回的是 **str**（`"1912"`），`cur_pid()` 返回 int →
      `alive()` 恒为 False，把「游戏好好的」误报成「已被 TP 杀掉」，
      进而误导了多轮「扫描会杀进程」的结论。
    """
    try:
        return cur_pid() == int(pid)
    except Exception:
        return False


def read(pid, addr, ln, gap=0.05, retry=1):
    """从 /proc/pid/mem 读 [addr, addr+ln)。返回 bytes（可能短于 ln）或 None。"""
    pid = int(pid)          # ★ 2026-11-11：relaunch.pid() 返回 str，%d 会 TypeError
    addr = int(addr)
    ln = int(ln)
    out = bytearray()
    off = 0
    # ★ 2026-12-08：通道选择。root 走原来的 exec-out 直读（0.31 s/8 MB）；
    #   非 root 走 su 落文件 + cat（0.32 s/8 MB，实测等速、长度精确）。
    #   两条路都不经过 adb shell 的 PTY。
    use_su = (not is_root()) and su_available()
    while off < ln:
        n = min(MAX_CHUNK, ln - off)
        if use_su:
            b, pre = _chunk_su(pid, addr + off, n, to=90)
        else:
            b, pre = _chunk_direct(pid, addr + off, n, to=90)
        if not b:
            if retry > 0:
                time.sleep(0.2)
                return read(pid, addr, ln, gap, retry - 1)
            return None
        b = b[pre:pre + n]
        out += b
        off += len(b)
        if len(b) < n:
            break
        if gap:
            time.sleep(gap)
    return bytes(out)


def read_blocks(pid, blocks, gap=0.05, cap_mb=600.0, verbose=True):
    """读多个 (lo,hi)，返回 [(lo, bytes)]；超 cap 或进程死就停。"""
    bufs = []
    tot = 0
    cap = cap_mb * 1048576
    t0 = time.time()
    for i, (lo, hi) in enumerate(blocks):
        ln = (hi - lo) & ~7
        if ln <= 0:
            continue
        if tot + ln > cap:
            if verbose:
                print("[dd] 达到 cap %.0f MB，停止（未读 %d 块）" % (cap_mb, len(blocks) - i))
            break
        b = read(pid, lo, ln, gap=gap)
        if b is None:
            if verbose:
                print("[dd] 读到 %#x 失败 → 进程可能已死" % lo)
            break
        bufs.append((lo, b))
        tot += len(b)
    if verbose:
        print("[dd] %d 块 / %.1f MB / %.1f s alive=%s"
              % (len(bufs), tot / 1048576.0, time.time() - t0, alive(pid)))
    return bufs


if __name__ == "__main__":
    p = cur_pid()
    print("pid", p)
    if not p:
        raise SystemExit(2)
    b = read(p, 0x12c00000, 1048576)
    print("read 1MB ->", None if b is None else len(b), "alive", alive(p))
