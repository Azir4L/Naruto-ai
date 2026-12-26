# -*- coding: utf-8 -*-
"""addr_live.py —— 动态地址定位（每次 pid 变化自动重定位，零硬编码地址）

════════════════════════════════════════════════════════════════════════
为什么要有这个模块
════════════════════════════════════════════════════════════════════════
历史做法是把 self/opp 的绝对地址写进 `models/transform.json` / `pos_field.json`，
pid 一变全部作废（实测 12875 → 10223 后所有缓存失效）。本模块改成：

    ensure()  → 缓存 pid 与当前进程一致就直接用（0 ms）
              → 不一致就跑一次全自动定位（约 2~3 min），落盘后复用

定位全程只用 `/proc/<pid>/mem` + `toybox dd`（不走 process_vm_readv，
不调 nrtclass --class —— 那两条都会被腾讯 TP 判死，见 docs/HITBOX_CD_STATUS.md）。

════════════════════════════════════════════════════════════════════════
定位原理（三步，全部可从结构自身验证，不依赖任何绝对地址）
════════════════════════════════════════════════════════════════════════
1. **sig9 指纹扫 KHTransform**
   `KHTransform` 的 `m_lastDisplayPosition@0x20 / m_lastPosition@0x50 /
   m_position@0x80` 是三个连续 FVector3，每分量 = int64 值 + int64 flag，
   共 9 个 stride-16 槽。站立时形态恒为：

       slot:  0  1  2  3  4  5  6  7  8
       值:    A  B  B  A  0  B  A  0  B
       flag:  1  1  1  1  1  1  1  1  1

   逐槽语义（与 docs/COORD_Q32.md 的 (x, 高度, 纵深) 一致）：

       0 displayPos.x=A   1 displayPos.y=B   2 displayPos.z=B
       3 lastPos.x   =A   4 lastPos.y   =0   5 lastPos.z   =B
       6 position.x  =A   7 position.y  =0   8 position.z  =B

   → 命中地址 = `transform + 0x20`，所以 **transform = base − 0x20**。

2. **指针反查 actor**
   `KHPlayerActor + 0x50` 指向自己的 `KHTransform`。于是全内存搜「值等于
   transform 的 u64」，命中处减去 0x50 就是 actor 候选；再用
   `actor+0x50 == transform` 复核。

3. **结构验证（不用 klass 名，避免 metadata 扫描）**
       actor + 0x368  AI_Active        int32   0=玩家 1=AI（训练场木桩）
       actor + 0x290  actionCom        ptr
       actor + 0x298  motionCom        ptr     KHMotionComponent
       actor + 0x2b0  colliderCom      ptr     KHColliderCom
       actor + 0x388  playerModel      ptr     PlayerModel（+0x5a0 actionID 镜像）

       motionCom + 0x38  m_timeline        ptr   MotionTimeline
       timeline  + 0x3c  m_currentframe    int32 ★ 当前动画帧号
       timeline  + 0x20  m_clipData        ptr   AnimationClipData
       clipData  + 0x10  name              il2cpp String
       motionCom + 0x50  m_motionName      il2cpp String（备用）

   验证判据：timeline+0x38 totalframes 与 clipData+0x20 totalframes 相等且
   在 1~300 之间，frame 落在 [0, totalframes]。这条能排除 99% 的假候选。

════════════════════════════════════════════════════════════════════════
用法
════════════════════════════════════════════════════════════════════════
    import addr_live
    st = addr_live.ensure()          # 需要时自动定位
    print(st["self"]["t"], st["opp"]["t"])

    py addr_live.py --probe          # 只侦察，打印全过程，不写缓存
    py addr_live.py --locate         # 强制重定位并写缓存
    py addr_live.py --show           # 看当前缓存
"""
from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "..", "models", "addr_live.json")

from adb_path import find_adb as _find_adb, find_serial as _find_serial
ADB = _find_adb()
# ★ 2026-11-17 MuMu 迁移：原来这里是 os.environ.get("LD_SERIAL", "emulator-5554")，
#   在 MuMu 上 emulator-5554 是**不存在的设备**，adb 全部命令报 device not found，
#   上层只看到「游戏进程不在（pidof 空）」。改走统一解析，跟随 find_adb 的结果。
SER = _find_serial()
PKG = "com.tencent.KiHan"

PAGE = 4096
CHUNK = 8 * 1048576
SC = float(1 << 32)

# ---- 结构偏移（全部来自 il2cpp/KiHan_dump.cs，行号见 docs/PLAN_HITBOX_LIVE.md）
TF_DISPLAY = 0x20          # m_lastDisplayPosition
TF_LAST = 0x50             # m_lastPosition
TF_POS = 0x80              # m_position
TF_ROT = 0xe0              # m_rotation
TF_DIR = 0x1a8             # m_direction
TF_SIG_OFF = TF_DISPLAY    # sig9 命中点相对 transform 的偏移

ACTOR_TF = 0x50            # KHPlayerActor -> KHTransform
ACTOR_RESID = 0x80         # m_resID (il2cpp String)
ACTOR_AI = 0x368           # AI_Active（★ 实测读出垃圾值，不用于归属）
ACTOR_MOVE = 0x2a0         # m_moveCom
# ★ 2026-11-13 修：m_playerModel 在 +0x390，不是 +0x388。
#   实测 +0x388 = 0x200000003（无关值），+0x390 的 kname 才是 PlayerModel。
#   （il2cpp dump 里 KHPlayerActor 的字段顺序与实际布局差 8 字节）
ACTOR_MODEL = 0x390        # m_playerModel
ACTOR_ACTION = 0x290       # m_actionCom
ACTOR_MOTION = 0x298       # m_motionCom
ACTOR_COLLIDER = 0x2b0     # m_colliderCom

MOTION_TIMELINE = 0x38
MOTION_NAME = 0x50
TL_FRAME = 0x3c
TL_TOTAL = 0x38
TL_CLIP = 0x20
TL_CLIP_NAME = 0x30
CLIP_NAME = 0x10
CLIP_TOTAL = 0x20

# ---- KHBattleScene / KHPlayerManager（dump.cs:751019 / 745258）
SCENE_PM = 0xc8         # KHBattleScene.m_playerMgr
MOVE_SCENE = 0xb0       # KHMoveComponent -> KHBattleScene
PM_LIST = 0x70          # KHPlayerManager.m_playerList  List<KHPlayerActor>
PM_MAIN = 0x80          # KHPlayerManager.m_mainPlayer  ★ 我方权威判据

SKIP_SEG_MB = 64.0      # 首选扫描的段上限

# ★★★ 2026-11-13 训练营两次实测的取舍（必读）
#   · 取 64：待扫 1.3 GB / ~110 s，但木桩的 KHTransform 落在 97 MB 段里
#     （0x7ab17cefb000-0x7ab182ffb000），**扫不到**，只剩小段里 4 个假候选。
#   · 取 160：待扫 2.0 GB / ~210 s 起步，第二次实测扫到 184 MB 时
#     **游戏被腾讯 TP 杀掉**（pid 18969 消失，自动重启成 6682）。
#
#   结论：**不能靠扩大扫描量解决**。正确做法是「小段扫 + 结构自证」：
#   sig9 只用来提供**候选**，真假由 is_actor 判定；候选不够时
#   先沿 scene 链枚举，而不是盲目扫更多内存。
#   大段补扫保留为可选（BIG_SCAN=True 才做），默认关。


BIG_SCAN = False        # 是否允许补扫 >SKIP_SEG_MB 的大段（默认关：会触发 TP）


class NotInBattle(RuntimeError):
    """当前没有战斗场景（登录页/主城/加载页），坐标结构不存在。

    ★ 这不是 bug：sig9 扫的是 KHTransform.m_position 的九槽结构，
      只有战斗场景里创建了 KHPlayerActor 才有。主城/登录页扫不到是正常的。
      调用方应据此显示「未进战斗」而不是报错重试。
    """


class NeedScan(RuntimeError):
    """需要全量定位（locate ≈ 145 s），但调用方禁止在采样线程里扫。

    ★★★ 2026-11-15 新增（老板：「重连要像启动一样瞬间」）
    ══════════════════════════════════════════════════════════════════
    `ensure(..., allow_scan=False)` 走到末档时抛本异常。

    采样线程捕获后应当：
        ① 把状态置成「需全量定位」，**画面继续用旧 st 跑**（宁可不画不冻）
        ② 交给后台线程去 `ensure(force=True)` 真正扫
    这样采样线程的最坏耗时 = _valid(4ms) + fast_relocate(16ms) = 20 ms，
    与启动命中缓存同一量级，「异常重连」再也堵不住画面。
    ══════════════════════════════════════════════════════════════════
    """


# ---------------------------------------------------------------- adb 基础
def _run_ex(args, to=90, retry=4):
    """跑一次 adb，返回 (ok, stdout)。

    ★ code-audit A6/P1#17（2026-11-16）：旧版 `_run()` 失败与「输出为空」都返回
      `b""`，两者**不可区分** —— maps() 因此把「adb 挂了」当成「进程 0 个段」，
      rd() 把「命令失败」当成「读到 0 字节」，下游全按空数据继续跑。
      现在给出三态：ok=True/False 表示命令本身成不成功，stdout 是原始字节。
    """
    last = ""
    for _ in range(max(1, int(retry))):
        try:
            r = subprocess.run([ADB, "-s", SER] + list(args),
                               capture_output=True, timeout=to)
            if r.returncode == 0:
                return True, (r.stdout or b"")
            last = (r.stderr or b"").decode("utf-8", "replace").strip()[:200]
            if r.stdout:
                # 非 0 退出但有输出（如 su 提示）—— 仍算失败，但把输出留着
                return False, (r.stdout or b"")
        except Exception as e:
            last = "%s: %s" % (type(e).__name__, e)
        time.sleep(1.2)
    if last:
        print("[addr] ⚠ adb 命令失败 %r → %s" % (list(args)[:2], last), flush=True)
    return False, b""


def _run(args, to=90, retry=4):
    """兼容旧签名：只返 stdout（失败仍返回 b""）。**新代码请用 _run_ex**。"""
    return _run_ex(args, to=to, retry=retry)[1]


def _dev_timeout():
    """设备侧命令的 timeout 前缀；KH_DEV_TIMEOUT=0 关闭。"""
    v = os.environ.get("KH_DEV_TIMEOUT")
    if v is None:
        v = "60"
    try:
        n = int(float(v))
    except Exception:
        n = 60
    return ("timeout %d " % n) if n > 0 else ""


_IS_ROOT = {"v": None}


def _probe_root():
    """当前 adb shell 是否已是 root。缓存一次。"""
    if _IS_ROOT["v"] is not None:
        return _IS_ROOT["v"]
    try:
        b = _run(["exec-out", "id"], to=12, retry=1)
        _IS_ROOT["v"] = b"uid=0(" in b
    except Exception:
        _IS_ROOT["v"] = False
    return _IS_ROOT["v"]


def _A_SU(cmd, dev_to=None):
    """把设备侧命令包成 root 执行但**不吃 stdin**。

    2026-11-16 实测：adb root 之后 adb shell 本身已是 root，
    裸 su -c 会永远挂住（设备侧留下 timeout/su 僵尸，连 timeout 3 都杀不掉）；
    加 </dev/null 后 0.09 s 返回。所有 su -c 调用都必须加。
    """
    body = cmd if dev_to is None else (_dev_timeout() + cmd)
    if _probe_root():
        return "sh -c \"%s\" </dev/null" % body.replace('"', '\\"')
    return "su -c '%s' </dev/null" % body.replace("'", "'\"\"'\"\"'")


_PIDC = {"v": None, "t": 0.0}

# ★★★ 2026-11-15：`_valid()` 的节流缓存（见 _valid 内部注释）
_VCACHE = {"k": None, "t": 0.0, "hit": 0}


def pid(retry=2, ttl=30.0, fast=False, soft=False):
    """当前游戏 pid。默认缓存 2 s（adb pidof 一次 178 ms，稳态循环不能每次都问）。

    `ttl=0` 强制穿透缓存 —— 用于「怀疑游戏重启了」的场景。

    ★★★ 2026-11-15 新增 fast（老板报「面板卡死」，线程栈实证）
    ══════════════════════════════════════════════════════════════════
    本函数最坏耗时 **180 秒**：
        pidof  to=20 × retry=4  =  80 s
        ps -A  to=25 × retry=4  = 100 s
    adb 服务端一旦卡住（设备忙、USB 抖动、emulator 假死），
    任何调用方都会陪着挂 3 分钟。

    实测卡死现场（thdump 抓到的两个线程栈）：
        Thread-1（采样线程）→ hud.py:254  A.pid(ttl=2.0)
        MainThread（Tk 主线程）→ _autocarve_sweep → AC.missing() → A.pid()
    ⇒ Tk 主线程被 adb 堵住 = **界面直接冻死**（连 Esc 都没反应）。
      这正是老板反复报的「面板卡死」的物理原因。

    fast=True 时：
        · 有缓存值（不管多旧）→ 立即返回，**零 adb**
        · 没缓存值         → 立即返回 None，调用方自己决定退避
    只给「绝不能阻塞」的线程用（Tk 主线程、144 Hz 采样线程）。
    ══════════════════════════════════════════════════════════════════
    """
    if fast:
        return _PIDC["v"]
    now = time.time()
    if ttl > 0 and _PIDC["v"] and (now - _PIDC["t"]) < ttl:
        return _PIDC["v"]
    # ★★★ 2026-11-15 新增 soft（老板：「换忍者仍然不能立刻恢复」）
    # ══════════════════════════════════════════════════════════════════
    # 实测日志铁证（_hud_fix.log:4920→5340，63 s 全卡在这）：
    #     [hud] 触发恢复（bad=1）
    #     Thread-1 hud.py:451 A.ensure(allow_scan=False)
    #       → addr_live.py:595  p = pid()          ← ensure 的第一行！
    #       → _run(["shell","pidof ..."], to=20)
    #       → _run(["shell","ps -A -o PID,NAME"], to=25)
    #     [hud] 恢复异常：游戏进程不在（pidof 空）
    # 换忍者那一刻 adb 抖一下 → pidof 空 → ensure 直接抛 → **恢复流程当场
    # 退出，fast_relocate（16 ms）一次机会都没有**。
    #
    # soft=True：单次探测、短超时、**不重试不 sleep**，最坏 ~7 s。
    #            只给「急于知道 pid 但绝不能长阻塞」的恢复路径用。
    # ══════════════════════════════════════════════════════════════════
    if soft:
        for args, to in ((["shell", "pidof " + PKG], 3.0),
                         (["shell", "ps -A -o PID,NAME"], 4.0)):
            b = _run(args, to=to, retry=1)
            t = b.decode("utf-8", "replace").strip()
            if args[1].startswith("pidof"):
                if t and "offline" not in t and t.split()[0].isdigit():
                    _PIDC["v"], _PIDC["t"] = int(t.split()[0]), now
                    return _PIDC["v"]
            else:
                for ln in t.splitlines():
                    if PKG in ln and ":xg_vip" not in ln:
                        for tok in ln.split():
                            if tok.isdigit():
                                _PIDC["v"], _PIDC["t"] = int(tok), now
                                return _PIDC["v"]
        return None
    for _ in range(retry):
        b = _run(["shell", "pidof " + PKG], to=20)
        t = b.decode("utf-8", "replace").strip()
        if t and "offline" not in t and t.split()[0].isdigit():
            _PIDC["v"], _PIDC["t"] = int(t.split()[0]), now
            return _PIDC["v"]
        # ★ 兜底：Android 15 上 pidof 有时读不到（进程名可见性限制），
        #   但 `ps -A -o PID,NAME` 一定能看到。实测 pidof 返回空而 ps 有值。
        b = _run(["shell", "ps -A -o PID,NAME"], to=25)
        for ln in b.decode("utf-8", "replace").splitlines():
            if PKG in ln and ":xg_vip" not in ln:
                for tok in ln.split():
                    if tok.isdigit():
                        _PIDC["v"], _PIDC["t"] = int(tok), now
                        return _PIDC["v"]
        time.sleep(1.0)
    return None


