# -*- coding: utf-8 -*-
"""新版 1.80.80.8 的纯 dd 通道坐标读取层（替代 KHTransform/klass 路线）。

背景（2026-11-12）：
  * `nrtclass --class` 在本版本必被腾讯 TP（libzyte）以 SIGSEGV 杀掉，无论类名；
  * `nrtunity --scan/--diff`（process_vm_readv 连续全量）同样招 TP；
  * 唯一安全通道是 `/proc/<pid>/mem` + `toybox dd`（mem_dd.py），单趟 2.2 GB 约 80 s。

坐标结构（实测于 pid 12875，已在走位/传送/敌人攻击三组动作下验证）：
    每个分量 = int64 Q32.32 值 + int64 flag，stride 16 字节；9 槽一组，
    形态固定为  A B B A 0 B A 0 B  （flag 全为 1）
    A 轴 = 东西（autoplay 的 move 2/6），B 轴 = 南北（move 4），第 3 轴恒 0。
    我方基址 slot0 例如 0x7950c89f16e0，对手 0x7951c479fb60（pid 每次不同）。
"""

import json
import os
import struct
import subprocess

import mem_dd as MD

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "..", "models", "transform.json")

SC = float(1 << 32)
_ap = __import__("adb_path")
ADB = os.environ.get("LD_ADB") or _ap.find_adb()
SER = os.environ.get("LD_SERIAL") or _ap.find_serial()


