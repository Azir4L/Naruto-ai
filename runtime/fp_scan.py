# -*- coding: utf-8 -*-
"""fp_scan.py -- 零 process_vm_readv 的候选扫描通道（2026-12-14）

为什么存在：
  * nrt_state.find_max_copies() 走 nrthunt --exact --sample，而 do_sample
    (device/nrthunt.c:150-198) 第一遍按 4 KB 页顺序读全部 rw 段
    (实测 731 段 / 962 MB)，且从不调 throttle_tick()。
  * 崩溃签名已锁死因果：tombstone_22/23 的 fault addr 完全相同
    0x4000206a5b80，5 帧栈 = libhoudini.so x4 + libzyte.so(腾讯 TP)，
    两份 uptime 差 1400 s => TP 主动 SIGSEGV，不是应用越界。
  * mem_dd_reader 的 toybox dd 通道不 ptrace；本模块更进一步：在设备侧
    toybox dd | toybox grep，PC 侧只收几 KB 命中地址。

★ 踩过的坑（2026-12-14 实测，务必别重犯）：
  1) mem_dd.sh_text_su(cmd) 是 exec-out su 0 <cmd.split()>，没有 shell。
     任何带引号/重定向/管道的命令都会被当成字面参数。
     => 需要 shell 语义时必须自己发 exec-out su 0 sh -c cmd。
  2) 二进制 pattern 用 printf 的格式串位置才生效；写成 printf %s 参数位置
     则原样输出反斜杠串。本模块改用 base64 -d 落盘，彻底绕开转义。
  3) 设备没有 hexdump，用 od -An -tx1 验证。

读量纪律（DEAD_ENDS P4 / AT2）：实测必崩线 = 累计读 >= 629 MB；
单轮 <= 160 MB 未崩；单块 <= 256 KB 安全。所以默认按段预算扫。
"""
import base64
import json
import os
import re
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import mem_dd as MD

PAT = "/data/local/tmp/_fps_pat"
SEG = "/data/local/tmp/_fps_seg"
PKG = "com.tencent.KiHan"
# ★★ 2026-12-14 14:5x 实测（这是「日常采集.cmd 让游戏闪退」的唯一根因）：
#   判据不是读了多少字节，而是 **单位时间内 open /proc/PID/mem 的次数**。
#     · 31 次 open 读 1673 MB  → 活（.tmp/_t_bigsegs.py）
#     · 300 次 open 只读 1.2 MB，1.25 s 做完 → 5~25 s 内死（tombstone_19）
#     · 限速 5 opens/s × 300 = 60 s → 活；10 opens/s × 400 = 44 s → 活
#     · NP=2 + GAP=0.06（实测 29.4 opens/s）× 300 → 活
#   所以：并发降到 2，并且每个 dd 之间强制 sleep，把 open 速率压到 OPEN_RATE 以下。
#   旧值 NP=8 + 一次性把 8 个 worker 全塞进一条 sh -c，300 段在 1.2 s 内开完 —— 必崩。
NP = 2

# 允许的 open 速率上限（次/秒）。设 0 关闭限速（只在桌面态批量分析时用）。
OPEN_RATE = float(os.environ.get("NRT_OPEN_RATE", "1.0"))

def _gap_sleep():
    """每个 dd 之前插的 sleep 语句；按 NP/OPEN_RATE 折算，保证总 open 速率不超过上限。"""
    if OPEN_RATE <= 0:
        return ""
    g = max(0.0, float(NP) / OPEN_RATE)
    return "sleep %.3f; " % g
# ★★ 2026-12-14 17:3x 受控实验（.tmp/_trtest3.py）：toybox grep -a -b -o 的**假阴性**修法。
#   toybox grep 的 -o 语义是「每一行只报第一处匹配」，而内存块里常常整块没有一个 \n
#   （NUL 主导），于是整块被当成一行 → 只报 1 处；纯 NUL 的块直接 0 命中。
#   实测（64 KB 零填充 + 页 1/5/9/13 各写 4 字节 124238）：
#     · 不 tr  → 输出一堆 toybox 子命令名（acpi base64 ...），完全无意义
#     · 加 tr  → 4096 / 20480 / 36864 / 53248 四处全中，偏移精确
#     · tr 后 wc -c 仍 = 65536（逐字节 1:1 替换）⇒ grep -b 的字节偏移不被破坏
#   注意：pattern 含 NUL 时 toybox 当 3 字节前缀匹配，会产生前缀型假命中，
#   必须靠 filter_bases 的三元组（+0xF8==124238 / +0x100==256 / +0xC8!=0）复核。
TRNUL = "toybox tr " + chr(39) + "\\000" + chr(39) + " " + chr(39) + "\\012" + chr(39) + " | "

NL = chr(10)
Q = chr(34)     # ★ sed 的 $sk 变量必须用**双引号**包，单引号会原样输出字面 "$sk:"
                #   这是本体第一个版本 hits=0 的真因（2026-12-14 12:53 实测）。


def su_sh(cmd, to=120):
    """经 su 的真 shell 调用（唯一正确姿势，见模块 docstring 坑 1）。"""
    r = subprocess.run([MD.ADB, "-s", MD.SERIAL, "exec-out", "su", "0", "sh", "-c", cmd],
                       capture_output=True, timeout=to)
    return r.stdout or b"", r.stderr or b""


def su_text(cmd, to=120):
    o, e = su_sh(cmd, to=to)
    return o.decode("utf-8", "replace")