def alive(p):
    return pid() == int(p)


def maps(p, strict=True):
    """[(lo, hi, perm, name), ...]；必须 su 才能读别的进程 maps。

    ★ code-audit A6（2026-11-16）：旧版**失败与「0 个段」都返回 []**，调用方
      （ui_component._rw_segs / hp_fast.heap_candidates / klass_index）把空的
      maps 当成「这个进程真的一段都没有」，于是扫描零次循环、报「未找到」——
      和「adb 挂了」完全同形。现在：
        · 命令失败 / 输出无法解析出任何段 ⇒ raise RuntimeError（带原因）
        · strict=False 时退回 []（给「探活」这类确实不在乎原因的调用方）
      真正的「0 段」在活进程里不可能出现（至少要有 vdso/stack），所以
      「解析出 0 段」按失败处理是安全的。
    """
    ok, raw = _run_ex(["exec-out", _A_SU("cat /proc/%d/maps" % int(p))], to=25)
    txt = (raw or b"").decode("utf-8", "replace")
    rows = []
    for ln in txt.splitlines():
        m = re.match(r"([0-9a-f]+)-([0-9a-f]+)\s+(\S{4})\s+\S+\s+\S+\s+\S+\s*(.*)$", ln.strip())
        if m:
            rows.append((int(m.group(1), 16), int(m.group(2), 16),
                         m.group(3), m.group(4).strip()))
    if rows:
        return rows
    why = ("adb 返回失败或空输出" if not ok
           else "输出 %d 字节但解析出 0 个映射段（su 权限？进程已退出？）"
                % len(raw or b""))
    if not strict:
        print("[addr] ⚠ maps(%d) 无结果：%s（strict=False，按空段返回）"
              % (int(p), why), flush=True)
        return []
    raise RuntimeError("addr_live.maps: 读不到 /proc/%d/maps —— %s" % (int(p), why))


def module_base(p, soname="libil2cpp.so", rows=None):
    """某个 .so 的加载基址（取该文件首个映射段起点）。

    ★ 2026-11-14 加：`SecFVector3.Decrypt` 里的 adrp/ldr 立即数是
      **相对 so 基址**的 RVA，要还原静态字段必须先把基址算出来。
      ASLR 每次重启都变，不能用缓存。
    """
    rows = rows if rows is not None else maps(p)
    best = None
    for lo, hi, perm, nm in rows:
        if nm and nm.endswith("/" + soname):
            # 同名文件的所有段里，取地址最小的那个作为基址
            if best is None or lo < best:
                best = lo
    return best


# ★ code-audit P1#17（2026-11-16）：rd() 短读/失败计数器（节流打印，供排查）。
_RD_BAD = {"n": 0, "short": 0, "last": None, "t": 0.0}


def rd_bad():
    """rd() 的失败统计：{"n":短读次数, "short":累计缺字节, "last":最近原因}。"""
    return dict(_RD_BAD)


def _rd_note(addr, want, got, why):
    _RD_BAD["n"] += 1
    _RD_BAD["short"] += max(0, want - got)
    _RD_BAD["last"] = why
    _now = time.time()
    if _RD_BAD["n"] == 1 or (_now - _RD_BAD["t"]) > 30.0:
        _RD_BAD["t"] = _now
        print("[addr] ⚠ rd(%#x, %d) 只读到 %d 字节：%s（累计 %d 次短读）"
              % (addr, want, got, why, _RD_BAD["n"]), flush=True)


def rd(p, addr, ln):
    """读 [addr, addr+ln)；**优先 nrtread 快通道**，失败退回 toybox dd。

    ★★★ 2026-11-15 修（老板：「已经在训练营，启动没有做通用适配」）
    ══════════════════════════════════════════════════════════════════
    原实现**只走 dd**：

        b = _run(["exec-out", "su -c 'toybox dd if=/proc/PID/mem ...'"])

    每读一个 CHUNK（8 MB）就 fork 一个 toybox 进程。实测代价：
        1522 MB / 8 MB = 190 次 dd ≈ **86 秒 / 趟**

    而 `locate()` 要**扫两趟**：
        ① `scan_pass`      找 sig9 候选     86 s
        ② `find_ptrs`      定向反查 actor   86 s
        ⇒ 合计 **172 s**，再加锚点校验/枚举，实测 **>280 s 仍未完成**。
    面板表现为：永远停在「定位中（首次可能要 2~3 分钟）」，而且
    「2~3 分钟」这个提示**本身就不准** —— 真实耗时远超。

    现在走 nrtread 的 `block()`（协议 `W`，process_vm_readv），
    实测 **1 ms / 次**，同样 8 MB 分块。

    ⚠️ **必须限流**（历史实测的坑，见 `_fast()` docstring）：
        `process_vm_readv` 连续读 89 个分散小段、累计 187 MB 后，
        17 秒会被 libzyte 判死（进程被杀）。
        所以这里累计超过 `_FASTSCAN_MAX_MB` 就**主动退回 dd**，
        让内核侧的压力均摊到两种通道上，避免触发反调试。
    ══════════════════════════════════════════════════════════════════
    """
    out = bytearray()
    off = 0
    _why = None          # ★ P1#17：短读/失败的原因，None 表示读满了
    while off < ln:
        n = min(CHUNK, ln - off)
        a = addr + off
        got = None

        # ---- 通道 A：nrtread 快通道（限流） ----
        #   ★ 用 `block_bin`（协议 `B`），**不是** `block`（协议 `W`）。
        #     `W` 是 hex dump 调试命令，设备侧硬限 `len > 4096 → ERR args`
        #     （nrtread.c:106），而且 hex 编码有 2 倍膨胀 + snprintf 开销。
        #     `B` 是二进制块读，上限 256 KB，源码注释写明「扫大段内存时
        #     B 快一个数量级」。
        if _FASTSCAN["mb"] < _FASTSCAN_MAX_MB:
            try:
                r = _fast()
                if r is not None:
                    got = bytearray()
                    _o = 0
                    while _o < n:
                        _k = min(MAXBIN, n - _o)
                        _blk = r.block_bin(a + _o, _k)
                        if not _blk:
                            got = None
                            break
                        got += _blk
                        _o += len(_blk)
                        if len(_blk) < _k:
                            break
                    if got is not None and len(got) >= n:
                        _FASTSCAN["mb"] += n / 1048576.0
                        _FASTSCAN["n"] += 1
                        out += bytes(got[:n])
                        off += n
                        continue
            except Exception as e:
                # ★ P1#17：原来这里 `except Exception: got = None` 完全无声，
                #   快通道坏了和「这段内存读不出来」混为一谈（症状是扫描
                #   静默变慢/命中变少，日志里没有任何线索）。原因记进 _why。
                got = None
                _why = "快通道异常 %s: %s" % (type(e).__name__, e)

        # ---- 通道 B：toybox dd（原路径，兜底） ----
        skip, pre = a // PAGE, a % PAGE
        cnt = (n + pre + PAGE - 1) // PAGE
        b = _run(["exec-out",
                  _A_SU("/system/bin/toybox dd if=/proc/%d/mem bs=%d "
                        "skip=%d count=%d 2>/dev/null"
                        % (int(p), PAGE, skip, cnt))], to=120)
        if not b:
            _why = _why or ("dd 无输出（addr=%#x n=%d；进程已退出或 su dd 失败）"
                            % (a, n))
            break
        b = b[pre:pre + n]
        out += b
        off += len(b)
        if len(b) < n:
            _why = _why or ("dd 短读 %d/%d @ %#x" % (len(b), n, a))
            break
    if _why is not None:
        # ★ P1#17：显式失败 —— 短读绝不再静默（调用方自己判 len 之前先看到它）
        _rd_note(addr, ln, len(out), _why)
    return bytes(out)


# ★★★ 2026-11-15：rd() 快通道的限流计数器
#   累计读超阈值就退回 dd，避免 process_vm_readv 连续大读被反调试判死
#   （历史实测：187 MB / 17 s 被杀）。每趟 locate 开始时由 locate() 重置。
_FASTSCAN = {"mb": 0.0, "n": 0}
_FASTSCAN_MAX_MB = float(os.environ.get("KH_FASTSCAN_MB") or "512")
# nrtread 二进制块读的单块上限（device/nrtread.c: #define MAXB 256*1024）
MAXBIN = 256 * 1024


# ══════════════════════════════════════════════════════════════════════
# ★★★ code-audit A1（2026-11-16）：**设备侧毒值过滤**（全项目最深的静默失效）
# ══════════════════════════════════════════════════════════════════════
# 症状（docs/CODE_AUDIT_1116.md §4 A1、§8 P0#1）：
#   device/nrtread.c:74  if (vm_read(...) != 4) v = 0x7BADBAD;
#   device/nrtread.c:93  v = -12345.0f
#   这两个值是「这条读失败」的**标记**，不是数据。旧版 Python 侧只判
#   len(b)==8 / ==4 就 unpack，于是毒值变成合法 int/float 流进下游：
#     · runtime/fld_scan.py:60 SENT = -12345.0（事后猜哨兵）
#     · runtime/pos_live.py:185、runtime/dashboard.py:268-269（同上猜法）
#     · 产物 models/live_hitbox.json 里 opp.pos=[129686445.0302, ...]
#       —— 129686445 就是毒值量级的垃圾，被当成世界坐标画了框
#   修法（**不改设备协议**，只在 Python 侧判定）：
#     命中毒值 ⇒ 该次读判为「读不到」，返回 None（与「读到 0」三态可分），
#     并计数 _TOX_HITS，可用 toxic_hits() 取。绝不把毒值当数据返回。
# ══════════════════════════════════════════════════════════════════════
TOXIC_I32 = 0x7BADBAD                  # 129686445（device/nrtread.c:74；审计报告写的 207477933 是算错的，0x7BADBAD 只有 7 位十六进制）
TOXIC_F32 = -12345.0                   # device/nrtread.c:93
# -12345.0 若被写成 Q32.32 定点的 int64（f64() 读的是 int64 / 2^32）
TOXIC_Q32 = int(TOXIC_F32 * (1 << 32))  # = -53021371269120（实测 py 算得，勿手抄）
# ★ 还有一种**半毒值**形态（这是产物里真实出现过的那个）：
#   models/live_hitbox.json 的 opp.pos=[129686445.0302, ...] —— 129686445 ==
#   0x7BADBAD，正是 int64 的**高 32 位**是一次失败的 i32 读（低 32 位是别的数）。
#   f64() 把它除以 2^32 就得到 129686445.0302 这个「合法坐标」。必须两半都查。

_TOX_HITS = {"n": 0, "q64": 0, "i32": 0, "fq64": 0, "fast_i32": 0, "q32": 0}


def toxic_hits():
    """本期命中的设备毒值统计；n > 0 ⇒ 有「读失败」曾被当数据用。"""
    d = dict(_TOX_HITS)
    try:
        import nrtread as _NR
        d["nrtread"] = _NR.toxic_hits()
    except Exception:
        d["nrtread"] = None
    return d


def _tox_hit(what):
    """记一次毒值命中（节流打印：第 1/2/8/32 次 + 每 256 次）。"""
    _TOX_HITS["n"] += 1
    _TOX_HITS[what] = _TOX_HITS.get(what, 0) + 1
    n = _TOX_HITS["n"]
    if n in (1, 2, 8, 32) or n % 256 == 0:
        print("[addr] ⚠ 读到设备毒值（%s）累计 %d 次 —— 该地址读失败，"
              "已判为「读不到」而不是数据" % (what, n), flush=True)


def _is_toxic_i32(v):
    """是不是设备毒值（有符号/无符号两种形态都认）。"""
    return v is not None and (v == TOXIC_I32 or v == -TOXIC_I32)


def q64(p, a):
    """读 int64；短读或**设备毒值** → None（A1：毒值不是数据）。"""
    b = rd(p, a, 8)
    if len(b) != 8:
        return None
    v = struct.unpack("<q", b)[0]
    if v == TOXIC_I32 or v == -TOXIC_I32 or v == TOXIC_Q32:
        _tox_hit("q64")
        return None
    return v


def i32(p, a):
    """读 int32；短读或**设备毒值** → None（A1）。"""
    b = rd(p, a, 4)
    if len(b) != 4:
        return None
    v = struct.unpack("<i", b)[0]
    if _is_toxic_i32(v):
        _tox_hit("i32")
        return None
    return v


def f64(p, a):
    """读 Q32.32 定点；None（短读/毒值）原样返回 None（A1）。"""
    v = q64(p, a)
    if v is None:
        return None
    f = v / SC
    if f == TOXIC_F32:
        _tox_hit("f64")
        return None
    # ★ A1 半毒值：int64 的任一半 == 0x7BADBAD ⇒ 那半是一次失败的 i32 读。
    #   实测产物 models/live_hitbox.json 的 opp.pos=129686445.0302 就是
    #   (0x7BADBAD << 32) / 2^32 —— 高半是毒值，除完就变成「合法坐标」。
    u = v & 0xFFFFFFFFFFFFFFFF
    if (u & 0xFFFFFFFF) == TOXIC_I32 or (u >> 32) == TOXIC_I32:
        _tox_hit("f64")
        return None
    return f


def kname(p, obj):
    """类名（obj+0x00 klass → klass+0x10 → char* name）。仅排障用。"""
    if not obj or obj < 0x1000:
        return None
    k = q64(p, obj)
    if not k or k < 0x1000:
        return None
    a = q64(p, k + 0x10)
    if not a or a < 0x1000:
        return None
    b = rd(p, a, 48)
    if not b:
        return None
    z = b.find(b"\0")
    if z <= 0:
        return None
    t = b[:z]
    return t.decode("ascii") if all(32 <= c < 127 for c in t) else None


def il2cpp_str(p, obj):
    if not obj:
        return None
    b = rd(p, obj + 0x10, 4)
    if len(b) < 4:
        return None
    n = struct.unpack("<i", b)[0]
    if not (0 < n < 96):
        return None
    b = rd(p, obj + 0x14, n * 2)
    if len(b) < n * 2:
        return None
    return b.decode("utf-16-le", "replace")


# ---------------------------------------------------------------- 步骤 1
def sig9_buf(base, buf, absmax=40.0):
    """在一段原始字节里找 sig9 指纹，返回 [(hit_addr, x, z), ...]。"""
    n = len(buf) // 8
    if n < 40:
        return []
    w = np.frombuffer(buf[:n * 8], dtype="<i8")
    if len(w) % 2:
        w = w[:-1]
    vals, flags = w[0::2], w[1::2]
    m = min(len(vals), len(flags))
    vals, flags = vals[:m], flags[:m]
    K = m - 8
    if K < 1:
        return []
    ok = flags[0:K] == 1
    for t in range(1, 9):
        ok &= flags[t:t + K] == 1
    A, B = vals[0:K], vals[1:1 + K]
    ok &= (A == vals[3:3 + K]) & (A == vals[6:6 + K])
    ok &= (B == vals[2:2 + K]) & (B == vals[5:5 + K]) & (B == vals[8:8 + K])
    ok &= (vals[4:4 + K] == 0) & (vals[7:7 + K] == 0)
    ok &= A != B
    if not ok.any():
        return []
    idx = np.nonzero(ok)[0]
    a_v, b_v = A[idx] / SC, B[idx] / SC
    g = (np.abs(a_v) < absmax) & (np.abs(b_v) < absmax)
    idx, a_v, b_v = idx[g], a_v[g], b_v[g]
    return [(base + int(i) * 16, float(x), float(z))
            for i, x, z in zip(idx.tolist(), a_v.tolist(), b_v.tolist())]