def pid():
    """不走 su（新版 su 里 PATH 为空，pidof 返回空）；走普通 shell 的 ps。"""
    r = subprocess.run([ADB, "-s", SER, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    txt = (r.stdout or b"").decode("utf-8", "replace").strip()
    if txt:
        return int(txt.split()[0])
    r = subprocess.run([ADB, "-s", SER, "shell", "ps -A"],
                       capture_output=True, timeout=25)
    for ln in (r.stdout or b"").decode("utf-8", "replace").splitlines():
        if "com.tencent.KiHan" in ln and ":xg_vip" not in ln:
            parts = ln.split()
            for p in parts[1:]:
                if p.isdigit():
                    return int(p)
    return None


def slots(addr, n=9, p=None, rd=None):
    """读 n 个 stride16 槽，返回 [(value_float, flag_int), ...]；读失败返回 None。

    ★ 2026-11-12 加速 86×：dd 通道一次 9 槽要 43 ms（起 toybox dd 进程），
      而 `nrtread` 的 `R` 命令只是 int32 批量读，9 槽（18 个字）只要 0.5 ms。
      Q32.32 的 64 位值 = hi*2^32 + lo，用两个 int32 拼回去即可，
      flag 槽同样按 lo/hi 拼；dd 通道只留给 `--dd` 兜底（nrtread 挂掉时用）。
    """
    if rd is not None:
        try:
            ws = []
            for k in range(n):
                base = addr + k * 16
                ws.append(base + 4)   # hi  (signed integer part)
                ws.append(base)       # lo  (unsigned fraction)
            v = rd.read_i32(ws)
            if len(v) < 2 * n:
                rd = None
            else:
                out = []
                for k in range(n):
                    hi, lo = v[2 * k], v[2 * k + 1] & 0xFFFFFFFF
                    out.append((hi + lo / 4294967296.0, hi))
                return out
        except Exception:
            rd = None
    p = p or pid()
    b = MD.read(p, addr, n * 16, gap=0.0)
    if not b or len(b) < n * 16:
        return None
    out = []
    for k in range(n):
        v, f = struct.unpack_from("<qq", b, k * 16)
        out.append((v / SC, f))
    return out


def pos(addr, p=None, rd=None):
    """从 9 槽结构解出旧约定的 (x, y, z)，dt≈0.3 ms。

    ★ 2026-11-12 轴语义标定（`prog/calib_yz.py` + `prog/probe_yz.py` 实测）：
        slot0/3/6 = x（东西；move 6 使 slot0 -13.86）
        slot1/5/8 = y（渲染 y，**含离地高度**）
        slot2     = z（地面纵深；move 0 使 slot1、slot2 同步 +1.874 —— 正是历史
                    文档说的「水平行进轴 = (0,1,1)/√2，走 N/S 让 y、z 等量同向变化」）
        slot4/7   = 离地高度 h 的独立副本（跳起时 slot4=slot7=slot1-slot2=0.656）
    所以 **直接 (slot0, slot1, slot2) 就是旧 float32 路径的 (x, y, z)**，
    下游 `grd()`/`height_of()` 一行都不用改：
        grd = √(Δx² + ((Δy+Δz)/√2)²)   走位时 Δ 正确
        h   = (slot1 - slot2)/√2        站立≈0，跳起>0
    （旧版我曾返回 `(slot0, 0.0, slot1)`，那会把高度轴吃成纵深轴，已修。）
    """
    if rd is not None:
        try:
            ws = []
            for k in (0, 1, 2):                  # x / y / z 三个真实轴
                base = addr + k * 16
                ws.append(base + 4)
                ws.append(base)
            v = rd.read_i32(ws)
            if len(v) < 6:
                rd = None
            else:
                def _q(i):
                    hi, lo = v[2 * i], v[2 * i + 1] & 0xFFFFFFFF
                    return hi + lo / 4294967296.0
                x, y, z = _q(0), _q(1), _q(2)
                if abs(x) > 60.0 or abs(y) > 60.0 or abs(z) > 60.0:
                    return None                  # 地址失效时读到的是别人的字段
                if x == 0.0 and y == 0.0 and z == 0.0:
                    return None
                return (x, y, z)
        except Exception:
            rd = None
    s = slots(addr, 9, p)
    if not s or any(f != 1 for _, f in s):
        return None
    return (s[0][0], s[1][0], s[2][0])


def load_cache():
    try:
        return json.load(open(CACHE, encoding="utf-8"))
    except Exception:
        return {}


_CACHE = {"mtime": None, "c": {}}


def _cache_c():
    """带 mtime 的缓存读：locate2 --write 之后不用重启进程也能拿到新地址。"""
    try:
        mt = os.path.getmtime(CACHE)
    except OSError:
        return {}
    if _CACHE["mtime"] != mt:
        _CACHE["mtime"] = mt
        _CACHE["c"] = load_cache()
    return _CACHE["c"]


def addrs():
    """返回 (self_t, opp_t) 两个基址；没有就 0。"""
    c = _cache_c()
    st = int(c["self_t"], 16) if c.get("self_t") else 0
    ot = int(c["opp_t"], 16) if c.get("opp_t") else 0
    return st, ot


def read(rd=None, p=None):
    """与 transform.read() 同形状：{'ok','self','opp','self_t','opp_t','dist_xz',...}

    `rd` 传 `nrtread.open_reader()` 时走 1 ms 快通道；不传则走 dd（86 ms，仅供排障）。
    `p` 不传且没有 rd 时才去 adb 取 pid（一次 44 ms）。
    """
    st, ot = addrs()
    if p is None and rd is None:
        p = pid()
    out = {"ok": True, "t": __import__("time").time(), "pid": p,
           "self_t": st, "opp_t": ot, "src": "dd_sig9"}
    out["self"] = pos(st, p, rd=rd) if st else None
    out["opp"] = pos(ot, p, rd=rd) if ot else None
    if out["self"] and out["opp"]:
        s, o = out["self"], out["opp"]
        dx = s[0] - o[0]
        # ★★★ 2026-11-12 修：纵深**只能用 z**，不能再用 (y+z)/√2
        #   模型 y = z + √2·h（h = 离地高度）。实测证据：
        #     · 站地上走 N/S：y、z 同向等量变化（prog/calib_yz.py：各 +1.874）；
        #     · 被击飞：只有 y 变，z 纹丝不动
        #       （prog/verify_addr.py：self y 6.907→2.353→4.191，z 恒 -0.9045）。
        #   所以 (Δy+Δz)/√2 = √2·Δz + h —— **把高度当成了纵深**，
        #   对手一跳起来 dist 就虚增 h，采集出来的 dist 和 BC 标签一起被污染。
        #   改口径后：地面上与旧值完全一致（y=z 时 √2·z == (y+z)/√2），
        #   空中不再漂：纵深只跟 z 走。
        dh = (s[2] - o[2]) * (2.0 ** 0.5)     # 水平纵深（√2·z，与历史尺度一致）
        out["dx"] = round(dx, 4)
        out["dz"] = round(s[2] - o[2], 4)
        out["dh"] = round(dh, 4)
        out["dist_xz"] = round((dx * dx + dh * dh) ** 0.5, 4)
        out["hself"] = round((s[1] - s[2]) / (2.0 ** 0.5), 4)   # 真离地高度
        out["hopp"] = round((o[1] - o[2]) / (2.0 ** 0.5), 4)
        # 面板画图用：地面纵深（不含高度）
        out["dep_self"] = round(s[2] * (2.0 ** 0.5), 4)
        out["dep_opp"] = round(o[2] * (2.0 ** 0.5), 4)
    if out["self"] is None or out["opp"] is None:
        out["ok"] = False
        out["why"] = "read failed (address stale or pid changed)"
    return out


if __name__ == "__main__":
    import sys
    if "--relocate" in sys.argv:
        sys.path.insert(0, os.path.join(HERE, "..", "prog"))
        import locate2
        locate2.main()
    else:
        print(json.dumps(read(), ensure_ascii=False, indent=1))