def maps_all(pid=None):
    """返回 [{lo,hi,size,perm,name}]。"""
    pid = int(pid or MD.cur_pid())
    txt = su_text("cat /proc/" + str(pid) + "/maps")
    out = []
    for ln in txt.splitlines():
        p = ln.split()
        if len(p) < 5:
            continue
        try:
            lo, hi = [int(x, 16) for x in p[0].split("-")]
        except Exception:
            continue
        if hi <= lo:
            continue
        out.append({"lo": lo, "hi": hi, "size": hi - lo, "perm": p[1],
                    "name": " ".join(p[5:])})
    return out


def maps_rw(pid=None):
    return [s for s in maps_all(pid) if s["perm"].startswith("rw")]


def arena_cands(pid=None, lo_mb=120.0, hi_mb=340.0):
    """il2cpp klass arena 候选：匿名 rw 段 120~340 MB。

    ★ 历史教训（cd_live.arena docstring）：该区间可能有两段，另一段是空壳，
      所以候选全给出来，由调用方用 klass 名自证。
    """
    out = []
    for s in maps_rw(pid):
        if s["name"] and not s["name"].startswith("["):
            continue
        mb = s["size"] / 1048576.0
        if lo_mb <= mb <= hi_mb:
            out.append(s)
    return out


CHUNK = 3000   # ★ 实测：单条 exec-out su sh -c 的命令行超过 ~8KB 会**静默失败**
                #   （no such file），必须分片 append。


def push_b64(text, path, chunk=None):
    """把文本经 base64 分片写到设备文件（首片 >，其余 >>）。"""
    chunk = int(chunk or CHUNK)
    b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    su_text("rm -f " + path)
    for i in range(0, len(b64), chunk):
        op = ">" if i == 0 else ">>"
        su_sh("echo " + b64[i:i + chunk] + " | base64 -d " + op + " " + path)
    return b64


def put_bytes(bs, path=PAT):
    """二进制落盘（base64 分片，避开一切转义与命令行长度限制）。返回 od 摘要。"""
    chunk = CHUNK if len(bs) > 2000 else len(bs) * 2 + 64
    b64 = base64.b64encode(bs).decode("ascii")
    su_text("rm -f " + path)
    for i in range(0, len(b64), max(chunk, 256)):
        op = ">" if i == 0 else ">>"
        su_sh("echo " + b64[i:i + max(chunk, 256)] + " | base64 -d " + op + " " + path)
    return su_text("od -An -tx1 " + path).strip()