def rw_segs(p, rows=None, min_mb=0.5, skip_mb=SKIP_SEG_MB):
    """匿名 rw 段。按大小升序（小段对象密度高，先扫省时间）。

    ★ code-audit A6（2026-11-16）：rows 为 None 时走 maps(p)（失败会 raise）；
      rows 为空列表时**不再是「合法结果」** —— 活进程至少有若干 rw 段，筛完
      0 段只有两种可能：maps 本身是坏的，或筛选口径（min_mb/skip_mb）把所有段
      都排掉了。两者都会让 scan_pass 零次循环、随后报「未找到」，与「真的没有
      候选」同形。这里显式 warn（不 raise：locate() 之后还有自己的
      NotInBattle 语义要保留）。
    """
    rows = rows if rows is not None else maps(p)
    out = []
    for lo, hi, perm, nm in rows:
        if not perm.startswith("rw"):
            continue
        if nm and not nm.startswith("["):
            continue
        mb = (hi - lo) / 1048576.0
        if mb < min_mb or mb > skip_mb:
            continue
        out.append((lo, hi))
    out.sort(key=lambda t: t[1] - t[0])
    if not out:
        print("[addr] ⚠ rw_segs(%d)：%d 个映射段筛出 0 个可扫 rw 段"
              "（min_mb=%g skip_mb=%g）—— 接下来必然「扫 0 段就报未找到」，"
              "这不是「没有候选」，是「没有可扫的段」"
              % (int(p), len(rows), min_mb, skip_mb), flush=True)
    return out


def all_rw_segs(p, rows=None, min_mb=0.5):
    """**全部** rw 段（含 >SKIP_SEG_MB 的大段、含具名段），按大小升序。

    ★ 2026-11-19 P0（MuMu / Android 15，pid 28582 实测，决定性证据）
    ══════════════════════════════════════════════════════════════════
    `rw_segs()` 会排掉两类段：名字不以 `[` 开头的**具名段**、以及
    **>SKIP_SEG_MB(64 MB)** 的大段。实测这两类段里恰好装着真 actor 的
    KHTransform，于是只扫 rw_segs 的口径时永远凑不出锚点：

      rw_segs 口径    589 段 / 1306 MB → sig9 **4 个**，指针反查 **0 命中**
      全部 rw>=1 MB   454 段 / 4582 MB → sig9 **8 个**，反查命中
                      **8 个 is_actor=True**（.cap/sig9_all_1117.log）

    被排掉的 24 段 / 3411 MB 主要是：
      [anon:dalvik-LinearAlloc] 2 段 2048 MB / <anon> 5 段 657 MB /
      [anon:dalvik-main space] 2 段 384 MB / [anon:Mem_0x20000000] 127 MB /
      /memfd:jit-cache 2 段 64 MB / /dev/ashmem/gralloc-buffer 7 段 56 MB …

    代价：扫 4582 MB ≈ 104 s、反查 ≈ 107 s。**只在定位失败路径上付**，
    成功路径仍走 rw_segs（1306 MB / 36 s）。历史注释里担心的「扫大段被
    TP 杀进程」在这次实测中**没有发生**（游戏 pid 全程存活）。
    ══════════════════════════════════════════════════════════════════
    """
    rows = rows if rows is not None else maps(p)
    out = []
    for lo, hi, perm, nm in rows:
        if not perm.startswith("rw"):
            continue
        if (hi - lo) / 1048576.0 < min_mb:
            continue
        out.append((lo, hi))
    out.sort(key=lambda t: t[1] - t[0])
    if not out:
        print("[addr] ⚠ all_rw_segs(%d)：%d 个映射段筛出 0 个 rw 段（min_mb=%g）"
              % (int(p), len(rows), min_mb), flush=True)
    return out


def scan_pass(p, segs, verbose=True, addr_lo=None, addr_hi=None,
              early_stop=0):
    """单趟扫描：只产出 sig9 候选（**不建全量指针索引**）。

    ★★★ 2026-11-14 三次修正 —— 指针索引策略彻底改掉
    ══════════════════════════════════════════════════════════════════
    历史两次踩坑：

    ① 硬编码堆区间（已修）
       原代码写死 `0x7a00_0000_0000 ~ 0x7bff_ffff_ffff`（上个会话的堆区间）。
       本会话 ASLR 换成 `0x7322..~0x7324..`，候选 transform 全被排除，
       于是 `[ptr] 查表命中 0 处` → `锚点候选 0` → `ensure()` FAIL。

    ② 放宽成全地址空间（更糟，已废弃）
       把区间改成 maps 实际上下界后，**每个段里绝大多数 8 字节值都落进区间**
       （堆指针密度极高），索引项从 2777 条暴涨到千万级，
       扫描 1403 MB 直接不收敛（实测 400 s 超时仍未完成）。

    ③ 现行方案（正确）
       两阶段解耦：
         · `scan_pass` 只找 sig9 候选 → 通常 5~15 个，成本 = 一次全扫
         · `find_ptrs_to` 拿这十几个地址去第二趟定向反查
           （`np.isin` 只比十几个值，比全量索引快得多，且内存 O(1)）

    实测代价：sig9 94 s + 定向反查 94 s ≈ 188 s，稳定收敛。
    ══════════════════════════════════════════════════════════════════

    ★★★ 2026-11-15 新增 early_stop（老板：「面板无数据，通用性没解决」）
    ══════════════════════════════════════════════════════════════════
    `locate()` 只需要 **1~2 个** sig9 锚点就能顺着
    `anchor → moveCom+0xb0 → scene → +0xc8 PM → m_playerList` 枚举出全部
    actor（见 locate() docstring 步骤③④）。但原来 scan_pass 会把 621 个段
    / 1608 MB **全部扫完**（实测 94 s），扫完才开始用第一个候选 —— 纯浪费。

    `early_stop=N`（N>0）：一旦累计命中 >= N 个候选就立刻返回。
    实测训练营：命中 2 个只需扫 9~40 MB，**耗时从 94 s 降到 0.5~3 s**。

    安全前提：锚点必须能顺着指针链枚举出全部 actor。这个前提在
    locate() 步骤③（m_playerList）已经成立，所以早停不影响正确性；
    若早停后枚举失败，locate() 会带着 allow_scan 重试全量。
    ══════════════════════════════════════════════════════════════════

    返回 (sig9_pts, {})
        sig9_pts  : [(hit_addr, x, z), ...]      transform 候选
        第二项恒为空 dict（保留签名兼容；指针反查改用 `find_ptrs_to`）
    """
    t0, pts, used = time.time(), [], 0.0
    for si, (lo, hi) in enumerate(segs):
        a = lo
        while a < hi:
            n = int(min(CHUNK, hi - a))
            b = rd(p, a, n)
            if not b:
                a += n
                continue
            nb = len(b) - (len(b) % 16)
            if nb >= 16:
                pts.extend(sig9_buf(a, b))
            a += max(nb, 16)
            used += n / 1048576.0
        if verbose and (si % 40 == 0 or si == len(segs) - 1):
            print("   [scan] %d/%d 段  sig9=%d  已扫 %.0f MB  %.1fs"
                  % (si + 1, len(segs), len(pts), used,
                     time.time() - t0), flush=True)
        if early_stop and len(pts) >= early_stop:
            if verbose:
                print("   [scan] 已命中 %d 个，提前结束（扫了 %.0f MB / %.1fs）"
                      % (len(pts), used, time.time() - t0), flush=True)
            break
        if not alive(p):
            print("   [scan] 进程消失，中止")
            break
    if verbose:
        print("[scan] 完成：sig9 %d / %.0f MB / %.1fs"
              % (len(pts), used, time.time() - t0), flush=True)
    return pts, {}


def find_ptrs(p, values, segs, verbose=True, index=None):
    """找「值 ∈ values」的 u64 位置。给了 index 就直接查表（0 ms）。"""
    vals = [int(v) for v in values if v]
    if not vals:
        return []
    if index is not None:
        out = []
        for v in set(vals):
            out.extend(index.get(v, ()))
        if verbose:
            print("[ptr] 查表命中 %d 处" % len(out))
        return out
    pats = np.array(sorted(set(vals)), dtype=np.uint64)
    hits, t0 = [], time.time()
    for lo, hi in segs:
        a = lo
        while a < hi:
            n = int(min(CHUNK, hi - a))
            b = rd(p, a, n)
            if not b:
                a += n
                continue
            nb = len(b) - (len(b) % 8)
            if nb >= 8:
                w = np.frombuffer(b[:nb], dtype="<u8")
                for i in np.nonzero(np.isin(w, pats))[0]:
                    hits.append(a + int(i) * 8)
            a += max(nb, 16)
        if not alive(p):
            break
    if verbose:
        print("[ptr] 命中 %d 处 / %.1fs" % (len(hits), time.time() - t0), flush=True)
    return hits


def _load():
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(st):
    """写缓存。**必须带上当前 pid**。

    ★★★ 2026-11-15 修（老板：「面板无数据，通用性没解决」的根因之一）
    ══════════════════════════════════════════════════════════════════
    `locate()` 返回的字典里**没有 pid 字段**（它只填 self/opp/scene）。
    而 `_load()` / `_valid()` / `ensure()` 全靠 `d.get("pid") == 当前pid`
    判断缓存能否复用。于是：
        locate() → _save(st)  → 缓存里 pid=None
        → 下次启动 ensure() → pid 不等 → NeedScan → 又扫 145 s
    **每一局都要重扫，永远复不上缓存** —— 这就是「无数据/一直定位中」。

    修法：保存时无条件写入当前 pid（fast 缓存优先，零 adb）。
    ══════════════════════════════════════════════════════════════════
    """
    d = os.path.dirname(CACHE)
    if d:
        os.makedirs(d, exist_ok=True)
    if not st.get("pid"):
        try:
            st["pid"] = pid(fast=True) or pid(soft=True)
        except Exception:
            pass
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CACHE)


def _valid(p, st):
    """缓存有效性。四道判据，全部实测过。

    ══════════════════════════════════════════════════════════════════
    ★★★ 2026-11-14 修（老板报的「换人失效」核心）
    ══════════════════════════════════════════════════════════════════
    **旧实现要求 self 和 opp 两侧同时有效，否则整个缓存判为失效。**

    但换对手时实际发生的是：
        · `self.actor` **完全没变**（还是自己，同一个对象）
        · 只有 `opp.actor` 被换掉（旧对手 actor 被回收）
    ⇒ 旧逻辑判「缓存失效」→ `ensure()` 走 `locate()` 全量扫 1.3 GB（145 s）
      → 面板卡死 2 分半。而实际上只需 `fast_relocate()` 710 ms 就能枚举出
      新的对手。

    修法：**分级返回**。判据对象分开：
        · self 有效 = 整个缓存可用（坐标/场景都对）
        · opp 无效   = 只标记"对手待重定位"，由调用方走 fast_relocate
      这样换人时不再掉进全量定位。

    返回值改成三态（保持向后兼容，仍可当 bool 用）：
        True       两侧都有效
        "self"     self 有效、opp 失效（**换人了，需 fast_relocate**）
        False      整体失效（需全量定位）
    ══════════════════════════════════════════════════════════════════

    原有四道判据（保留）：
      ① transform 坐标在合理范围
      ② actor 地址有效
      ③ actor+0x298 (motionCom) 非 0 —— 真 actor 一定有运动组件
      ④ timeline 的 total/frame 自洽
    """
    if not st or st.get("pid") != p:
        return False

    # ══════════════════════════════════════════════════════════════════
    # ★★★ 2026-11-15 性能（老板：「非常卡顿，帧率和采样率也低」）
    # ══════════════════════════════════════════════════════════════════
    # `_valid()` 一次做 **13 次 RPC**（side_ok×2 各 3 次 + 自身 7 次）。
    # 而 `AL.read(st=None)` / `H.read(st=None)` 每拍都会调 `ensure()`
    # ⇒ 每拍白烧 13 × 0.67 ms ≈ **8.7 ms**。
    # 实测 `AL.read` 22 次 RPC / 14.7 ms 里，**13 次来自 `_valid`**。
    #
    # 修法：**节流缓存**。
    #   · 同一 (pid, self.actor, opp.actor, tf) 的组合，600 ms 内只校验一次
    #   · 只缓存 `True`（校验通过）—— 失败必须每拍重校验，不能让面板卡在坏状态
    #   · **actor 一变立刻失效** ⇒ 换忍者仍然毫秒级察觉（不受节流影响）
    #
    # 为什么安全：`_valid` 的唯一目的是发现「actor 被换 / 场景重建」。
    #   而换人**必然**伴随 actor 指针变化，键一变就 miss，立刻真校验。
    #   场景重建也会连带换 pid 或 actor。on 600 ms 只是「同一 actor 稳定播放」时
    #   不重复确认同一件事。
    # ══════════════════════════════════════════════════════════════════
    _key = (_PIDC.get("v"), (st.get("self") or {}).get("actor"),
            (st.get("opp") or {}).get("actor"),
            (st.get("self") or {}).get("tf"),
            (st.get("opp") or {}).get("tf"))
    _now = time.time()
    _cv = _VCACHE.get("k")
    if _cv is not None and _cv == _key and (_now - _VCACHE["t"]) < 0.6:
        _VCACHE["hit"] += 1
        return True

    def side_ok(side):
        d = st.get(side) or {}
        tf = d.get("tf")
        if not tf:
            return False
        # ★★★ 2026-11-15：全部 nowait=True —— **_valid 绝不许退回 dd**。
        #   `_valid()` 是 144 Hz 采样线程每 0.5 s 都会调的判据；
        #   里面任一 `_fq64` 走 dd 就是 120 s × 4 重试。
        #   原来 8 个 _fq64 ⇒ 最坏 65 分钟 ⇒ 面板卡死、进程被杀。
        #   现在快通道读不到就返回 None，`_valid` 判「这拍无效」，
        #   下一拍照常再试，绝不阻塞线程。
        # ① transform 坐标在合理范围
        q = _fq64(p, tf + TF_POS, nowait=True)
        if q is None or abs(q / SC) > 60:
            return False
        a = d.get("actor")
        if not a:
            return False
        # ③④ timeline 自洽（motionCom 非 0 + total/frame 范围合理）
        mc = _fq64(p, a + ACTOR_MOTION, nowait=True)
        if not mc or mc < 0x1000:
            return False
        tl = _fq64(p, mc + MOTION_TIMELINE, nowait=True)
        if not tl or not tl > 0x1000:
            return False
        v = _fast_read_i32(p, [tl + TL_TOTAL, tl + TL_FRAME])
        if not v or len(v) != 2:
            return False
        total, frame = v
        if not (1 <= total <= 400 and 0 <= frame <= total + 8):
            return False
        return True

    s_ok = side_ok("self")
    o_ok = side_ok("opp")

    # ★★★ 2026-11-15 新增判据⑤：**actor 身份校验**（老板：「换忍者不能立刻恢复」）
    # ══════════════════════════════════════════════════════════════════
    # 上面四道判据全是「**地址还能读出合理值**」。但换忍者时旧 actor 只是
    # 从 playerList 摘掉，**内存还没被覆盖** —— 四道判据照样全部通过，
    # `_valid` 返回 True ⇒ ensure 命中缓存 ⇒ 面板**永远用旧 actor 画框**
    # ⇒ 换人后无框表 / 坐标冻在旧位置。这正是「不能立刻恢复」的机制。
    #
    # 权威判据在结构里现成的：
    #     scene + SCENE_PM   → KHPlayerManager
    #       + PM_MAIN(0x80)  → m_mainPlayer  **我方唯一权威指针**
    #       + PM_LIST(0x70)  → m_playerList  对手必须在里面
    # 只要 m_mainPlayer ≠ 缓存里的 self.actor，就是换人了 ⇒ 返回 "self"
    # ⇒ ensure 走 fast_relocate（16 ms 重新枚举 playerList）。
    #
    # 成本：3~5 次快通道读 ≈ 1~2 ms（全程 nowait，**零 adb 零 dd**）。
    # 只比较「三级指针全部读到非 0 值」的情况；任一级读不到（快通道抖动）
    # 就不下结论，沿用 s_ok/o_ok 的结果 —— 绝不因一次读取失败误判成换人。
    # ══════════════════════════════════════════════════════════════════
    sc = st.get("scene")
    if sc and sc > 0x1000:
        pm = _fq64(p, sc + SCENE_PM, nowait=True)
        if pm and pm > 0x1000:
            main = _fq64(p, pm + PM_MAIN, nowait=True)
            sa = (st.get("self") or {}).get("actor")
            if main and main > 0x1000 and sa and main != sa:
                # 我方 actor 换了（换忍者 / 重开一局）⇒ 只需重枚举
                return "self"
            # 对手身份校验：opp.actor 必须仍在 playerList 里
            oa = (st.get("opp") or {}).get("actor")
            if oa and oa > 0x1000 and s_ok and o_ok:
                lst = _fq64(p, pm + PM_LIST, nowait=True)
                items = _fq64(p, lst + 0x10, nowait=True) if lst and lst > 0x1000 else 0
                _nv = _fast_read_i32(p, [lst + 0x18]) if lst and lst > 0x1000 else None
                n = _nv[0] if _nv else 0
                if items and items > 0x1000 and 0 < n < 32:
                    still = False
                    for i in range(n):
                        if _fq64(p, items + 0x20 + i * 8, nowait=True) == oa:
                            still = True
                            break
                    if not still:
                        # 旧对手已被移出列表 ⇒ 换人了
                        return "self"

    if s_ok and o_ok:
        # ★ 2026-11-15：写入节流缓存（下次 600 ms 内直接命中）
        _VCACHE["k"], _VCACHE["t"] = _key, _now
        return True
    # ★★★ 2026-11-15 修（老板：「换忍者仍然不能立刻恢复」）
    # ══════════════════════════════════════════════════════════════════
    # 原来只写了 `s_ok and not o_ok` 一种半边失效的情形（换对手）。
    # 但老板换的是**我方忍者** —— 实际结果是
    #     s_ok=False（自己的 actor 被回收重建）
    #     o_ok=True （对手好好的）
    # 落不进任何一个分支 → 返回 False → ensure 认为是「场景失效」
    # → 走全量 locate 145 s / 或抛 NeedScan 交后台
    # ⇒ 表现就是「换忍者不能立刻恢复」。
    #
    # 关键事实：**换忍者时 scene 完全不变**（KHBattleScene 是同一对象），
    # 变的只是 playerList 里的 actor。所以任意一侧失效都只需
    # fast_relocate（16 ms 重新枚举 playerList），绝不需要全量扫。
    # ══════════════════════════════════════════════════════════════════
    if s_ok or o_ok:
        # 任一侧还活着 ⇒ scene 必然有效 ⇒ 只需重新枚举 playerList
        return "self"
    return False



