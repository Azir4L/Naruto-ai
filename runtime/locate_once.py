# -*- coding: utf-8 -*-
"""locate_once.py —— 单轮找表（手动 cmd 与自动扫描线程共用 locate()）

2026-12-14：自动全量扫描默认关闭（NRT_NO_SCAN=1），避免每轮 40MB 把游戏打死。
采集器需要表而缓存失效时，由 duel_ready._scan_loop 调 locate() 自动做一轮；
也可以双击 scripts\一键找表.cmd 手动做一轮。

流程：find_max_copies(124238) → filter_bases 三元组筛（+0xF8=124238 / +0x100=256 / +0xC8 pm 非零）
      → cand_save（models/fp_cand.json）→ verify_bases 8 字节自证。
用法：
  py -u runtime\locate_once.py            # 真跑一轮扫描
  py -u runtime\locate_once.py --dry      # 只看当前 pid / 缓存，不扫
"""
import os
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import mem_dd as MD
import nrt_state as NS
import hp_true as HT
import fp_scan as FS


def _adb(args, timeout=20.0, binary=False):
    """跑一条 adb 命令（MD.ADB / MD.SERIAL 与读内存通道同源）。"""
    cmd = [MD.ADB, "-s", MD.SERIAL] + list(args)
    p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    if binary:
        return p.stdout
    return p.stdout.decode("utf-8", "replace")


def _rw_anon_segments(pid, min_mb=24.0, max_mb=40.0):
    """返回匿名 rw-p 段 [(start,end)]（表数组落在约 32 MB 的匿名 rw 段内）。

    2026-12-14 21:4x 实测：pid 17093 的两张表基址 0x7de382a25000 /
    0x7de382c1e580 都落在 pid 6251 也仍然存在的同一个 32 MB 匿名段
    0x7de380daf000-0x7de382daf000 里（跨重启段边界不变，表偏移变）。
    """
    txt = _adb(["shell", "su 0 cat /proc/%d/maps" % pid], timeout=15.0)
    rows = []
    for ln in txt.splitlines():
        p = ln.split()
        if len(p) < 5:
            continue
        if not p[1].startswith("rw"):
            continue
        if len(p) > 5:      # 有文件路径/名字的不是匿名段
            continue
        try:
            a, b = [int(x, 16) for x in p[0].split("-")]
        except Exception:
            continue
        sz = (b - a) / 1048576.0
        if min_mb <= sz <= max_mb:
            rows.append((a, b))
    # 优先 32 MB 段（旧表所在段的尺寸），其余按大小接近 32 MB 排序
    rows.sort(key=lambda t: abs((t[1] - t[0]) / 1048576.0 - 32.0))
    return rows


def _frozen_read(pid, start, size, timeout=15.0):
    """SIGSTOP 住游戏 → 读一段 /proc/pid/mem → 无论成败都 SIGCONT。

    为什么：TP(libzyte) 是在进程内跑的用户态代码；STOP 期间没有线程执行，
    读 8 MB 耗时 0.26 s 且游戏存活（pid 6251 实测）。全量扫描不再在活进程上跑。
    """
    bs = 4096
    start = int(start) & ~(bs - 1)
    count = int(size) // bs
    if count <= 0:
        return b""
    stopped = False
    try:
        _adb(["shell", "su 0 kill -STOP %d" % int(pid)], timeout=10.0)
        stopped = True
        return _adb(["exec-out",
                     "su 0 toybox dd if=/proc/%d/mem bs=%d skip=%d count=%d 2>/dev/null"
                     % (int(pid), bs, start // bs, count)],
                    timeout=timeout, binary=True)
    finally:
        if stopped:
            try:
                _adb(["shell", "su 0 kill -CONT %d" % int(pid)], timeout=10.0)
            except Exception:
                pass


def locate(pid=None, verbose=True):
    """冻结扫描单轮找表（安全版）。返回 dict(pid,hits,bases,secs,ok,err)。

    只在匿名 rw 的 ~32 MB 堆段里找 fp1 三元组；扫描期间 SIGSTOP 游戏。
    不再走 find_max_copies 全量扫描（活进程上 40 MB 单轮已实测必崩）。
    """
    pid = int(pid or MD.cur_pid() or 0)
    out = {"pid": pid, "hits": 0, "bases": [], "secs": 0.0, "ok": False,
           "err": None, "segs": 0}
    if not pid:
        out["err"] = "no-pid"
        return out
    t0 = time.time()
    try:
        segs = _rw_anon_segments(pid)
        if verbose:
            print("[locate] pid=%s 候选匿名堆段 %d 个: %s"
                  % (pid, len(segs), ", ".join("%#x(%dMB)" % (a, (b - a) // 1048576)
                                              for a, b in segs[:5])), flush=True)
        pat = struct.pack("<i", int(HT.FP1_VAL))
        for a, b in segs[:10]:
            d = _frozen_read(pid, a, b - a)
            out["segs"] += 1
            if not d:
                continue
            hits = []
            i = d.find(pat)
            while i >= 0:
                if i + 12 <= len(d) and struct.unpack_from("<i", d, i + 8)[0] == 256:
                    hits.append(a + i)
                i = d.find(pat, i + 1)
            out["hits"] += len(hits)
            if not hits:
                continue
            bases = FS.filter_bases(hits, pid=pid)
            bases = sorted({int(x) for x in bases})
            if bases:
                out["bases"] = bases
                FS.cand_save(bases)
                out["ok"] = bool(FS.verify_bases(FS.cand_load(), pid=pid))
                break
    except Exception as e:
        out["err"] = "%s: %s" % (type(e).__name__, str(e)[:120])
    out["secs"] = round(time.time() - t0, 2)
    if verbose:
        print("[locate] pid=%s 段=%d hits=%d bases=%d ok=%s %.1fs%s"
              % (out["pid"], out["segs"], out["hits"], len(out["bases"]), out["ok"],
                 out["secs"], ("  err=" + out["err"]) if out["err"] else ""), flush=True)
    return out


def main():
    dry = "--dry" in sys.argv
    pid = MD.cur_pid()
    old = FS.cand_load()
    print("[找表] 游戏 pid = %s" % (pid or "无（模拟器/游戏没开？）"))
    print("[找表] 旧缓存 %d 个基址：%s" % (len(old), ", ".join(hex(b) for b in old[:6])))
    if dry:
        ok = FS.verify_bases(old, pid=pid) if pid else []
        print("[找表] --dry：当前 pid 上自证通过 %d 个：%s" % (len(ok), ", ".join(hex(b) for b in ok)))
        return 0
    if not pid:
        print("[找表] 没找到游戏进程，退出。")
        return 2
    r = locate(pid=pid, verbose=True)
    print("[找表] fp1 命中 %d 处，三元组筛后真表基址 %d 个（%.1f s）"
          % (r["hits"], len(r["bases"]), r["secs"]))
    if r["bases"]:
        for b in r["bases"]:
            print("        table base = %#x" % b)
        print("[找表] 已写入 models/fp_cand.json；自证通过=%s" % r["ok"])
        print("[找表] 采集器会在下一轮（<=5 s）自动用上，无需重启。")
        return 0
    print("[找表] 本轮没找到真表。可能原因：不在对局内 / 表所在段超过预算 / 真在扫描窗口外。")
    print("[找表] 再双击一次即可（手动动作，不会自动重试）。")
    return 1


if __name__ == "__main__":
    sys.exit(main() or 0)