def put_seglist(segs, path=SEG):
    """段表落盘：每行『起始页 页数』（页号在 PC 侧算，设备 mksh 算术是 32 位）。"""
    rows = []
    for s in segs:
        if int(s["size"]) >= 4096:
            rows.append(str(int(s["lo"]) // 4096) + " " + str(int(s["size"]) // 4096))
    body = NL.join(rows) + NL
    push_b64(body, path)
    got = su_text("wc -l " + path).strip()
    return len(rows), got


def shard_by_bytes(segs, np):
    """把段按**字节数**贪心均分到 np 个桶（不是按段数）。

    ★ 只按段数 awk 轮转会严重不均衡：4 个 40 MB 大段全落在 4 个 worker 上，
      其余 4 个 worker 只吃 4 KB 小段 —— 实测 156 MB 要 1.9 s（82 MB/s），
      而 cd_live 的 8 路版本能到 567 MB/s，差别就在均衡上。
    """
    np = max(1, int(np))
    load = [0] * np
    buckets = [[] for _ in range(np)]
    for s in sorted(segs, key=lambda x: -int(x["size"])):
        k = load.index(min(load))
        buckets[k].append(s)
        load[k] += int(s["size"])
    return buckets


def put_shards(segs, np, prefix=SEG):
    """按字节均衡切分并落盘，返回各 shard 文件名列表。"""
    buckets = shard_by_bytes(segs, np)
    names = []
    for k, b in enumerate(buckets):
        rows = []
        for s in b:
            if int(s["size"]) >= 4096:
                rows.append(str(int(s["lo"]) // 4096) + " " + str(int(s["size"]) // 4096))
        body = NL.join(rows) + NL
        fn = prefix + "_" + str(k)
        push_b64(body, fn)
        names.append(fn)
    return names


def grep_segs(pid, segs, np=None, to=900):
    """设备侧 N 路并行 toybox dd | toybox grep -a -b -o -F -f PAT。

    返回 (命中字节地址去重升序, 段行数)。全部工作在设备侧完成，
    PC 侧只收几 KB 文本 —— 这是它与 nrthunt 的本质差别。
    """
    pid = int(pid or MD.cur_pid())
    np = int(np or NP)
    if not segs:
        return [], 0
    n = len([s for s in segs if int(s["size"]) >= 4096])
    files = put_shards(segs, np)
    got = su_text("cat " + " ".join(files) + " | wc -l").strip()
    jobs = []
    gs = _gap_sleep()
    for k in range(np):
        f = files[k]
        jobs.append("( while read sk cnt; do " + gs + "toybox dd if=/proc/" + str(pid)
                    + "/mem bs=4096 skip=$sk count=$cnt 2>/dev/null </dev/null | "
                    + "toybox grep -a -b -o -F -f " + PAT
                    + " | sed " + Q + "s|^|$sk:|" + Q
                    + "; done < " + f + " )")
    o, e = su_sh(" & ".join(jobs) + " & wait", to=to)
    txt = o.decode("latin1")
    out = set()
    for sk, off in re.findall("([0-9]+):([0-9]+):", txt):
        out.add(int(sk) * 4096 + int(off))
    return sorted(out), n, got


def scan_i32(pid, value, segs, np=None, to=900):
    """扫 int32 常量（小端 4 字节），返回 (hits, 段行数, od 摘要)。"""
    od = put_bytes(struct.pack("<i", int(value)))
    hits, n, got = grep_segs(pid, segs, np=np, to=to)
    return hits, n, od, got


def by_budget(segs, budget_mb=160.0, skip_mb=64.0):
    """把段表裁成一轮预算：跳过 > skip_mb 的超大段，按小到大累加到 budget_mb。"""
    ok = [s for s in segs if s["size"] <= skip_mb * 1048576]
    ok.sort(key=lambda s: s["size"])
    out, acc = [], 0.0
    for s in ok:
        mb = s["size"] / 1048576.0
        if acc + mb > budget_mb:
            break
        out.append(s)
        acc += mb
    return out, acc


def warm_check(pid=None, max_mb=4.0, budget_mb=160.0):
    """正对照：搜包名字符串 com.tencent.KiHan（<=max_mb 的段，按预算裁）。必须命中。"""
    pid = int(pid or MD.cur_pid())
    rw = maps_rw(pid)
    small = [s for s in rw if s["size"] <= max_mb * 1048576]
    small, mb = by_budget(small, budget_mb, max_mb)
    od = put_bytes(PKG.encode())
    t0 = time.time()
    hits, n, got = grep_segs(pid, small)
    return {"pid": pid, "nseg": len(small), "segrows": n, "seggot": got, "mb": mb,
            "od": od, "hits": len(hits), "dt": round(time.time() - t0, 2),
            "head": [hex(h) for h in hits[:6]], "alive": MD.cur_pid()}


def chunk_split(segs, chunk_mb=32.0):
    """把大段切成 chunk_mb 小块，好让 8 路 worker 真正并行。

    ★ 为什么必需：shard_by_bytes 按整段分配，一个 384 MB 段就会独占一个 worker，
      该 worker 要 2.4 s，其余 7 个早干完了 —— 总时间被最长的那个段锁死。
      切块后 960 MB 的全量扫从 19.2 s（10 批串行）降到 ~4 s（8 路）。
    """
    cap = int(chunk_mb * 1048576)
    out = []
    if cap <= 0:
        return list(segs)
    for s in segs:
        if int(s["size"]) <= cap:
            out.append(s)
            continue
        lo, hi = int(s["lo"]), int(s["hi"])
        while lo < hi:
            n = min(cap, hi - lo)
            out.append({"lo": lo, "hi": lo + n, "size": n,
                        "perm": s["perm"], "name": s["name"]})
            lo += n
    return out


def grep_chunks(pid, segs, np=None, to=900):
    """字节均衡分片 + **跨页重叠 1 页** 的并行 grep，返回去重升序命中地址。

    ★ 跨页坑：toybox dd bs=4096 count=N 是整页读，一个 4 字节 pattern 若正好
      横跨 4096 边界就会被两个 grep 各切一半、双方都不命中。所以每个分片多读
      1 页，由 sed 把 cnt 一并带出来，PC 侧只保留 off < cnt*4096 的命中。
    """
    pid = int(pid or MD.cur_pid())
    np = int(np or NP)
    if not segs:
        return [], 0, "0"
    rows_all = [s for s in segs if int(s["size"]) >= 4096]
    buckets = shard_by_bytes(rows_all, np)
    files = []
    for k, b in enumerate(buckets):
        rows = [str(int(s["lo"]) // 4096) + " " + str(int(s["size"]) // 4096) for s in b]
        fn = SEG + "_" + str(k)
        push_b64(NL.join(rows) + NL, fn)
        files.append(fn)
    got = su_text("cat " + " ".join(files) + " | wc -l").strip()
    jobs = []
    gs = _gap_sleep()
    for k in range(np):
        jobs.append("( while read sk cnt; do " + gs + "toybox dd if=/proc/" + str(pid)
                    + "/mem bs=4096 skip=$sk count=$((cnt+1)) 2>/dev/null </dev/null | "
                    + TRNUL + "toybox grep -a -b -o -F -f " + PAT
                    + " | sed " + Q + "s|^|$sk:$cnt:|" + Q
                    + "; done < " + files[k] + " )")
    o, e = su_sh(" & ".join(jobs) + " & wait", to=to)
    txt = o.decode("latin1")
    out = set()
    for sk, cnt, off in re.findall("([0-9]+):([0-9]+):([0-9]+):", txt):
        sk, cnt, off = int(sk), int(cnt), int(off)
        if off < cnt * 4096:
            out.add(sk * 4096 + off)
    return sorted(out), len(rows_all), got


def grep_fd(pid, segs, to=1800, verbose=False, guard=True):
    """★★ 单 fd 全量扫描（2026-12-14 16:1x 原型验证）：open 次数恒为 1。

    ★ 为什么这是闪退的根治方向（DEAD_ENDS AW 节）：
      前九期的所有修法都在压「open 次数/速率」，但**每块至少一次 open**这个
      结构没变 —— 而 TP 的判据正是 /proc/PID/mem 的 open 次数与速率：
        · 300 opens 只读 1.2 MB，1.25 s 做完 → 5~25 s 内死
        · 48 opens 读 255 MB，4.5 s 做完   → 15 s 后死
        · 16 opens 读 1289 MB，30 s 做完   → 活（RATE=1）
      本函数把「打开一次、顺序读完全部 rw 段」做成了现实：
        · 实测 pid=29925（练习场战斗内）：1484 段 / 2375 MB / **1 次 open** /
          9.2 s 全量扫完 / pid 全程存活。
        ⇒ open 速率判据对本通道**完全失效**，读取量才是唯一成本（2.4 GB/9 s，
          而真实 rw 也只有 2.4 GB，已无压缩空间）。

    ★ 关键实现细节：toybox dd 的 skip 是 **SEEK_CUR（相对当前 fd 位置）**，
      不是绝对偏移。实测（.tmp/_fd4.py）：同一 fd 上连续 8 个 64~160 MB 大段
      用「绝对 skip」只有第 1 个读成功、其余全是 0 字节；改成「相对 delta」
      8 个全部 32768 字节成功。
      ⇒ 必须**按 lo 升序**遍历，每次 skip = (start - cur) / 4096，且读完立刻
      把 cur 推到 start + (cnt+1)*4096（+1 页是跨页重叠保护）。
      若某段已被上一块的 slop 覆盖（hi <= cur）就整段跳过（实测 1484 段里 8 段）。

    ★ 与 grep_chunks 的差异：本函数是**严格顺序**的（不能分片并行——多 fd 就
      回到多次 open），所以吞吐取决于单 dd 的读速。实测 9.2 s / 2.4 GB ≈ 260 MB/s，
      已接近模拟器内存带宽上限，没必要并行。

    返回 (hits 升序去重, nseg, opens)；opens 恒为 1。
    """
    pid = int(pid or MD.cur_pid())
    if not segs:
        return [], 0, 1
    # ★★ 2026-12-14 18:2x（闪退第十三期）：grep_fd 也必须自己问 live_guard。
    #   find_tier 入口有闸，但探针/上层脚本会直接调本函数、绕过那道闸；
    #   而本通道一次就能读 2~9 GB（实测 fd 通道连读 8.4 GB + 2.7 GB 后仍崩）。
    #   按 segs 的真实字节数估算本轮读量，超预算直接返回空（0 次 open）。
    _mb = sum(int(s["size"]) for s in segs) / 1048576.0
    _LGf = None
    if guard:
        try:
            import live_guard as _LGf2
            _LGf = _LGf2
            _okf, _whyf = _LGf.may_read(pid, _mb, "scan")
            if not _okf:
                if verbose:
                    print("[guard] 拒绝 fd 扫描：%s" % _whyf, flush=True)
                return [], 0, 0
        except Exception:
            _LGf = None
    rows = sorted([s for s in segs if int(s["size"]) >= 4096],
                  key=lambda s: int(s["lo"]))
    L = ["exec 3</proc/" + str(pid) + "/mem"]
    cur = 0
    used = 0
    skipped = 0
    for s in rows:
        lo, hi = int(s["lo"]), int(s["hi"])
        if hi <= cur:
            skipped += 1
            continue
        start = lo if lo > cur else cur
        cnt = (hi - start + 4095) // 4096
        sk = (start - cur) // 4096
        if sk < 0:                      # 理论上不可能（start>=cur），防御
            skipped += 1
            continue
        L.append("toybox dd bs=4096 skip=" + str(sk) + " count=" + str(cnt)
                 + " <&3 2>/dev/null | " + TRNUL + "toybox grep -a -b -o -F -f " + PAT
                 + " | sed " + Q + "s|^|" + str(start // 4096) + ":"
                 + str(cnt) + ":|" + Q)
        cur = start + cnt * 4096
        used += 1
    L.append("exec 3<&-")
    L.append("echo SCAN_END")
    script = NL.join(L)
    tmp = "/data/local/tmp/_fdfull.sh"
    try:
        push_b64(script, tmp)
        o, e = su_sh("sh " + tmp, to=to)
    finally:
        try:
            su_text("rm -f " + tmp, to=20)
        except Exception:
            pass
    txt = o.decode("latin1")
    out = set()
    for sk, cnt, off in re.findall("([0-9]+):([0-9]+):([0-9]+):", txt):
        sk, cnt, off = int(sk), int(cnt), int(off)
        if off < cnt * 4096:
            out.add(sk * 4096 + off)
    if _LGf is not None:
        try:
            _LGf.note_read(pid, _mb, 1, "scan")
        except Exception:
            pass
    if verbose:
        print("[fd] %d segs (%d skipped) -> %d dd, script %.0f KB, hits=%d (%.0f MB)"
              % (len(rows), skipped, used, len(script) / 1024.0, len(out), _mb), flush=True)
    return sorted(out), len(rows), 1


def find_i32(pid, value, segs, np=None, to=900):
    """扫 int32 小端常量，返回 dict(hits/nseg/dt/od)。"""
    od = put_bytes(struct.pack("<i", int(value)))
    t0 = time.time()
    hits, n, got = grep_chunks(pid, segs, np=np, to=to)
    return {"value": int(value), "hits": hits, "nseg": n, "segrows": got,
            "dt": round(time.time() - t0, 2), "od": od}


TIERS = ((0.0, 4.0), (4.0, 64.0), (64.0, 10240.0))


def merge_near(segs, gap_mb=2.0, cap_mb=8.0):
    """把相邻 rw 段合并成较大的连续块，减少设备侧 dd 的 fork 次数。

    ★ 为什么必需：pid=10266 的 <4 MB 段有 701 个，逐个 spawn dd|grep 花了
      2.60 s —— 进程启动开销完全盖住了实际读盘（127.8 MB 本应 <0.3 s）。
      合并后通常只剩几十块，fork 降到几十次。

    ★ 只合并不增读：块内被合并进来的间隙（原不可读区域）由 dd 自身返回
      "read error"，grep 什么也匹配不到，不会污染结果；但 cap_mb 限制单块
      膨胀，避免把几百个小间隙串成一个巨型读。
    """
    gap = int(gap_mb * 1048576)
    cap = int(cap_mb * 1048576)
    ok = [s for s in segs if int(s["size"]) >= 4096]
    ok.sort(key=lambda s: int(s["lo"]))
    out = []
    for s in ok:
        lo, hi = int(s["lo"]), int(s["hi"])
        if out:
            p = out[-1]
            # ★ 2026-12-14 13:2x 修的 bug：原来写成 <= max(cap, p["size"])，
            #   而 p["size"] 随合并增长 ⇒ 条件恒真，192 段合并成 1 个 824 MB 巨块，
            #   直接撞穿 160 MB 读量红线。必须严格用 cap 限制块尺寸。
            if lo - p["hi"] <= gap and (hi - p["lo"]) <= cap:
                p["hi"] = max(p["hi"], hi)
                p["size"] = p["hi"] - p["lo"]
                continue
        out.append({"lo": lo, "hi": hi, "size": hi - lo,
                    "perm": s["perm"], "name": s["name"]})
    return out


SMALL_MB = 4.0


def find_small(pid=None, value=124238, small_mb=SMALL_MB, gap_mb=2.0,
               cap_mb=8.0, np=None, to=900, verbose=False):
    """只扫 <=small_mb 的小段（合并后）。返回 (hits, dt, nblk, mb)。

    ★ 依据：fighter table 本身就是个 ~48 KB 的 anon 小段
      （nrt_state.find_max_copies docstring 里 anon_ok sz>=65536 的教训），
      小段集合就足以命中，不必碰 144 MB / 384 MB 的大段。
    ★ 读量纪律：桌面态 <4 MB 段为 701 段 / 127.8 MB，合并后约 127 MB 一次读完，
      与「单轮 <=160 MB 未崩」的实测（DEAD_ENDS AT2）对齐。
    """
    pid = int(pid or MD.cur_pid())
    put_bytes(struct.pack("<i", int(value)))
    rw = maps_rw(pid)
    sel = [s for s in rw if int(s["size"]) <= small_mb * 1048576]
    blk = merge_near(sel, gap_mb=gap_mb, cap_mb=cap_mb)
    mb = sum(int(b["hi"]) - int(b["lo"]) for b in blk) / 1048576.0
    t0 = time.time()
    hits, n, got = grep_chunks(pid, blk, np=np, to=to)
    dt = round(time.time() - t0, 2)
    if verbose:
        print("[dd-small] %d segs -> %d blk  %.1f MB  hits=%d  dt=%.2f s"
              % (len(sel), len(blk), mb, len(hits), dt), flush=True)
    return [int(h) for h in hits], dt, len(blk), round(mb, 1)


def find_all(pid=None, value=124238, np=None, to=900, chunk_mb=32.0, verbose=False):
    """一次扫全部 rw 段（分块 + 8 路），返回 (hits, dt, nseg, mb)。

    ★ 为什么不分级扫：tier 0~4 MB 里 701 个小段（127.8 MB）逐个 spawn
      dd|grep，进程启动开销占主宰，实测 2.60 s —— 比整片 960 MB 一次扫
      （2.67 s）还慢。分级只有在「小段集合很小」时才有意义，这里不是。
    """
    pid = int(pid or MD.cur_pid())
    # ★ 2026-12-14 13:1x 修的 bug：本函数一开始直接调 grep_chunks，**忘了先写
    #   pattern 文件**，于是扫的是上一次 put_bytes 残留的 pattern（实测同一进程
    #   连跑两次得到 24 / 0 两个完全不同的结果）。grep_segs / grep_chunks 都是
    #   「用现成的 PAT」语义，写 pattern 的责任必须在调用方。
    put_bytes(struct.pack("<i", int(value)))
    rw = maps_rw(pid)
    ch = chunk_split(rw, chunk_mb)
    mb = sum(int(s["size"]) for s in rw) / 1048576.0
    t0 = time.time()
    hits, n, got = grep_chunks(pid, ch, np=np, to=to)
    return [int(h) for h in hits], round(time.time() - t0, 2), len(rw), round(mb, 1)


def find_smart(pid=None, value=124238, tiers=None, np=None, to=900, verbose=False):
    """分级扫：先小段，没命中再放大。返回 (hits, log)。

    ★ 为什么要分级：fighter table 就是一个 48 KB 的 anon 小段（见 nrt_state
      docstring 里 game_only 的 anon_ok 教训），所以 <4 MB 那 135 MB 里就够用，
      一次扫 ~1 s；只有真找不到才去碰 384 MB 的大段。
    """
    pid = int(pid or MD.cur_pid())
    tiers = tiers or TIERS
    rw = maps_rw(pid)
    log = []
    for lo_mb, hi_mb in tiers:
        sel = [s for s in rw if lo_mb * 1048576 <= int(s["size"]) < hi_mb * 1048576]
        if not sel:
            continue
        mb = sum(int(s["size"]) for s in sel) / 1048576.0
        r = find_i32(pid, value, chunk_split(sel), np=np, to=to)
        log.append((lo_mb, hi_mb, len(sel), round(mb, 1), len(r["hits"]), r["dt"]))
        if verbose:
            print("  tier %g~%g MB  %4d segs %7.1f MB  hits=%d  dt=%.2f"
                  % (lo_mb, hi_mb, len(sel), mb, len(r["hits"]), r["dt"]), flush=True)
        if r["hits"]:
            return r["hits"], log
    return [], log


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--value", type=int, default=124238)
    ap.add_argument("--budget", type=float, default=160.0)
    ap.add_argument("--skip", type=float, default=64.0)
    ap.add_argument("--warm-only", action="store_true")
    a = ap.parse_args()

    r = warm_check()
    print("warm_check", r)
    if r["hits"] == 0:
        sys.exit("正对照未命中：通道没通，别继续")

    pid = MD.cur_pid()
    rw = maps_rw(pid)
    print("arena cand:", ["%#x %.1fMB" % (s["lo"], s["size"] / 1048576.0)
                          for s in arena_cands(pid)])
    if a.warm_only:
        sys.exit(0)
    sel, mb = by_budget(rw, a.budget, a.skip)
    print("value scan: " + str(len(sel)) + " segs %.1f MB" % mb)
    hits, n, od, got = scan_i32(pid, a.value, sel)
    print("value=%d od=%s hits=%d rows=%d seggot=%s alive=%s"
          % (a.value, od, len(hits), n, got.strip(), MD.cur_pid()))
    print("  head", [hex(h) for h in hits[:8]])
    print("  bases", [hex(h - 0xF8) for h in hits[:8]])

TIER_KB = ((0.0, 64.0), (64.0, 256.0), (256.0, 512.0), (512.0, 1024.0),
           (1024.0, 4096.0), (4096.0, 16384.0))

# ★★ 2026-12-14 15:2x 档位游标（省 open 的关键）：
#   一轮只扫 max_opens 块。若从 tier0 起每轮都重扫，预算全花在第一档，
#   后面几档永远扫不到。所以记住「上轮扫到哪档没收获」，下轮从那一档起；
#   有收获或换 pid 时归零。这样 k 轮的总 open 数 ≈ 各档块数之和，而不是 k 倍。
_TIER_CURSOR = {"pid": 0, "i": 0}


def _tier_start(pid, n):
    if int(_TIER_CURSOR.get("pid") or 0) != int(pid):
        _TIER_CURSOR["pid"] = int(pid)
        _TIER_CURSOR["i"] = 0
    return min(int(_TIER_CURSOR.get("i") or 0), max(0, n - 1))


def _tier_advance(pid, i, n):
    _TIER_CURSOR["pid"] = int(pid)
    _TIER_CURSOR["i"] = int(i) + 1 if int(i) + 1 < n else 0


def _is_anon(s):
    nm = (s.get("name") or "").strip()
    return (not nm) or nm.startswith("[")


def find_tier(pid=None, value=124238, tiers=None, anon_only=True,
              budget_mb=160.0, np=None, to=900, verbose=False,
              merge_gap_mb=0.0, merge_cap_mb=8.0, filter_fp=True,
              max_opens=None, channel=None):
    """按段尺寸分档扫描（从小到大），累计读量受 budget_mb 硬约束。返回 dict。

    ★ 为什么必须分档（2026-12-14 13:2x 实测，pid=14656 对局内）：
      对局内 rw 是 1969 段 / 2440 MB，其中 <=4 MB 的 1916 段「真实字节」就有
      581.7 MB —— gap=0 合并后仍是 581.7 MB，一次全扫 6.57 s 后游戏在 13 秒内
      又被 TP 杀掉（tombstone_13 之前那次）。而 DEAD_ENDS AT2 的实测红线是
      **单轮 <=160 MB 未崩、>=629 MB 必崩**。所以 <=4 MB 这个口径本身太大。

    ★ 分档依据（同一 pid 实测）：
        <64K   552 段   6.9 MB
        64-128K 59 段   4.1 MB
        128-256K 96 段  17.4 MB
        256-512K 47 段  15.3 MB
        512K-1M  63 段  51.2 MB
        1-4M     46 段  72.3 MB
      ⇒ 前四档（<=512 KB）合计 43.7 MB，是最省的一枪；不够再往后加。

    ★ anon_only：fighter table 是 il2cpp 堆里的结构体，只可能在匿名段；
      排除文件背书段（.so 的 rw 数据段、memfd:jit-cache 等）能砍掉一批。
    """
    pid = int(pid or MD.cur_pid())
    # ★★ 2026-12-14 18:1x（闪退第十二期）：所有全量扫描的唯一卡口。
    #   实测判据不是单看 opens 也不是单看字节，而是「窗口内事件数 x 字节」再乘一个
    #   「进程年龄」惩罚项（DEAD_ENDS AW5：40 s / 223 MB 在新进程上死、在老进程上活）。
    #   这里在动手读之前先问 live_guard：冷却期/预算内才放行，否则直接返回空结果，
    #   连一次 open 都不产生 —— 上层调用方（nrt_state / duel_ready）无需改。
    try:
        import live_guard as _LG
        # ★ 2026-12-14 18:5x（死锁修复）：nrt_state 传进来的 budget_mb=220，而 live_guard
        #   的单轮上限 RUN_MB=160 —— may_read 用「请求的整轮预算」比上限，220>160.5
        #   直接拒，**冷却期一过扫描也永远被 run-budget 挡住**。
        #   口径改成：本轮预算先按单轮上限截断，再拿截断后的值去问闸门（也是实际要读的量）。
        _cap = float(getattr(_LG, "RUN_MB", budget_mb))
        if float(budget_mb) > _cap:
            if verbose:
                print("[guard] 本轮预算 %.0f MB > 单轮上限 %.0f MB，按 %.0f MB 截断"
                      % (float(budget_mb), _cap, _cap), flush=True)
            budget_mb = _cap
        _ok, _why = _LG.may_read(pid, float(budget_mb), "scan")
        if not _ok:
            if verbose:
                print("[guard] 拒绝扫描：%s" % _why, flush=True)
            return {"hits": [], "bases": [], "used_mb": 0.0, "log": [], "opens": 0,
                    "dt": 0.0, "blocked": _why}
    except Exception:
        _LG = None
    put_bytes(struct.pack("<i", int(value)))
    rw = maps_rw(pid)
    if anon_only:
        rw = [s for s in rw if _is_anon(s)]
    tiers = tiers or TIER_KB
    budget = budget_mb * 1048576.0
    log = []
    used = 0.0          # 单位 MB（给人看）
    used_b = 0.0        # ★ 单位 byte（做预算比较用；早期版本把 MB 和 byte 直接比，
                        #   导致预算形同虚设：实测 6 档一共读了 556.5 MB 才停，
                        #   游戏当场被杀。这个单位 bug 必须留着注释。）
    all_hits = []
    bases = []
    opens = 0
    t00 = time.time()
    _n_t = len(tiers)
    _i0 = _tier_start(pid, _n_t)
    for _ti in range(_n_t):
        lo_kb, hi_kb = tiers[(_i0 + _ti) % _n_t]
        _last_i = (_i0 + _ti) % _n_t
        _hit_this = False
        sel = [s for s in rw if lo_kb * 1024 <= int(s["size"]) < hi_kb * 1024]
        if not sel:
            log.append((lo_kb, hi_kb, 0, 0.0, 0, 0.0))
            continue
        # 累计预算：本档整体超预算就按预算截断（保持低地址优先，确定性更好）
        sel.sort(key=lambda s: int(s["lo"]))
        take, acc = [], 0.0
        for s in sel:
            if used_b + acc + int(s["size"]) > budget:
                break
            take.append(s)
            acc += int(s["size"])
        if not take:
            log.append((lo_kb, hi_kb, len(sel), 0.0, 0, 0.0))
            break
        # ★★ 2026-12-14 17:4x：默认走单 fd 通道（grep_fd），open 恒为 1。
        #   实测对照（pid=6402 练习场战斗内、anon 1472 段 / 2686 MB）：
        #     · grep_fd(原始段，不合并) → 1472 个 dd、**1 次 open**、37.1 s、存活
        #     · grep_fd(merge gap=256MB) → 20 个 dd、1 次 open、**138.3 s**（空洞 8.4 GB）
        #   所以 fd 通道下**不要合并**：合并省的是 open，而 fd 通道 open 恒为 1，
        #   合并只会把未映射空洞也读一遍（慢 4 倍）。只有 dd 通道才需要 merge。
        ch = (channel or os.environ.get("NRT_SCAN_CH2", "fd")).lower()
        blk = take
        if ch != "fd":
            # ★ 2026-12-14 15:0x：merge_gap_mb 默认 0（=不合并，旧行为）。
            #   合并的作用不是省字节，而是**省 open 次数** —— 而 open 次数才是 TP 的判据。
            #   实测 31 次 open 读 1673 MB 活；300 次 open 读 1.2 MB 死。
            blk = merge_near(take, gap_mb=float(merge_gap_mb), cap_mb=float(merge_cap_mb))
            # ★ max_opens：TP 的判据是 open 次数，一轮里 open 数超预算就停（宁可少扫）。
            if max_opens and (opens + len(blk)) > int(max_opens):
                blk = blk[:max(0, int(max_opens) - opens)]
                if not blk:
                    # 预算用完，且这一档还没扫到 → 下轮从这档继续
                    _tier_advance(pid, _last_i, _n_t)
                    break
                _budget_hit = True
        if ch == "fd":
            span = sum(int(s["hi"]) - int(s["lo"]) for s in take) / 1048576.0
            t0 = time.time()
            # guard=False：本函数入口已过闸，出口统一记账，避免重复计入账本
            hits, n, _o = grep_fd(pid, take, to=to, guard=False)
            dt = round(time.time() - t0, 2)
            used += span
            used_b += span * 1048576.0
            opens += 1
            blk = take
        else:
            span = sum(int(b["hi"]) - int(b["lo"]) for b in blk) / 1048576.0
            t0 = time.time()
            hits, n, got = grep_chunks(pid, blk, np=np, to=to)
            dt = round(time.time() - t0, 2)
            used += span
            used_b += span * 1048576.0
            opens += len(blk)
        log.append((lo_kb, hi_kb, len(sel), round(span, 1), len(hits), dt))
        if verbose:
            print("[tier %4.0f-%5.0fKB] %4d segs -> %3d blk %7.1f MB hits=%d dt=%.2f s"
                  " (cum %.1f MB / %d opens)"
                  % (lo_kb, hi_kb, len(sel), len(blk), span, len(hits), dt,
                     used, opens), flush=True)
        if hits:
            all_hits = [int(h) for h in hits]
            # ★★ 2026-12-14 15:1x 关键修正：不能「命中就 break」。
            #   实测 tier0(<64KB) 常出一个 protobuf 假命中，filter_bases 筛完 0 张真表，
            #   旧代码直接 break 就交了空结果 —— 而真表其实在下一档（64-256KB）。
            #   规则改成：命中但筛不出真表 → 继续往后档扫（预算仍受 budget 约束）。
            if filter_fp:
                _b = filter_bases(all_hits, pid=pid)
                if verbose:
                    print("[fp] %d 命中 -> %d 张真表（tier %4.0f-%5.0fKB）"
                          % (len(all_hits), len(_b), lo_kb, hi_kb), flush=True)
                if _b:
                    bases = _b
                    all_hits = [b + 0x0F8 for b in bases]
                    _tier_advance(pid, -1, _n_t)   # 命中 → 游标归零
                    _hit_this = True
                    break
                all_hits = []
                _tier_advance(pid, _last_i, _n_t)
                continue
            else:
                bases = sorted({(int(h) & ~3) - 0x0F8 for h in all_hits})
                _tier_advance(pid, -1, _n_t)
                _hit_this = True
                break
        if max_opens and (opens >= int(max_opens)):
            _tier_advance(pid, _last_i, _n_t)
            break
        if used_b >= budget:
            break
        _tier_advance(pid, _last_i, _n_t)
    # 走到这里若还没拿到真表，就是真的没有（不在对局内 / 换忍者后未重建）
    if not filter_fp:
        bases = sorted({(int(h) & ~3) - 0x0F8 for h in all_hits})
    # 记账：本轮读了多少、开了几次 open（冷却/窗口预算靠这笔账判断下一轮放不放行）
    if _LG is not None:
        try:
            _LG.note_read(pid, float(used), int(opens), "scan")
        except Exception:
            pass
    return {"hits": all_hits, "bases": bases, "used_mb": round(used, 1), "log": log,
            "opens": opens, "dt": round(time.time() - t00, 2)}


def find_small_fast(pid=None, value=124238, anon_only=True, budget_mb=160.0,
                    np=None, to=900, verbose=False):
    """find_tier 的便捷封装：只返回命中地址列表（用于 nrt_state 主路径）。"""
    r = find_tier(pid, value, anon_only=anon_only, budget_mb=budget_mb,
                  np=np, to=to, verbose=verbose)
    return r["hits"]

# ============================================================================
# 零扫描候选缓存（2026-12-14 13:3x）—— 躲开 TP 的正解
# ============================================================================
CAND = os.path.join(os.path.dirname(HERE), "models", "fp_cand.json")


def cand_load():
    """读出历史命中过的 fighter table 基址（跨 pid 保留）。"""
    try:
        with open(CAND, "r", encoding="utf-8") as f:
            j = json.load(f) or {}
        return [int(b) for b in (j.get("bases") or [])]
    except Exception:
        return []


def cand_save(bases, keep=40):
    """把新命中的基址并进缓存（去重、只留最近 keep 个）。"""
    try:
        old = cand_load()
        seen, out = set(), []
        for b in list(bases) + old:
            b = int(b)
            if b in seen:
                continue
            seen.add(b)
            out.append(b)
            if len(out) >= keep:
                break
        d = os.path.dirname(CAND)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        with open(CAND, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "bases": out}, f)
        return out
    except Exception:
        return []


def filter_bases(hits, pid=None, F_FP1=0x0F8, F_FP2=0x100, F_PM=0xC8,
                 FP1=124238, FP2=256, need_pm=True):
    """把 find_tier 的原始命中地址筛成**真 fighter table 基址**。

    ★ 为什么必需（2026-12-14 15:0x 实测）：
      find_tier 找的是裸 int32 124238，这个值在 protobuf 配置块里也出现
      （实测 0x4000202d8d0f 处上下全是 \x08\x80\x80\x80\x80 那种变长整数，
      纯误报）。cand_save 若不筛，缓存里就是假地址，零扫描自证必然全灭。
      真表的形态是三元组：base+0xF8 == 124238、base+0x100 == 256、
      base+0xC8..0xD0 是非零 64 位 pm 指针。三个同时成立才算。
    """
    pid = int(pid or MD.cur_pid())
    if not hits:
        return []
    import mem_dd_reader as MR
    try:
        rd = MR.open_reader()
    except Exception:
        return []
    bases = sorted({(int(h) & ~3) - F_FP1 for h in hits})
    addrs = []
    for b in bases:
        addrs += [b + F_FP1, b + F_FP2, b + F_PM, b + F_PM + 4]
    try:
        v = rd.read_i32(addrs)
    except Exception:
        return []
    out = []
    for i, b in enumerate(bases):
        f1, f2, plo, phi = v[4 * i:4 * i + 4]
        if f1 != FP1 or f2 != FP2:
            continue
        if need_pm:
            pm = (int(plo) & 0xFFFFFFFF) | ((int(phi) & 0xFFFFFFFF) << 32)
            if not pm:
                continue
        out.append(b)
    return out


def verify_bases(bases, pid=None, F_FP1=0x0F8, F_FP2=0x100,
                 FP1=124238, FP2=256):
    """用极小的定点读自证每个缓存基址 —— 零扫描、每候选只读 8 字节。

    ★★ 这是躲开 TP 的正解（2026-12-14 13:3x 确立）：
      实测「单轮读 43.6 MB 不崩 / 读 556 MB 当场被杀 / 读 2715 MB 249 s 后被杀」
      ⇒ TP 的门槛是**累计访问字节数**。而 win64 il2cpp 的 fighter table 基址
      在「同版本 + 同模拟器」下跨启动相当稳定（12-13 缓存里那批
      0x4000_2xxxxxxx 区间地址就是证据），所以只要缓存够准，
      一次启动只需读几十字节就能定位两张表，完全不必扫几百 MB。
    """
    pid = int(pid or MD.cur_pid())
    if not bases:
        return []
    import mem_dd_reader as MR
    try:
        rd = MR.open_reader()
    except Exception:
        return []
    out = []
    for b in bases:
        b = int(b)
        try:
            v = rd.read_i32([b + F_FP1, b + F_FP2])
        except Exception:
            continue
        if v and len(v) >= 2 and v[0] == FP1 and v[1] == FP2:
            out.append(b)
    return out