# ══════════════════════════════════════════════════════════════════════
# ★★★ 2026-11-16：from_tf() —— 从 sig9 命中地址 O(1) 反推 actor
# ══════════════════════════════════════════════════════════════════════
TF_OWNER = 0x10      # KHTransform + 0x10 = owner KHPlayerActor 反指针


def from_tf(p=None, verbose=False):
    """从 models/transform.json 的 sig9 地址反推 self/opp actor（**零扫描**）。

    ★ 为什么需要（2026-11-16 实测，必读）
    ──────────────────────────────────────────────────────────────────
    `locate()` 步骤② 假设「actor 与 tf 在同一个堆段」，先扫 tf 所在段找
    `u64 == tf`。**在 1.80.80.8 这个假设不成立**：实测 tf 所在段 44 MB 里
    **0 个** u64 等于 tf（actor 在另一个段，见 prog/addr_bootstrap.py 输出）。
    于是定位只能落到全量 1.3~2.2 GB 扫描 —— 而 process_vm_readv 大读会招
    腾讯 TP（am_crash Native SIGSEGV，pid 2121 → 29888 实测）。

    权威判据就在结构里：
        KHTransform + 0x10  →  owner KHPlayerActor   （反向指针）
        KHPlayerActor + 0x50 →  该 KHTransform        （正向指针，恒成立）
    两次独立印证：self / opp 两侧 kname 都是 'KHPlayerActor'，且
    扫 actor 的 0x00..0x400 **只有 0x50 一个槽 == tf**。

    成本：4 次快通道读（<2 ms），零扫描、零 adb。

    返回与 `ensure()` 同构的 st（含 pid/self/opp/scene/pm/how）；
    transform.json 缺失或 pid 不符时返回 None。
    """
    st_tf = _load_tf_sides()
    if not st_tf:
        return None
    if p is None:
        # ★ code-audit A3/P1#14（2026-11-16）：原来是
        #     p = st_tf.get("pid") or _PIDC.get("v") or pid(soft=True)
        #   和 _load_tf_sides() 的口径**相反**（那边是真实 pid 优先），于是
        #   「缓存里的旧 pid」会先落到 p 上，下面 :999 的 pid 校验就变成
        #   「缓存 vs 自己」恒成立 —— 校验形同不存在。真实 pid 优先。
        p = pid(soft=True) or st_tf.get("pid") or _PIDC.get("v")
    if not p:
        return None
    if st_tf.get("pid") and int(st_tf["pid"]) != int(p):
        if verbose:
            print("[tf] transform.json 的 pid=%s ≠ 当前 %s，跳过"
                  % (st_tf.get("pid"), p), flush=True)
        return None

    def one(tf):
        a = q64(p, tf + TF_OWNER)
        if not a or a < 0x1000:
            return None
        if kname(p, a) not in ("KHPlayerActor",):
            return None
        got = q64(p, a + ACTOR_TF)
        if not got or got != tf:
            return None
        if kname(p, tf) != "KHTransform":
            return None
        return {"actor": a, "tf": tf,
                "resID": il2cpp_str(p, q64(p, a + ACTOR_RESID) or 0),
                "collider": q64(p, a + ACTOR_COLLIDER) or 0,
                "model": q64(p, a + ACTOR_MODEL) or 0,
                "kname": "KHPlayerActor"}

    s = one(st_tf["self"]) if st_tf.get("self") else None
    o = one(st_tf["opp"]) if st_tf.get("opp") else None
    if not s:
        if verbose:
            print("[tf] self 侧 tf=%#x 反指针不自证" % (st_tf.get("self") or 0),
                  flush=True)
        return None

    scene = scene_of(p, s["actor"])
    pm = q64(p, scene + SCENE_PM) if scene else 0
    empty = {"actor": 0, "tf": 0, "resID": None, "collider": 0, "model": 0}

    # ★★★ 2026-12-08 补（本轮实测真 bug）：transform.json 里的 opp_t 会**过期**。
    #   实测 pid=11750 这一局：opp_t=0x784253fad900 的 +0x10 owner 读出来是 0
    #   （那个 KHTransform 已经被 GC/重开了），于是 opp 自证必然失败 →
    #   hb_live 打出「敌 None/None」「dist 2.2e8」「hp 0.000/0.000」，面板上
    #   对方整个人消失。但 PM_LIST 里明明有 2 个 KHPlayerActor：
    #       self 0x784253de3540 resID=90464
    #       opp  0x784258e3c000 resID=90106_p  ← 在的，只是 tf 缓存过期
    #   → 所以 opp 自证失败时不要认命，顺着 scene→pm→m_playerList 枚举一遍，
    #     取「不是 mainPlayer」的第一个真实 actor。这条路走的是指针关系，
    #     完全不依赖 transform.json 的 opp_t，也就不会因为缓存过期而瞎。
    if not o and pm:
        try:
            main = q64(p, pm + PM_MAIN) or 0
            for cand in list_of(p, q64(p, pm + PM_LIST) or 0, cap=16):
                if not cand or cand == s["actor"] or cand == main:
                    continue
                _tf = q64(p, cand + ACTOR_TF) or 0
                if not _tf:
                    continue
                if kname(p, cand) != "KHPlayerActor":
                    continue
                if kname(p, _tf) != "KHTransform":
                    continue
                o = {"actor": cand, "tf": _tf,
                     "resID": il2cpp_str(p, q64(p, cand + ACTOR_RESID) or 0),
                     "collider": q64(p, cand + ACTOR_COLLIDER) or 0,
                     "model": q64(p, cand + ACTOR_MODEL) or 0,
                     "kname": "KHPlayerActor", "how": "playerList"}
                break
        except Exception:
            o = None
    # ★ code-audit A4/P1#15（2026-11-16）：原来 opp 失败完全静默 ——
    #   `"n_actors": 2 if o else 1` + `"opp": o or dict(empty)`，下游看到的是
    #   「这一帧只有一个 actor」而不是「opp 没自证成功」，于是「对面没人」和
    #   「读不到对面」同形（enemy 距离/HP 全部走 actor=0 安静分支）。
    #   现在：失败就说出原因，并把原因写进 st 让上游能区分。
    opp_why = None
    if not o:
        _tf_opp = st_tf.get("opp")
        if not _tf_opp:
            opp_why = "transform.json 无 opp_t（对面缺席或上次没采到）"
        else:
            opp_why = ("opp tf=%#x 自证失败（owner 不是 KHPlayerActor / 反指针"
                       " 不回指 / kname 不是 KHTransform，或读到设备毒值）") % int(_tf_opp)
        print("[tf] ⚠ opp 侧未自证：%s → n_actors=1（这只是「读不到对方」，"
              "不等于「场上只有一个 actor」）" % opp_why, flush=True)
    st = {"t": time.time(), "pid": p, "how": "from_tf(transform.sig9)",
          "n_actors": 2 if o else 1, "scene": scene, "pm": pm or 0,
          "self": s, "opp": o or dict(empty)}
    if opp_why:
        st["opp_why"] = opp_why
    if verbose:
        print("[tf] ★ 零扫描定位成功 self=%#x(%r) opp=%#x(%r) scene=%#x pm=%#x"
              % (s["actor"], s["resID"], (o or {}).get("actor") or 0,
                 (o or {}).get("resID"), scene or 0, pm or 0), flush=True)
    return st


def _load_tf_sides():
    """读 models/transform.json → {pid, self: tf_addr, opp: tf_addr}。

    兼容三种写法：`self_t` 是 sig9 **命中地址**（dd_sig9，需 −TF_SIG_OFF），
    `self_t` 直接是 tf，或 `tf` / `self.tf`（addr_live 自己的缓存格式）。
    """
    d = _load()
    # ★ 2026-11-16 修（第 2 次同形状）：原来是
    #     _cur = int(d.get("pid")) or None;  _cur = _cur or int(pid())
    #   缓存里有 pid 就永远不问真实 pid —— 游戏重启后缓存还是旧 pid，
    #   transform.json（已更新）反被判「pid 不符」跳过，from_tf 退回旧缓存
    #   必然自证失败。**真实 pid 优先，缓存只兜底。**
    _cur = None
    try:
        _cur = int(pid())
    except Exception:
        _cur = None
    if not _cur:
        try:
            _cur = int(d.get("pid") or 0) or None
        except Exception:
            _cur = None

    # ── 一、transform.json 优先 ────────────────────────────────────
    # ★ 2026-11-16 修：原来第一段无条件返回 addr_live 自己的缓存，
    #   而那份缓存**没有 pid 校验** —— 游戏重启（29888 → 2497）后
    #   from_tf 读到上一次的 tf，自证必然失败，白等 10.5 s。
    #   transform.json 由 prog/locate2.py --write 每次重定位后覆写，
    #   带 pid 字段，是这一层唯一有身份的信息源。
    t = None
    try:
        with open(os.path.join(os.path.dirname(CACHE), "transform.json"),
                  "r", encoding="utf-8") as f:
            t = json.load(f)
    except Exception:
        t = None

    out = {}
    if t and (_cur is None or int(t.get("pid") or 0) == _cur):
        if t.get("self_t") or t.get("tf"):
            _off = 0 if t.get("tf") or not t.get("probe") else TF_SIG_OFF
            for side, k in (("self", "self_t"), ("opp", "opp_t")):
                v = t.get(k)
                if not v:
                    continue
                try:
                    out[side] = (int(v, 16) if isinstance(v, str) else int(v)) - _off
                except Exception:
                    continue
            out["pid"] = t.get("pid")
            if out.get("self"):
                return out
            out = {}

    # ── 二、退回 addr_live 自己的缓存 ───────────────────────────────
    # ★ code-audit A2/P1#13（2026-11-16）：原来这里的注释是「pid 会由 from_tf
    #   的自证拦住」—— 但自证依赖 q64/kname 读到诚实的数据，而设备侧读失败是
    #   用 0x7BADBAD / -12345 这种**合法数值**表达的（A1）。也就是说自证
    #   本身可能被毒值骗过，这一档就变成了「无 pid 校验的裸缓存」。
    #   修法：与第一档同一口径 —— 已知当前 pid 且缓存 pid 不符 ⇒ 直接丢。
    if d.get("self") and isinstance(d.get("self"), dict) and d["self"].get("tf"):
        _dpid = 0
        try:
            _dpid = int(d.get("pid") or 0)
        except Exception:
            _dpid = 0
        if _cur is not None and _dpid and _dpid != _cur:
            print("[tf] addr_live 缓存的 pid=%s ≠ 当前 %s，丢弃该档"
                  % (d.get("pid"), _cur), flush=True)
            return {}
        out = {"pid": d.get("pid"), "self": d["self"].get("tf"),
               "opp": (d.get("opp") or {}).get("tf")}
        return out
    return out if out else {}


def ensure(force=False, verbose=True, allow_scan=True):
    """拿当前 pid 的有效地址表；pid 变了就自动重定位。

    ★★★ 2026-11-15 新增 allow_scan（老板：「重连要像启动一样瞬间」）
    ══════════════════════════════════════════════════════════════════
    调用方如果跑在 **UI/采样线程** 里，必须传 `allow_scan=False`。

    因为 ensure() 的最后一档是 `locate()` —— **全量扫 1.3 GB ≈ 145 s**。
    启动时这是可以接受的（启动本来就要等），但**重连时不行**：
    采样线程陪着扫 145 s ⇒ 画面定格，正是老板报的「卡死」。

    allow_scan=False 时，走到末档直接抛 `NeedScan`，调用方：
        · 采样线程：把状态标成「需全量定位」，画面继续用旧 st 跑
        · 后台线程：真正去扫（可以慢慢来，不挡画面）
    这样「异常重连」的最坏耗时被硬性锁在
        _valid(4ms) → fast_relocate(16ms) → NeedScan(立即抛)
    即 **20 ms 以内**，与启动命中缓存完全同一量级。
    ══════════════════════════════════════════════════════════════════
    """
    # ★★★ 2026-11-15 修（老板：「换忍者仍然不能立刻恢复」）
    # ══════════════════════════════════════════════════════════════════
    # 原来这里是无条件 `p = pid()` —— **ensure 的第一行就可能走 adb**，
    # 最坏 180 s（pidof 20s×2 + ps 25s×2）。
    # 换忍者那一刻 adb 抖一下 → pidof 返回空 → 这里直接抛 RuntimeError
    # → 恢复流程当场退出 → **fast_relocate（16 ms）一次机会都没有**。
    # 日志实测（_hud_fix.log:4920→5340，卡了 63 秒）：
    #     [hud] 触发恢复（bad=1）
    #     Thread-1 → hud.py:451 → addr_live.py:595 p = pid()
    #     → _run(["shell","pidof ..."], to=20) → _run(["shell","ps -A"], to=25)
    #     [hud] 恢复异常：游戏进程不在（pidof 空）
    # 修法：先读缓存（零 adb）；缓存空才做一次 soft 探测（~7 s 上限）。
    # ══════════════════════════════════════════════════════════════════
    p = _PIDC["v"]
    if p is None:
        p = pid(soft=True)
    if p is None:
        raise RuntimeError("游戏进程不在（pidof 空）")
    c = _load()
    # ★ 2026-11-13 修：必须调 _valid()，不能只查坐标。
    #   原来这里内联了「transform 能读出合理值」这一条，而 GC 后的失效地址
    #   残留坐标照样读得出 -2.54 这种正常值 → 永不重定位 → 面板永久「无判定框数据」。
    #   _valid() 额外查 motionCom 非 0 + 类名仍以 KH 开头，能识别出来。
    # ★★★ 2026-11-14 修（换人失效收尾）
    #   _valid() 已改三态：True / "self" / False。
    #   注意 "self" 是 **truthy**，绝不能写成 `if _valid(...)` ——
    #   否则换人时直接命中缓存，opp 永远是旧的。
    if not force:
        _v = _valid(p, c)
        if _v is True:
            c["_reused"] = True
            return c
        # ★★★ 2026-11-16：**零扫描路径优先**
        # ══════════════════════════════════════════════════════════════════
        # `models/transform.json` 里 prog/locate2.py 写下的 sig9 命中地址，
        # 配合 `KHTransform+0x10 → owner KHPlayerActor` 反指针，4 次读就能
        # 拿全 self/opp/scene/pm。
        #
        # 为什么必须放在这里（而不是靠下面的 locate()）：
        #   locate() 步骤②假设「actor 与 tf 同段」，先扫 tf 所在段找
        #   `u64 == tf`。**1.80.80.8 上该假设不成立** —— 实测 tf 所在段
        #   44 MB 里 0 个指针命中（actor 在别的段）。于是定位只能落到全量
        #   1.3~2.2 GB 扫描，而 process_vm_readv 大读会招腾讯 TP：
        #       12:08:18 am_crash Native crash SIGSEGV (pid 2121 → 29888)
        #   这条零扫描路径把「启动/重连」成本从 145 s + 崩溃风险
        #   压到 <3 ms 且完全不碰内存扫读。
        #
        # 失败（transform.json 缺失 / pid 不符 / 反指针不自证）时静默继续，
        # 保持原三级路径（_valid → fast_relocate → locate）不变。
        # ══════════════════════════════════════════════════════════════════
        _ft = None
        try:
            _ft = from_tf(p, verbose=verbose)
        except Exception:
            _ft = None
        if _ft:
            _ft["pid"] = p
            _save(_ft)
            return _ft
        if _v == "self":
            # 换人场景：self 没变、opp 被换掉。
            # 只重新枚举 playerList（实测 710 ms），**不许**扫全量（145 s）。
            fr = fast_relocate(p, c, verbose=verbose)
            if fr and fr.get("self", {}).get("actor") and fr["self"].get("tf"):
                fr["pid"] = p
                _save(fr)
                if verbose:
                    print("[addr] 换人：快速重定位成功（opp=%s）"
                          % (fr.get("opp", {}).get("resID")), flush=True)
                return fr
            # ★★★ 2026-11-15：换忍者瞬间 playerList 未就绪 → 不走 145 s 全量，
            #   保持 scene 待下一拍（详见下面同名分支的说明）。
            _sc = c.get("scene")
            _pm = _fq64(p, _sc + SCENE_PM, nowait=True) if _sc else 0
            # ★★★ 2026-11-15 关键补充：**必须验证 scene 自身还有效**。
            # ══════════════════════════════════════════════════════════════
            # 老板换忍者后日志连报 6 次：
            #     [hud] 恢复完成 self=None(0x0) opp=None(0x0) reused=None
            # 原因就在这里：换忍者会**销毁并重建 KHBattleScene**，
            # 旧 scene 指针已失效。但 `_sc + SCENE_PM` 读到的是**旧内存残留值**
            # （GC 后没被覆盖，恰好是个合法地址）⇒ `_pm > 0x1000` 成立
            # ⇒ 走占位分支 ⇒ 永久「换人中」⇒ 永远画不出框。
            #
            # 判据：占位只在「scene → pm → m_mainPlayer **能读到真指针**」
            # 时成立。连 m_mainPlayer 都读不到，就不是「未就绪」，
            # 而是 scene 已失效 ⇒ 必须走 NeedScan 让后台全量重定位。
            # ══════════════════════════════════════════════════════════════
            _mn = _fq64(p, _pm + PM_MAIN, nowait=True) if _pm and _pm > 0x1000 else 0
            if _pm and _pm > 0x1000 and _mn and _mn > 0x1000 and not allow_scan:
                ph = dict(c)
                ph.update({"t": time.time(), "pid": p, "pm": _pm,
                           "how": "pending(换人中)", "_pending": True,
                           "self": {"actor": 0, "tf": 0, "resID": None,
                                    "collider": 0, "model": 0},
                           "opp": {"actor": 0, "tf": 0, "resID": None,
                                   "collider": 0, "model": 0}})
                if verbose:
                    print("[addr] 换人中：playerList 未就绪，保持 scene 待下一拍",
                          flush=True)
                return ph
            if verbose:
                print("[addr] 换人：快速重定位失败，退回全量定位", flush=True)

    # ★★★ 快速路径（2026-11-13，老板要求「重定位 2 秒内」）
    #   pid 没变、scene 还在 → 只需重新枚举 playerList（~0.3 s），
    #   不用扫 1.3 GB 内存（145 s）。换对手 / 重开一局都走这条。
    #
    # ★★★ 2026-11-14 修（老板报「换密卷后卡死」）
    # ══════════════════════════════════════════════════════════════════
    # 原来的条件要求 **self 和 opp 两侧 tf 都有效** 才接受快速结果：
    #     if fr["self"].get("tf") and fr.get("opp", {}).get("tf"):
    # 但换密卷 / 换人的瞬间，opp 侧会短暂无效（actor 正在重建）。
    # 条件不满足 → 直接掉进下面 `locate()` 全量扫 1.3 GB = **145 s**，
    # 采样线程被堵死 → 面板卡死。日志实证：
    #     [hud] ok=False 检查缓存 valid=False
    #     [hud] 缓存失效 → 重新定位（约 2.5 min）
    #     [hud] ... | None/None | ... | !!ok=False      ← 卡在这
    #
    # 修法：**只要 self 有效就接受**，opp 允许暂时为空。
    #       opp 为空时 hit_live 会给出空框（不崩），下一拍 fast_relocate
    #       自然会把新 opp 补上。绝不为了 opp 去扫全量。
    # ══════════════════════════════════════════════════════════════════
    if c.get("pid") == p and c.get("scene"):
        fr = fast_relocate(p, c, verbose=verbose)
        if fr and fr.get("self", {}).get("actor") and fr["self"].get("tf"):
            fr["pid"] = p
            _save(fr)
            if verbose:
                _o = fr.get("opp") or {}
                print("[addr] 快速重定位成功（self=%s opp=%s）"
                      % (fr["self"].get("resID"), _o.get("resID") or "无"),
                      flush=True)
            return fr
        # ★★★ 2026-11-15 修（老板：「换忍者仍然不能立刻恢复」）
        # ══════════════════════════════════════════════════════════════════
        # 换忍者瞬间 playerList 可能**还没重建完**（mainPlayer/列表短暂为空），
        # fast_relocate 这时必然失败。
        # 旧逻辑：失败 → 一路落到 `raise NeedScan` → 面板每 0.15 s 抛一次，
        #   同时 `_spawn_locate()` 反复被调（日志实测连抛 9 次）。
        #   而真正的恢复其实只要 1~2 拍（几十 ms）后就能成功。
        #
        # 新逻辑：**不在采样线程里抛**，返回一个「占位 st」：
        #   · 保留 scene/pm/pid（下一次 fast_relocate 全靠这三个）
        #   · self/opp 置空（hit_live 会画空框，不崩）
        #   · 打 _pending 标记，调用方据此显示「换人中…」而不是报错
        # 下一拍 `_valid` 自然再判一次，一次成功就彻底恢复。
        # 只有 **scene 都读不到**（真的换场景/退到主城）才抛 NeedScan。
        if c.get("scene") and not allow_scan:
            _sc = c.get("scene")
            _pm = _fq64(p, _sc + SCENE_PM, nowait=True) if _sc else 0
            # ★ 同上：必须 scene→pm→m_mainPlayer 三级全通才是「未就绪」。
            #   只有 pm 能读出值 ⇒ scene 已失效 ⇒ 落到 NeedScan 走后台全量。
            _mn = _fq64(p, _pm + PM_MAIN, nowait=True) if _pm and _pm > 0x1000 else 0
            if _pm and _pm > 0x1000 and _mn and _mn > 0x1000:
                ph = dict(c)
                ph.update({"t": time.time(), "pid": p,
                           "pm": _pm, "how": "pending(换人中)",
                           "_pending": True,
                           "self": {"actor": 0, "tf": 0, "resID": None,
                                    "collider": 0, "model": 0},
                           "opp": {"actor": 0, "tf": 0, "resID": None,
                                   "collider": 0, "model": 0}})
                if verbose:
                    print("[addr] 换人中：playerList 未就绪，保持 scene 待下一拍",
                          flush=True)
                return ph
        if verbose:
            print("[addr] 快速重定位失败（self 也没拿到），退回全量定位",
                  flush=True)

    if not allow_scan:
        # ★ 调用方在采样/UI 线程里，绝不能在这里扫 145 s。
        #   立即抛，让调用方把「需全量定位」交给后台线程。
        raise NeedScan("需全量定位（scene/pid 已变），采样线程不可扫")
    if verbose and c.get("pid") == p:
        print("[addr] 缓存 pid 命中但结构失效 → 全量定位", flush=True)
    if verbose:
        print("[addr] 开始动态定位 pid=%d（约 2~3 min）" % p, flush=True)
    st = locate(p, verbose=verbose)
    st["pid"] = p
    _save(st)
    return st




def fast_relocate(p, st=None, verbose=False):
    """快速重定位：从已知 scene 重新枚举双方 actor（~0.3 s）。

    ══════════════════════════════════════════════════════════════════
    为什么需要（2026-11-13，老板实测「换对手后要等 2.5 分钟」）
    ══════════════════════════════════════════════════════════════════
    换对手 / 重开一局时，`KHBattleScene` 本身**不变**（实测 scene 地址
    完全一致），变的只是 `KHPlayerManager.m_playerList` 里的 actor。
    但 `locate()` 会重新扫 1.3 GB 内存（145 s）—— 完全没必要。

    快速路径：
        st["scene"] → +0xc8 KHPlayerManager
          → +0x80 m_mainPlayer   = self
          → +0x70 m_playerList   = 全部 player（含 opp）
    实测 245 ms（6 次 RPC），比全扫快 590 倍。

    返回新的 st（含 self/opp），失败返回 None（调用方退回 locate）。
    """
    st = st if st is not None else _load()
    sc = st.get("scene")
    if not sc or sc < 0x1000:
        return None
    pm = _fq64(p, sc + SCENE_PM, nowait=True)
    if not pm or pm < 0x1000:
        return None
    main = _fq64(p, pm + PM_MAIN, nowait=True)
    if not main:
        return None

    # 枚举 playerList（含 self 与 opp）
    # ★★★ 2026-11-15 修（老板报「异常状态重连慢」）
    #   原来这里用 `i32()` 和 `q64()` —— 两者都走 dd 通道，
    #   **每次读 fork 一个 toybox 进程 ≈ 40~110 ms**。
    #   实测：i32 93 ms、q64×2 223 ms、il2cpp_str×2 375 ms
    #   ⇒ fast_relocate 全程 710 ms，其中 690 ms 全是 dd 开销。
    #   全部换快通道（read_i32 批量）后：i32 0.8 ms、q64×2 2.4 ms、
    #   _fstr×2 3 ms ⇒ 预计 **< 30 ms**，与「启动即连」同量级。
    cands = []
    lst = _fq64(p, pm + PM_LIST, nowait=True)
    if lst and lst > 0x1000:
        items = _fq64(p, lst + 0x10, nowait=True)
        _nv = _fast_read_i32(p, [lst + 0x18])
        n = _nv[0] if _nv else None
        if items and n and 0 < n < 32:
            for e in (_fq64(p, items + 0x20 + i * 8, nowait=True) for i in range(n)):
                if e and e > 0x1000:
                    cands.append(e)
    if main not in cands:
        cands.append(main)

    def rec(a):
        # ★ 全部走快通道：motion_of / q64 / il2cpp_str 都走 dd（每次 40 ms），
        #   4 个 actor × 6 次 = 1 s 以上。这里用 _fq64 + _fast_read_i32 批量。
        tf = _fq64(p, a + ACTOR_TF, nowait=True)
        if not tf or tf < 0x1000:
            return None
        mc = _fq64(p, a + ACTOR_MOTION, nowait=True)
        if not mc or mc < 0x1000:
            return None
        tl = _fq64(p, mc + MOTION_TIMELINE, nowait=True)
        if not tl or tl < 0x1000:
            return None
        v = _fast_read_i32(p, [tl + TL_TOTAL, tl + TL_FRAME])
        if not v or len(v) != 2:
            return None
        total, frame = v
        if not (1 <= total <= 400 and 0 <= frame <= total + 8):
            return None
        return {"actor": a, "tf": tf,
                "resID": _fstr(p, _fq64(p, a + ACTOR_RESID, nowait=True) or 0, nowait=True),
                "collider": _fq64(p, a + ACTOR_COLLIDER, nowait=True),
                "model": _fq64(p, a + ACTOR_MODEL, nowait=True)}

    self_r = opp_r = None
    for a in cands:
        r = rec(a)
        if not r:
            continue
        if a == main:
            self_r = r
        elif opp_r is None:
            opp_r = r
    if not self_r:
        return None
    if not opp_r:
        # 只有一个玩家（单人训练场/加载中）：opp 留空
        opp_r = {"actor": 0, "tf": 0, "resID": None, "collider": 0, "model": 0}

    out = dict(st)
    out.update({"t": time.time(), "how": "fast_relocate(scene)",
                "scene": sc, "pm": pm, "self": self_r, "opp": opp_r,
                "elapsed": 0.0, "n_actors": len(cands)})
    if verbose:
        print("[addr] 快速重定位：scene=%#x self=%#x(%s) opp=%#x(%s)"
              % (sc, self_r["actor"], self_r.get("resID"),
                 opp_r["actor"], opp_r.get("resID")), flush=True)
    return out


def is_actor(p, obj, want_tf=None):
    """★ 硬过滤：判断 obj 是不是真的 KHActor 子类实例（不依赖类名）。

    判据（2026-11-13 训练营实测得出）：
      1) obj 首 8 字节是 klass 指针，且 klass 的 name 以 "KH" 开头
         —— 排除掉「候选正好落在 transform 字段里」这类假命中
      2) obj+0x50 指向一个 **KHTransform 实例**（该对象首 8 字节是 klass，
         且那个 klass 的 name == "KHTransform"）
      3) 若给了 want_tf，则必须相等

    ★ 为什么必须做这一步：sig9 命中 4 个 transform，其中 3 个是「transform
      自己内部的 m_lastPosition / m_displayPosition 引用」—— 它们的 −0x50
      位置读出来的 obj+0x50 恰好等于 **KHTransform 的 klass 指针**
      （0x7ab2627d85e0），而不是指向自身。不做这个过滤就会把 4 个假候选
      当 actor，然后 motion 全部 probe 失败。
    """
    if not obj or obj < 0x1000:
        return False
    nm = kname(p, obj)
    if not nm or not nm.startswith("KH"):
        return False
    tf = q64(p, obj + ACTOR_TF)
    if not tf or tf < 0x1000:
        return False
    if want_tf is not None and tf != want_tf:
        return False
    tnm = kname(p, tf)
    return tnm == "KHTransform"


def motion_of(p, actor):
    """actor → {clip, frame, total, clip_total, motion_com, timeline}；结构自证。

    ★ 验证链（不依赖 klass 名）：
        motionCom + 0x38 -> MotionTimeline
        timeline  + 0x38   m_totalframes (int32)
        timeline  + 0x3c   m_currentframe (int32)
        timeline  + 0x20   m_clipData
        clipData  + 0x10   name(il2cpp String) / +0x20 totalframes
      判据：1 <= total <= 400 且 0 <= frame <= total+8。
    """
    mc = q64(p, actor + ACTOR_MOTION)
    if not mc or mc < 0x1000:
        return None
    tl = q64(p, mc + MOTION_TIMELINE)
    if not tl or tl < 0x1000:
        return None
    b = rd(p, tl + TL_TOTAL, 8)
    if len(b) < 8:
        return None
    total, frame = struct.unpack("<ii", b)
    if not (1 <= total <= 400 and 0 <= frame <= total + 8):
        return None
    clip = q64(p, tl + TL_CLIP)
    name, ctotal = None, None
    if clip and clip > 0x1000:
        name = il2cpp_str(p, q64(p, clip + CLIP_NAME))
        ctotal = i32(p, clip + CLIP_TOTAL)
        if ctotal is not None and not (1 <= ctotal <= 400):
            ctotal = None
    if not name:
        name = (il2cpp_str(p, q64(p, tl + TL_CLIP_NAME) or 0)
                or il2cpp_str(p, q64(p, mc + MOTION_NAME) or 0))
    return {"clip": name, "frame": frame, "total": total, "clip_total": ctotal,
            "motion_com": mc, "timeline": tl}


def scene_of(p, actor):
    """actor -> m_moveCom(+0x2a0) -> +0xb0 -> KHBattleScene"""
    mv = q64(p, actor + ACTOR_MOVE)
    if not mv or mv < 0x1000:
        return 0
    sc = q64(p, mv + MOVE_SCENE)
    return sc if sc and sc > 0x1000 else 0


def list_of(p, lst, cap=64):
    """List<T>: +0x10 _items, +0x18 _size，元素从 items+0x20 起。"""
    if not lst or lst < 0x1000:
        return []
    items = q64(p, lst + 0x10)
    size = i32(p, lst + 0x18)
    if not items or not size or not (0 < size < cap):
        return []
    return [e for e in (q64(p, items + 0x20 + i * 8) for i in range(size)) if e]


def locate(p, verbose=True):
    """动态定位，四步（2026-11-13 定稿，训练营实测通过）。

    ══════════════════════════════════════════════════════════════════
    ★ 为什么不能只靠 sig9 找 actor
    ══════════════════════════════════════════════════════════════════
    训练营实测：sig9 只命中 1 个（木桩 90098），我方 90421 的 transform
    **完全符合 sig9 形态但没被扫到**（实测 tf=0x7ab19ed3b240 的九槽是
    标准的 A B B A 0 B A 0 B）。原因是我方 transform 落在 >64 MB 的大段里，
    被 SKIP_SEG_MB 跳过了。

    所以改成「**锚点 + 枚举**」：
      ① sig9 只用来锚到**任意一个** actor（木桩通常在小段，容易命中）
      ② 顺着 anchor → moveCom+0xb0 → scene → +0xc8 PM 拿到 KHPlayerManager
      ③ PM+0x70 m_playerList 枚举**全部** actor（这一步是权威的，不依赖扫描）
      ④ PM+0x80 m_mainPlayer 定 self，list 里其余 = opp

    这样只要场上存在任意一个 sig9 可命中的 actor，就能把全部 actor 找齐。
    ══════════════════════════════════════════════════════════════════
    """
    t_all = time.time()
    # ★ 每趟定位重置快通道限流计数（见 rd() 的 _FASTSCAN 注释）
    _FASTSCAN["mb"], _FASTSCAN["n"] = 0.0, 0
    rows = maps(p)
    segs = rw_segs(p, rows)
    if verbose:
        print("[addr] 待扫段 %d 个 / %.0f MB（跳过 >%.0f MB 段）"
              % (len(segs), sum(h - l for l, h in segs) / 1048576.0, SKIP_SEG_MB),
              flush=True)
    # ★ 指针索引区间取「当前进程 maps 的实际上下界」（不写死），
    #   但 scan_pass 已不再建全量索引（见其 docstring ③），
    #   指针反查改为下面 find_ptrs(index=None) 的定向一趟。
    alo = min(lo for lo, hi, perm, nm in rows) if rows else None
    ahi = max(hi for lo, hi, perm, nm in rows) if rows else None
    # ★ early_stop=2：只要 2 个锚点就够枚举全部 actor（见 scan_pass docstring）
    cands, v2a = scan_pass(p, segs, verbose=verbose, addr_lo=alo, addr_hi=ahi,
                           early_stop=2)

    # ★ 补扫：小段里锚点不够时，把 >SKIP_SEG_MB 的大段也扫一遍
    #   实测训练营里我方 transform 落在大段（>64 MB），不补扫就只找到木桩。
    #   代价约 +60 s，只在必要时触发。
    if BIG_SCAN and len(cands) < 3:
        big = [(lo, hi) for lo, hi, perm, nm in rows
               if perm.startswith("rw") and (not nm or nm.startswith("["))
               and (hi - lo) > SKIP_SEG_MB * 1048576]
        big.sort(key=lambda t: t[1] - t[0])
        if big and verbose:
            print("[addr] 小段只命中 %d 个，补扫 %d 个大段 / %.0f MB"
                  % (len(cands), len(big), sum(h - l for l, h in big) / 1048576.0),
                  flush=True)
        if big:
            c2, _ = scan_pass(p, big, verbose=verbose, addr_lo=alo, addr_hi=ahi)
            cands = list(cands) + list(c2)
    # ★★★ 2026-12-07 P0：早停扫「0 个候选」时也必须先试扩段，别直接抛。
    # ══════════════════════════════════════════════════════════════════
    #   实测（雷电 14 / Android 14 / pid 20094 / 训练场在场）：
    #       [addr] 待扫段 456 个 / 1303 MB（跳过 >64 MB 段）
    #       → sig9 无候选 → NotInBattle，**而场上明明有 2 个 actor**
    #   同一台机器上一次（pid 1908）是「有 2 个候选但反查 0 命中」，
    #   走的是下面 1805 的扩段分支，成功了；这次候选本身为 0，
    #   就卡在 1681 的 raise 上，扩段分支根本走不到。
    #   ⇒ 把「候选为 0」也并进同一条扩段路径：段集换成 all_rw_segs
    #     （含 >64 MB 大段与具名段，实测 4825 MB）后 sig9 会出现。
    #     代价 +110 s，只在失败路径付。
    # ══════════════════════════════════════════════════════════════════
    if not cands:
        segs_all0 = all_rw_segs(p, rows)
        if verbose:
            print("[addr] 早停扫 0 个 sig9 候选 → 扩段重扫（%d 段 / %.0f MB）"
                  % (len(segs_all0),
                     sum(h - l for l, h in segs_all0) / 1048576.0), flush=True)
        if segs_all0:
            cands, _v2b = scan_pass(p, segs_all0, verbose=verbose,
                                    addr_lo=alo, addr_hi=ahi, early_stop=0)
    if not cands:
        _mb = sum(h - l for l, h in segs) / 1048576.0
        if not segs:
            # ★ A6/P0#3 同源：先把「没有可扫的段」与「扫了但没有候选」分开
            raise NotInBattle(
                "没有可扫的 rw 段（maps 得到 %d 段，筛完 0 段）—— 这不是"
                "「场上没有 KHTransform」，是「扫描根本没发生」。"
                "检查 su 权限 / pid 是否已变（maps 已在上游报过原因）。"
                % len(rows))
        raise NotInBattle(
            "sig9 无候选（扫了 %.0f MB / %d 段）：当前进程里没有 KHTransform 坐标结构。"
            "最常见原因=游戏停在登录页/主城/加载页，没有进战斗场景。"
            % (_mb, len(segs)))

    tf_addrs = [a - TF_SIG_OFF for a, _, _ in cands]
    if verbose:
        print("[addr] transform 候选 %d" % len(tf_addrs))
        for a, x, z in cands[:16]:
            print("   tf=%#x  x=%+.4f  z=%+.4f" % (a - TF_SIG_OFF, x, z))

    # ---- 步骤 ②：sig9 候选 → 定向反查 actor
    #   ★ index=None ⇒ 走第二趟 np.isin 定向扫描（只比十几个地址，收敛快）。
    #     不要传空 dict —— 那会被当成「查表命中 0 处」直接短路。
    #
    # ★★★ 2026-11-15 优化（老板：「已经在训练营，启动没有做通用适配」）
    # ══════════════════════════════════════════════════════════════════
    # 原来这里直接 `find_ptrs(p, tf_addrs, segs, ...)` —— **全量第二趟**。
    # 实测（游戏重启后、训练营）：
    #     scan_pass  全扫 1480 MB   46.7 s
    #     find_ptrs  全扫 1480 MB   86+ s（还没算完就超时）
    #     ⇒ locate() 总耗时 > 280 s，面板永远「定位中」。
    #
    # 关键观察（实测）：`actor + 0x50` 指向 tf，**actor 和 tf 在同一个堆区域**。
    # 7 个 tf 候选只落在 2 个段里，合计 48.3 MB：
    #     tf=0x71896767b900  seg 16.0 MB
    #     tf=0x71896c45a6c0  seg 32.3 MB
    # 只扫这 2 个段 → 实测 **0.9 s** 命中 1 个 actor。
    #
    # 而 locate() 后续只需**一个**有效锚点就能走
    #     anchor → moveCom+0xb0 → scene → +0xc8 PM → playerList 枚举全部 actor
    # （这正是本函数 docstring 里 ①~④ 的设计意图）。
    # 实测该锚点（resID=9200901 山椒鱼）成功推出
    #     scene=0x71896e9f5420  pm=0x718955a9ca00
    #     playerList n=2 → 90097_p(主控) + 90078_p(对手)   ✔
    #
    # ⇒ 先扫「tf 所在段」，够用就不做全量；不够再退回全量。
    # ══════════════════════════════════════════════════════════════════
    def _near_segs(tfs):
        out = []
        for _lo, _hi, _pm, _nm in rows:
            for _t in tfs:
                if _lo <= _t < _hi:
                    out.append((_lo, _hi))
                    break
        return sorted(set(out))

    def _anchors_for(tfs, segset=None):
        """tf 候选 → 真 actor 锚点。先扫 tf 所在段，0 命中再退回全部可扫段。

        ★ 2026-11-19：`segset` 让调用方换一套段 —— 定位失败要升级到
          `all_rw_segs()`（含大段与具名段），见下面 P0 注释。
        """
        _sg = segs if segset is None else segset
        near = _near_segs(tfs)
        if verbose and near:
            print("[ptr] 先扫 tf 所在段 %d 个 / %.0f MB"
                  % (len(near), sum(h - l for l, h in near) / 1048576.0), flush=True)
        hh = find_ptrs(p, tfs, near, verbose=verbose, index=None) if near else []
        if not hh:
            if verbose:
                print("[ptr] 定向段无命中 → 退回全量反查（%.0f MB）"
                      % (sum(h - l for l, h in _sg) / 1048576.0), flush=True)
            hh = find_ptrs(p, tfs, _sg, verbose=verbose, index=None)
        out = []
        for h in hh:
            cand = h - ACTOR_TF
            if cand <= 0:
                continue
            # ★ 硬过滤：必须是真 KHActor 子类，且 +0x50 真指向一个 KHTransform 实例
            if not is_actor(p, cand, want_tf=q64(p, h)):
                continue
            out.append(cand)
        return sorted(set(out))

    hits = []
    anchors = _anchors_for(tf_addrs)
    if verbose:
        print("[actor] 锚点候选 %d" % len(anchors))

    # ══════════════════════════════════════════════════════════════════
    # ★★★ 2026-11-17 P0（MuMu / Android 15 实测）：
    #     早停的 sig9 候选**可能全是无主 transform**，这时必须重扫全量。
    # ══════════════════════════════════════════════════════════════════
    #   early_stop=2 只保证「凑够 2 个 sig9」，不保证这 2 个属于真 actor。
    #   sig9 匹配的是 KHTransform.m_position 的九槽结构，而
    #   TransformAccessArray / 作业系统的 SoA 缓冲区里也有同形数据 ——
    #   它们没有 actor 指过来，反查必然 0 命中。
    #
    #   实测（MuMu pid 11525，训练营 佐助[侠隐江湖] vs 迪达拉[秽土转生]）：
    #     early_stop=2  → tf=0x70fd5936d480 / 0x70fd594db240  指针反查 **0 命中**
    #                     → 锚点 0 → ENSURE FAIL（旧版就死在这里）
    #     全量扫（1495 MB / 38.6 s）→ 共 4 个 sig9，多出的
    #                     tf=0x710050ba4b40 / tf=0x70fdd0ae6480
    #                     反查命中 actor=0x71004c578540 (resID 90464204)
    #                             与 actor=0x70fddaaa5540 (resID 90248_p, clip di_idle)
    #
    #   ⇒ 早停之后若反查不出锚点，**重扫一次全量 sig9**（而不是像原来那样
    #     只在「指针侧」退回全量 —— 候选集本身是缺的，指针扫多宽都没用）。
    #     代价 +38 s，只在失败路径上付；成功路径完全不变。
    # ══════════════════════════════════════════════════════════════════
    # ══════════════════════════════════════════════════════════════════
    # ★★★ 2026-11-19 P0 第二次修正（MuMu / Android 15，pid 28582 实测）
    #     「重扫全量 sig9」还不够 —— 必须**扩大段集**。
    # ══════════════════════════════════════════════════════════════════
    #   上一版只把 early_stop 从 2 放到 0，段集仍是 rw_segs 那 1306 MB。
    #   实测该口径下全量也只有 **4 个 sig9**，反查 0 命中 → 依旧 ENSURE FAIL：
    #       [scan] 完成：sig9 4 / 1306 MB / 33.5s
    #       [actor] 锚点里 motion 合法的 0 个 → ENSURE FAIL 105.3s
    #   换成 all_rw_segs()（含 >64 MB 大段与具名段，4582 MB）后：
    #       sig9 8 个，反查 10 处 → **8 个 is_actor=True**
    #       （.cap/sig9_all_1117.log / .tmp/lead_sig9_all.py）
    #   ⇒ 失败路径改成「换段集 + early_stop=0 + 重反查」，一步到位，
    #     省掉原来那趟注定 0 命中的 33 s 重扫。
    # ══════════════════════════════════════════════════════════════════
    if not anchors:
        segs_all = all_rw_segs(p, rows)
        if verbose:
            print("[ptr] 早停候选全无主子 → 扩段重扫 sig9"
                  "（%d 段 / %.0f MB，含 >%.0f MB 大段与具名段，early_stop=0）"
                  % (len(segs_all),
                     sum(h - l for l, h in segs_all) / 1048576.0, SKIP_SEG_MB),
                  flush=True)
        cands2, _ = scan_pass(p, segs_all, verbose=verbose, addr_lo=alo,
                              addr_hi=ahi, early_stop=0)
        more = [a - TF_SIG_OFF for a, _x, _z in cands2]
        new_tfs = sorted(set(tf_addrs) | set(more))
        if verbose:
            print("[ptr] sig9 候选 %d 个 → %d 个（扩段新增 %d 个），重新反查"
                  % (len(tf_addrs), len(new_tfs), len(new_tfs) - len(tf_addrs)),
                  flush=True)
        if len(new_tfs) > len(tf_addrs):
            tf_addrs = new_tfs
            anchors = _anchors_for(tf_addrs, segs_all)
            if verbose:
                print("[actor] 扩段后锚点候选 %d" % len(anchors))
        if not anchors and verbose:
            print("[ptr] ⚠ 扩段到全部 rw 段后仍无锚点 —— 可能不在战斗场景"
                  "（登录页/主城/加载页），或 actor 布局变了", flush=True)

    def probe(a):
        m = motion_of(p, a)
        if not m:
            return None
        tf = q64(p, a + ACTOR_TF)
        pos = tuple(f64(p, tf + TF_POS + k * 16) for k in range(3)) if tf else None
        return {"actor": a, "tf": tf, "pos": pos, "motion": m,
                "resID": il2cpp_str(p, q64(p, a + ACTOR_RESID) or 0),
                "collider": q64(p, a + ACTOR_COLLIDER),
                "model": q64(p, a + ACTOR_MODEL)}

    anchor_recs = [r for r in (probe(a) for a in anchors) if r]
    if verbose:
        print("[actor] 锚点里 motion 合法的 %d 个" % len(anchor_recs))

    # ---- 步骤 ③④：从任一锚点走 scene → PM → playerList，枚举全部 actor
    good, scene, pm = [], 0, 0
    for r in anchor_recs:
        sc = scene_of(p, r["actor"])
        if not sc:
            continue
        cand_pm = q64(p, sc + SCENE_PM)
        if not cand_pm or cand_pm < 0x1000:
            continue
        scene, pm = sc, cand_pm
        if verbose:
            print("[addr] scene=%#x  PM=%#x" % (scene, pm))
        seen = set()
        for a in list_of(p, q64(p, pm + PM_LIST), cap=32) + [q64(p, pm + PM_MAIN)]:
            if not a or a in seen:
                continue
            seen.add(a)
            rr = probe(a)
            if rr:
                good.append(rr)
        if good:
            break

    # 枚举失败时退回锚点集
    if not good:
        good = anchor_recs
        if verbose:
            print("[addr] playerList 枚举失败，退回锚点集（%d 个）" % len(good))
    if not good:
        raise RuntimeError("找不到带合法 motion 的 actor（锚点 %d / 指针命中 %d）"
                           % (len(anchors), len(hits)))

    if verbose:
        print("[actor] 最终 actor 集 %d 个：" % len(good))
        for r in good:
            m = r["motion"]
            print("   actor=%#x tf=%#x resID=%r clip=%r frame=%s/%s pos=(%.3f,%.3f,%.3f)"
                  % (r["actor"], r["tf"] or 0, r["resID"], m["clip"],
                     m["frame"], m["total"], *(r["pos"] or (0, 0, 0))))

    # ---- 归属：PM.m_mainPlayer 优先
    self_r, opp_r, how = None, None, None
    main = q64(p, pm + PM_MAIN) if pm else 0
    if main:
        self_r = next((x for x in good if x["actor"] == main), None)
        if self_r:
            others = [x for x in good if x["actor"] != main]
            opp_r = others[0] if others else None
            how = "PM.m_mainPlayer"
    if not self_r:
        def _rid(x):
            try:
                return int(str(x.get("resID") or "0").strip() or 0)
            except Exception:
                return 0
        good.sort(key=_rid, reverse=True)
        self_r = good[0]
        opp_r = good[1] if len(good) > 1 else None
        how = "resID_order"

    def side(r):
        if not r:
            return {"actor": 0, "tf": 0, "resID": None, "collider": 0, "model": 0}
        return {"actor": r["actor"], "tf": r["tf"], "resID": r["resID"],
                "collider": r["collider"], "model": r["model"]}

    out = {"t": time.time(), "how": how, "n_actors": len(good),
           "elapsed": round(time.time() - t_all, 1),
           "scene": scene, "pm": pm,
           "self": side(self_r), "opp": side(opp_r)}
    if verbose:
        print("\n[addr] self actor=%#x tf=%#x resID=%r / opp actor=%#x tf=%#x resID=%r"
              "  (%s, %.1fs)"
              % (out["self"]["actor"], out["self"]["tf"], out["self"]["resID"],
                 out["opp"]["actor"], out["opp"]["tf"], out["opp"]["resID"],
                 how, out["elapsed"]))
    return out


# ---------------------------------------------------------------- 快通道
# ★ 2026-11-13：Reader 与连接 key 都改成 **thread-local**。
#   主循环（默认线程）用 "default"，道具后台线程用 "item" —— 两条独立
#   socket，互不抢锁。共用一条时，任一方卡在 socket 上会让另一方在
#   _LOCK.acquire 上等 2 秒，累积起来就是「跑一段就冻住」。
import threading as _th
_TLS = _th.local()


class _RDict(dict):
    """thread-local 字典：每个线程有自己的 r/pid/tried。"""

    def __init__(self):
        super().__init__()
        object.__setattr__(self, "_l", _th.local())

    def _d(self):
        if not hasattr(self._l, "d"):
            self._l.d = {"r": None, "pid": None, "tried": 0.0,
                         "key": "default"}
        return self._l.d

    def __getitem__(self, k):
        return self._d()[k]

    def __setitem__(self, k, v):
        self._d()[k] = v

    def get(self, k, default=None):
        return self._d().get(k, default)


_RD = _RDict()
# ★ code-audit P0#11（2026-11-16）：快通道失败原因（节流打印用）。
_FAST_ERR = {"t": 0.0, "why": "", "n": 0}


def use_conn(key):
    """切换当前线程使用的 nrtread 连接（"default" / "item"）。

    ★ 2026-11-13：HUD 主循环和道具后台线程共用一条 socket 时，
      任一方卡在 socket 上会让另一方在 _LOCK.acquire 上等 2 秒，
      累积起来就是「跑一段就冻住」。分两条连接后互不影响。
    """
    _RD["key"] = key
    _RD["r"] = None
    _RD["tried"] = 0.0


# ══════════════════════════════════════════════════════════════════════
# ★★★ 2026-12-13：快通道 = **可切换传输层**
# ══════════════════════════════════════════════════════════════════════
# 现场（pid=17475，练习场）实测：
#   · `sock.connect(('127.0.0.1', 9703))` 成功（adb forward 还在），
#     但发 `P` / `R 0x...` / `B 0x...,48` 一律回 **b''（EOF）**；
#   · `adb shell netstat -ltnp` 里只有 `127.0.0.1:9701 nrtact` 在 LISTEN，
#     **9703/9704/9705 没有 daemon**（/data/local/tmp/nrtread 还在，只是没起）；
#   · `/data/local/tmp/nrt.log` 最后一行是 `[nrtread] pid=26336 listening on tcp 9703`
#     —— 那是更早一次会话的残档，进程早没了。
# 后果：actor_live / hit_live / box_live / item_live 全部依赖这里，
#   它们一起静默退化成 "ok=False, why=[]"（判定框那条链因此完全废掉）。
#
# cd_live 早在 2026-12-12 21:1x 就切到 mem_dd_reader（toybox dd /proc/<pid>/mem，
# 不做 ptrace，不踩 libzyte），实测 40×8 MB 连读 pid 不变。它和 nrtread.Reader
# **同签名**（read_i32 / read_u32 / read_f32 / block / block_bin / pid / set_pid）。
# 所以这里用同一个环境变量 `NRT_CHANNEL` 统一口径：
#     NRT_CHANNEL 未设或 !="rpc"  → mem_dd_reader（默认，安全通道）
#     NRT_CHANNEL="rpc"           → nrtread（排障用，需要设备侧 daemon 在跑）
# 实测 dd 通道读 12 个 actor 字段 + 6 个 Q32 分量：**p50 13.7 ms / p90 15.1 ms**
# （ttl=0.15 时 p50 12.6 ms）—— 比 nrtread 的 0.5 ms 慢，但对 10 Hz 采样够用，
# 且**不会让游戏崩**。这是唯一还在的活路。
def _fast_mod():
    """返回当前渠道的模块（nrtread 或 mem_dd_reader），带缓存。"""
    mod = _RD.get("_mod")
    if mod is not None:
        return mod
    if os.environ.get("NRT_CHANNEL", "dd").lower() == "rpc":
        import nrtread as mod
    else:
        import mem_dd_reader as mod
    _RD["_mod"] = mod
    return mod


def _open_fast(key):
    """按当前渠道打开/复用 Reader。"""
    mod = _fast_mod()
    if mod.__name__ == "nrtread":
        return mod.open_reader(key, timeout=2.0)
    # mem_dd_reader 不认 timeout；key 只用做单例分槽
    kw = {}
    if not _RD.get("pid"):
        p0 = _PIDC.get("v")
        if p0:
            kw["pid"] = int(p0)
    return mod.open_reader(key, **kw)


def _reset_fast(key):
    mod = _fast_mod()
    mod.reset_reader(key)


def _fast():
    """nrtread 快通道（0.5 ms/次）。不可用时返回 None，调用方自动退回 dd。

    ★ 为什么要有：dd 通道每读一次要 fork 一个 toybox 进程（~40 ms），
      一次 read() 有 12 个小读 = 2 s，144 Hz 循环根本跑不动。
      nrtread 是常驻进程，走 process_vm_readv，实测 0.5 ms 读 18 个字。

    ★ 触发 TP 的边界：nrtread 只在「少量、离散、小尺寸」读时安全。
      大面积连续段读（>=64 KB 或按段全扫）必须走 dd —— 历史实测
      process_vm_readv 读 89 个分散小段 187 MB 后 17 s 被 libzyte 判死。
      本模块的扫描阶段（scan_pass）固定走 dd，只有稳态 read() 走这里。

    ══════════════════════════════════════════════════════════════════
    ★★★ 2026-11-13 修：**不再每轮校验 pid**
    ══════════════════════════════════════════════════════════════════
    原来这里每次都调 `pid(ttl=5.0)`，而 `pid()` 走 `adb shell pidof`
    （实测 178 ms，**卡住时能到 40 秒**）。在 144 Hz 循环里这等于
    「每 5 秒撞一次可能卡 40 秒的墙」—— 面板表现就是「开头几秒正常，
    之后永久冻住」。

    新策略：
      · 已经连上就直接返回，**零 adb 开销**
      · 只在「读操作抛异常」时才清空重连（见 _fq64 / _fstr / _fast_read_i32）
      · 重连时才问一次 pid；问了也失败就 3 秒后再试
    """
    r = _RD["r"]
    if r is not None:
        return r
    now = time.time()
    if now - _RD["tried"] < 3.0:
        return None
    _RD["tried"] = now
    try:
        # ★★★ 2026-12-13：通道改成可切换（见 _open_fast 的 docstring）
        #   设备侧 nrtread daemon 已经不在了 —— 9703 端口仍被 adb forward 占着，
        #   但 /proc/net/tcp 里只有 9701(nrtact) 在 LISTEN，连上去立刻 EOF，
        #   P / R / B 全部回空 ⇒ actor_live / hit_live / box_live 一起废。
        #   cd_live 早在 2026-12-12 21:1x 就切到了 mem_dd_reader（同一套 API）。
        #   这里对齐同一口径：默认 dd，NRT_CHANNEL=rpc 可回退。
        NR = _fast_mod()
        mod_name = NR.__name__
        # ★★★ 2026-11-13 修（老板报的「跑一段时间粉框还是不打印」）
        #   原来这里调 `pid(ttl=30.0)`，走 `adb shell pidof`（实测 178 ms，
        #   卡住时 **40 秒**）。连接反复坏掉时，后台线程每轮重连都撞一次，
        #   累积成 stuck=13s+ 的长阻塞 → 道具永久读不出来。
        #   修法：**绝不在快通道里走 adb**。
        #
        # ★★★ 2026-11-15 修（老板：「换忍者又没框，要通用方案」）
        # ══════════════════════════════════════════════════════════════
        # 这里原来是：`p = _PIDC.get("v"); if p is None: return None`
        #
        # **这是所有「0 clip / 挖表 33 秒 / 换人无框」的总闸门。**
        #
        # `_PIDC` 只在调用 `pid()` 时被写入。而绝大多数代码路径拿 pid 是
        # 走 `st["pid"]`（`_load()` 读缓存 JSON），**从不调用 pid()**：
        #     · box_autocarve._worker        p 来自 ensure(...) 的入参
        #     · hit_live.side_boxes          p 来自 read() 的 st["pid"]
        #     · box_live_online.live_box     p 来自 _load()["pid"]
        # 于是这些线程的 `_fast()` **永久返回 None**：
        #     · 设了 nowait=True 的 → 直接 None → 逐 clip 跳过 → **0 clip**
        #       （日志实证：`99091_p 0 clip（第 1..14 次，下次重试）`）
        #     · 没设 nowait 的     → 掉进 dd 兜底，每次 fork toybox 40~110 ms
        #       （实测：carve 一个 actor **33 s**，前台只要 1.2 s）
        #
        # 修法（**通用，不做任何 per-call 特殊处理**）：
        #   `_PIDC` 为空时不再直接放弃，而是：
        #     ① 先看 `st["pid"]`（磁盘缓存里就有，零 RPC）
        #     ② 再问设备侧 nrtread 自己 attach 的是谁（协议 `P`，**零 adb**）
        #   两条都是 O(1) 且不碰 adb，所以不会引入阻塞。
        # ══════════════════════════════════════════════════════════════
        p = _PIDC.get("v")
        if p is None:
            p = _pid_from_cache()          # ★ 已带存活校验，死的会返回 None
            if p is not None:
                _PIDC["v"], _PIDC["t"] = p, now
        r = _open_fast(_RD["key"])
        # ★★★ 2026-11-15 修（老板：「已经在训练营，启动没有做通用适配」）
        # ══════════════════════════════════════════════════════════════
        # 原来是：
        #     if p is None:            p = int(r.pid())
        #     elif int(r.pid()) != p:  r.set_pid(p)      ← ★ 危险
        #
        # `set_pid(p)` 会把设备侧 nrtread **强行切到 p**。游戏重启后
        # 缓存里的 p 是旧进程号（2869，已死），这一句就把快通道指向死进程，
        # 之后每次读都失败 → `_fast()` 永久 None → 全退 dd → 面板「定位中」。
        #
        # 正确语义：**设备侧 nrtread 自己 attach 的那个进程才是可信的**
        # （它是常驻的，游戏重启后由它自己重新 attach）。所以：
        #   · 设备侧有 pid 且活着 → 以它为准，顺手修正 _PIDC
        #   · 设备侧 pid 和缓存不一致 → **只信设备侧**，绝不反过来 set_pid
        #   · 设备侧拿不到才退回缓存 pid（且要求存活）
        # ══════════════════════════════════════════════════════════════
        _rp = None
        try:
            _rp = int(r.pid())
        except Exception:
            _rp = None
        if _rp is not None and _rp > 0:
            if _PIDC.get("v") != _rp:
                _PIDC["v"], _PIDC["t"] = _rp, now
            p = _rp
        elif p is None:
            return None
        # ★ 2026-12-13：dd 通道的 pid 是构造时定的，必须显式对齐
        #   （nrtread 由设备侧自己 attach，dd 是我们自己 fork toybox，没有这个兜底）
        try:
            if mod_name == "mem_dd_reader" and int(r.pid()) != int(p):
                r.set_pid(int(p))
        except Exception:
            pass
        _RD["r"], _RD["pid"] = r, p
        return r
    except Exception as e:
        # ★ code-audit P0#11（2026-11-16）：原来这里是 `except Exception:`
        #   → _fast_drop() → return None，把**所有**快通道故障压成同一件事：
        #   「这一轮没有快通道」。而 ConnectionRefused（9703 没起 / adb forward
        #   断了 / 9704 没有 daemon）在真相上完全是另一个问题，它会让**所有**
        #   读退到 dd 兜底（每次 fork toybox 40~110 ms）—— 现场表现是
        #   「读得慢、0 clip、面板定位中」，而日志里一个字都没有。
        #   现在：保留返回值语义（None = 快通道不可用），但把真实原因节流打印。
        _fast_drop()
        _why = "%s: %s" % (type(e).__name__, e)
        _now = time.time()
        if _why != _FAST_ERR["why"] or (_now - _FAST_ERR["t"]) > 30.0:
            _FAST_ERR["why"], _FAST_ERR["t"] = _why, _now
            _FAST_ERR["n"] += 1
            print("[addr] ⚠ 快通道不可用（key=%r）→ %s；本轮退回 dd 兜底"
                  "（读到慢/0 clip 的真正原因在这里，不要只怀疑 pid）"
                  % (_RD.get("key"), _why), flush=True)
        return None


def _pid_alive(p, timeout=3.0):
    """pid 是否**当前真实存活**（零 adb 优先，必要时一次短探测）。

    ★★★ 2026-11-15 新增（老板：「已经在训练营，启动没有做通用适配」）
    ══════════════════════════════════════════════════════════════════
    现场实测（游戏重启后）：

        live pid (pidof)      = 2172
        state.json 里的 pid   = 2869      ← 上一次会话的旧 pid
        _fast()               → None      耗时 2023 ms
        _fq64(2172, 0x1000)   → None      耗时 2001 ms

    原因链：
        `_fast()` 拿 `_pid_from_cache()` 返回的 2869（磁盘缓存，没校验），
        然后执行 `r.set_pid(2869)` —— 命令设备侧 nrtread **attach 一个
        已经不存在的进程** ⇒ 之后每一次 process_vm_readv 都失败
        ⇒ `_fast()` 永久返回 None ⇒ 所有读操作退回 dd（40 ms/次）
        ⇒ 一次 `ensure()` 要读几十次 = 数分钟无输出 ⇒ 面板永远「定位中」。

    这里用 `/proc/<pid>` 判断存活：设备侧 stat 一次，~1 ms，零副作用。
    比 pidof 快得多，也不会因为 adb 抖动而误判。
    ══════════════════════════════════════════════════════════════════
    """
    if not p:
        return False
    try:
        b = _run(["shell", "test -d /proc/%d && echo 1 || echo 0" % int(p)],
                 to=timeout, retry=1)
        return b.strip() == b"1"
    except Exception:
        # 探测本身失败：**不要**当作「死」—— 否则会把好 pid 判死，
        # 退化成全量定位。宁可放过。
        return True


def _pid_from_cache():
    """从磁盘状态缓存里取 pid（**零 RPC、零 adb**）。

    ★ 2026-11-15：`_fast()` 的 pid 兜底来源。
      `state.json` 里 `A._save(st)` 时就写了 `pid`，
      走 `st["pid"]` 的调用方本来就有它，只是没人把它灌进 `_PIDC`。

    ★★★ 2026-11-15 修（老板：「已经在训练营，启动没有做通用适配」）
    ══════════════════════════════════════════════════════════════════
    原实现**直接返回磁盘里的 pid，不做任何存活校验**。

    游戏重启后 state.json 里还是上一局的 2869，而真实进程是 2172。
    这个 2869 被灌进 `_PIDC`、又被 `_fast()` 拿去 `set_pid()`，
    把设备侧 nrtread 引到一个死进程上 —— 快通道从此永久失效，
    所有读退化成 dd，`ensure()` 卡数分钟，面板永远「定位中」。

    修法：**只返回活着的 pid**。死了就当没有（返回 None），
    让 `_fast()` 走「问设备侧 nrtread 自己 attach 的是谁」那条路，
    或让 `ensure()` 正常走重定位。
    ══════════════════════════════════════════════════════════════════
    """
    try:
        st = _load()
        v = st.get("pid")
        if not v:
            return None
        v = int(v)
        if not _pid_alive(v):
            # 缓存里的 pid 已死：清掉，避免反复用它去污染 _PIDC
            try:
                st.pop("pid", None)
                st["_pid_dead"] = v
                _save(st)
            except Exception:
                pass
            return None
        return v
    except Exception:
        pass
    return None


def _fast_drop():
    """快通道出错时调用：丢弃共享 Reader，下次 _fast() 自动重建。

    ★ 为什么必须丢弃：`nrtread` 服务端是**阻塞式串行 accept**（device/nrtread.c
      的 for(;;){ accept(); serve(); close(); }），一旦某条连接进了半死状态，
      服务端会一直等在 serve() 里，后面的连接全部排在 accept 队列。
      客户端不主动断开的话，永久卡住 —— 面板表现就是「开头几秒正常，之后冻住」。
    """
    _RD["r"] = None
    # ★★★ 2026-11-13 修（老板报的「跑一段时间后彻底卡死」）
    #   原来这里写 `_RD["tried"] = time.time()`，而 `_fast()` 里
    #   `if now - _RD["tried"] < 3.0: return None` —— 等于「刚丢弃就 3 秒内
    #   禁止重连」。如果每拍都 drop（连接确实坏了），就**永远重连不上**，
    #   表现为 bg.n 冻结、clip 变 None、彻底卡死。
    #   修法：drop 时把 tried 置为 0（允许立即重连）。
    _RD["tried"] = 0.0
    try:
        _reset_fast(_RD["key"])
    except Exception:
        pass


def _fast_read_q32(p, addr, n):
    """用快通道读 n 个 Q32.32（每分量 = hi int32 + lo int32），返回 [float, ...]。"""
    r = _fast()
    if r is None:
        return None
    try:
        ws = []
        for k in range(n):
            a = addr + k * 16
            ws.append(a + 4)
            ws.append(a)
        v = r.read_i32(ws)
        if len(v) < 2 * n:
            return None
        # ★ A1：毒值过滤 —— hi/lo 任一分量命中 0x7BADBAD ⇒ 整条 Q32.32 判「读不到」
        if any(_is_toxic_i32(x) for x in v[:2 * n]):
            _tox_hit("q32")
            return None
        out = []
        for k in range(n):
            hi, lo = v[2 * k], v[2 * k + 1] & 0xFFFFFFFF
            out.append(hi + lo / 4294967296.0)
        return out
    except Exception:
        _fast_drop()
        return None


def _fq64(p, a, nowait=False):
    """读一个 int64：优先 nrtread（0.5 ms），失败退回 dd（40 ms）。

    ★★★ 2026-11-15：新增 nowait —— **禁止 dd 兜底**
    ══════════════════════════════════════════════════════════════════
    为什么要加（老板实测「面板重启不久就卡死」，日志停在
    `[hud] 触发恢复（bad=1）` 之后再无任何输出）：

    `q64()` 走的是 `rd()` → `_run(to=120, retry=4)`，
    **单次读最坏 4 × 120 s = 480 s**。而 `_valid()` 里调 8 次 `_fq64`：
        8 × 488 s ≈ 65 分钟
    采样线程被整段堵死 → 面板永久卡死，进程最后被系统回收。

    慢通道本来只是**离线/首次定位**用的便利，绝不该出现在
    144 Hz 采样线程或重连路径上。nowait=True 时：
        · 快通道读失败 → 直接返回 None（判定"这拍读不到"）
        · 调用方把 None 当成「缓存暂时不可用」，下一拍再试
    代价是「快通道坏掉时 _valid 恒 False」，但那本来就该重连快通道，
    而不是去 fork 一个最多跑 8 分钟的 toybox。
    ══════════════════════════════════════════════════════════════════
    """
    r = _fast()
    if r is not None:
        try:
            v = r.read_i32([a + 4, a])
            if len(v) == 2:
                # ★ A1：设备毒值不是数据 —— 命中就整条判「读不到」（返回 None）
                if _is_toxic_i32(v[0]) or _is_toxic_i32(v[1]):
                    _tox_hit("fq64")
                else:
                    hi, lo = v[0], v[1] & 0xFFFFFFFF
                    u = ((hi & 0xFFFFFFFF) << 32) | lo
                    _q = u - (1 << 64) if u >= (1 << 63) else u
                    if _q == TOXIC_Q32:
                        _tox_hit("fq64")
                    else:
                        return _q
        except Exception:
            _fast_drop()
    if nowait:
        return None
    return q64(p, a)


def _fstr(p, obj, maxlen=48, nowait=False):
    """读 il2cpp String。★ 全部走 read_i32 快通道（0.5 ms），不用 dd。

    il2cpp String 布局：+0x10 int32 len，+0x14 UTF-16LE 字符。
    字符按 int32 批量读（每 4 B 一个字），一次 RPC 就能拿 48 字符。

    ★ nowait=True → 快通道失败**不退回 dd**（原因见 _fq64 的注释）。
    """
    if not obj or obj < 0x1000:
        return None
    # ★★★ 2026-11-15 性能（老板：「非常卡顿，帧率和采样率也低」）
    #   `_fstr` 原来要 **2 次 RPC**：先读 `+0x10` 的 len，再读字符。
    #   `AL.read` 每拍要解析 2~4 个字符串（clip 名）⇒ 4~8 次 RPC。
    #   修法：**一次批量读 32 个字**，同时拿到 len + 前 30 字符。
    #     il2cpp String: [0x10]=len(int32), [0x14]=UTF-16LE
    #     len 在 0x10、字符从 0x14 起 ⇒ 0x10~0x90 覆盖 len + 62 字符。
    #     一次 read_i32 全部拿回，本地切 len，再解码。
    #   实测：每次 _fstr 2 RPC → **1 RPC**，AL.read 8 → 6 次。
    r = _fast()
    if r is not None:
        try:
            # 覆盖 +0x10（len）+ 0x14 起 30 个 int32（= 60 个 UTF-16 字符）
            _span = 1 + 30
            v = r.read_i32([obj + 0x10 + i * 4 for i in range(_span)])
            if not v or len(v) != _span:
                return None
            ln = v[0]
            if not (0 < ln < maxlen):
                return None
            chars = []
            for x in v[1:]:
                chars.append(x & 0xFFFF)
                if len(chars) < ln:
                    chars.append((x >> 16) & 0xFFFF)
                if len(chars) >= ln:
                    break
            return "".join(chr(c) for c in chars[:ln])
        except Exception:
            _fast_drop()
    if nowait:
        return None
    # dd 兜底（仅离线/启动路径允许）
    ln = i32(p, obj + 0x10)
    if ln is None or not (0 < ln < maxlen):
        return None
    b = rd(p, obj + 0x14, ln * 2)
    if len(b) < ln * 2:
        return None
    return b.decode("utf-16-le", "replace")


def _fast_read_i32(p, addrs):
    r = _fast()
    if r is None:
        return None
    try:
        v = r.read_i32(addrs)
        if len(v) != len(addrs):
            return None
        # ★ A1：毒值元素换成 None（调用方的 `if not v or len(v)!=N` 判据保留，
        #   下游 hp_fast.py:292 / hb_live.py:135 另有 `any(x is None ...)` 兜底）。
        ntox = 0
        for _i, _x in enumerate(v):
            if _is_toxic_i32(_x):
                v[_i] = None
                ntox += 1
        if ntox:
            _tox_hit("fast_i32")
            if len(addrs) <= 8:
                # 少量地址：整批判「读不到」，别让 None 混进下游列表
                return None
        return v
    except Exception:
        _fast_drop()
        return None


def read(st=None, p=None):
    """一次读取：双方坐标 + 朝向 + 当前 clip/帧。

    优先走 nrtread 快通道（实测 ~3 ms 全量），失败退回 dd（~2 s）。
    """
    st = st or ensure(verbose=False)
    p = p or st.get("pid") or pid()
    out = {"pid": p, "ok": True, "src": "dd", "self": {}, "opp": {}}

    # ---- 快通道：双方 pos(3 分量) + dir + timeline(total,frame) 一次批量读
    fast_ok = False
    try:
        addrs, meta = [], []
        for side in ("self", "opp"):
            tf = st[side]["tf"]
            actor = st[side]["actor"]
            mc = _fq64(p, actor + ACTOR_MOTION)
            tl = _fq64(p, mc + MOTION_TIMELINE) if mc else 0
            meta.append({"side": side, "tf": tf, "actor": actor, "tl": tl})
            for k in range(3):
                addrs += [tf + TF_POS + k * 16 + 4, tf + TF_POS + k * 16]
            addrs.append(tf + TF_DIR)
            if tl:
                addrs += [tl + TL_TOTAL, tl + TL_FRAME]
        v = _fast_read_i32(p, addrs)
        if v and len(v) == len(addrs):
            fast_ok = True
            out["src"] = "nrtread"
            i = 0
            for m in meta:
                xyz = []
                for _ in range(3):
                    hi, lo = v[i], v[i + 1] & 0xFFFFFFFF
                    i += 2
                    xyz.append(hi + lo / 4294967296.0)
                d = v[i]
                i += 1
                total = frame = None
                if m["tl"]:
                    total, frame = v[i], v[i + 1]
                    i += 2
                out[m["side"]].update({
                    "pos": tuple(round(x, 4) for x in xyz),
                    "dir": d,
                    "motion": ({"clip": None, "frame": frame, "total": total,
                                "motion_com": None, "timeline": m["tl"]}
                               if total is not None else None),
                })
    except Exception:
        fast_ok = False

    if not fast_ok:
        for side in ("self", "opp"):
            tf = st[side]["tf"]
            actor = st[side]["actor"]
            b = rd(p, tf + TF_POS, 48)
            if len(b) < 48:
                out["ok"] = False
                out[side]["pos"] = None
                continue
            x, h, z = (struct.unpack_from("<q", b, k * 16)[0] / SC for k in range(3))
            out[side].update({
                "pos": (round(x, 4), round(h, 4), round(z, 4)),
                "dir": i32(p, tf + TF_DIR),
                "motion": motion_of(p, actor),
            })

    # clip 名（il2cpp String 需要二次解引用，快通道读不了，单独补）
    for side in ("self", "opp"):
        m = out[side].get("motion")
        if m and m.get("timeline") and not m.get("clip"):
            mc = _fq64(p, st[side]["actor"] + ACTOR_MOTION)
            tl = m["timeline"]
            clip = _fq64(p, tl + TL_CLIP)
            if clip and clip > 0x1000:
                m["clip"] = _fstr(p, _fq64(p, clip + CLIP_NAME))
            if not m.get("clip") and mc:
                m["clip"] = _fstr(p, _fq64(p, mc + MOTION_NAME) or 0)

    s_, o_ = out["self"].get("pos"), out["opp"].get("pos")
    if s_ and o_:
        dx = s_[0] - o_[0]
        # ★★★ 2026-11-14 修：纵深**不做 √2 投影**
        # 资产铁证（<THIRD_PARTY_ROOT>\tools\a5_harness.py）：
        #   BZ_MIN,BZ_MAX = -2.5,-1.0   # 纵深总宽 1.5 米
        #   KEY_UP,KEY_DOWN = 128,256   # 纵深: z减小(里)/z增大(外)
        #   a5_viewer.py:25  # 2.5D 斜视投影: x=横, y=高度, z=纵深(-2.5里/-1.0外)
        # 内存 (x,y,z) 是直白三轴，z 本身就是纵深，乘 √2 会凭空放大 41%。
        dz = s_[2] - o_[2]
        out["dx"] = round(dx, 4)
        out["dep_self"] = round(s_[2], 4)
        out["dep_opp"] = round(o_[2], 4)
        out["hself"] = round(s_[1], 4)
        out["hopp"] = round(o_[1], 4)
        out["dist"] = round((dx * dx + dz * dz) ** 0.5, 4)
    return out


# ---------------------------------------------------------------- CLI
def main():
    if "--show" in sys.argv:
        c = _load()
        print(json.dumps(c, ensure_ascii=False, indent=1))
        print("\n当前 pid = %s，缓存 pid = %s" % (pid(), c.get("pid")))
        return
    if "--locate" in sys.argv:
        p = pid()
        print("pid=%d" % p)
        st = locate(p, verbose=True)
        st["pid"] = p
        _save(st)
        print("\n[written] %s" % CACHE)
        return
    if "--read" in sys.argv:
        st = ensure(verbose=True)
        print(json.dumps(read(st), ensure_ascii=False, indent=1, default=str))
        return
    if "--bench" in sys.argv:
        p = pid()
        t0 = time.time()
        st = ensure(verbose=False)
        t1 = time.time()
        print("ensure() %.1f ms  (reused=%s)" % ((t1 - t0) * 1000, st.get("_reused")))
        t0 = time.time()
        for _ in range(5):
            read(st)
        print("read() 平均 %.1f ms" % ((time.time() - t0) / 5 * 1000))
        return
    # 默认 = --probe（完整定位，打印全过程，不写缓存）
    p = pid()
    print("pid=%d" % p)
    st = locate(p, verbose=True)
    print("\n" + json.dumps(st, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
