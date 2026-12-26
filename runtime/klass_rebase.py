# -*- coding: utf-8 -*-
"""从 klass_index 的「段内偏移」重新算出当前 pid 的 klass*（不调 nrtclass --class）。

背景（2026-11-11）：
  `models/klass_index.json` 记录 `seg=[lo,hi]` 与每个类的 `klass` 绝对值。
  自 ASLR 起，进程重启后这些绝对值全废 —— 但**类元数据段的相对布局是稳定的**，
  即 `off = klass - seg_lo` 在同版本里可复用。
  于是「在当前 maps 里找那个同尺寸的匿名 rw 段（metadata 段）→ new_lo + off」
  就能零成本恢复全部 klass，完全不触碰游戏内存扫描。

验证：读出 klass+0x10 的 name 指针 → 读该字符串 → 必须等于类名。
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mem_dd as MD

MODELS = os.path.join(HERE, "..", "models")
CACHE = os.path.join(MODELS, "klass_index.json")
ADB = MD.ADB


def maps_rows(pid):
    # ★ 2026-11-13：必须带 -s（多设备时 adb 会报 more than one device/emulator
    #   并返回空 stdout → maps 行数 0 → 后续全部静默返回空结果）。
    # ★ 2026-12-08：改走 MD.sh_text_su —— 无 root 时用 exec-out su 0 cat，
    #   不再需要 relocate.cmd 先跑 adb root（root 会重启 adbd，且让整段扫描
    #   以 root 身份进行；见 mem_dd.py 顶部的通道说明）。
    txt = MD.sh_text_su("cat /proc/%d/maps" % int(pid), to=90)
    rows = []
    for ln in txt.splitlines():
        m = re.match(r"([0-9a-f]+)-([0-9a-f]+)\s+(\S{4})\s+\S+\s+\S+\s+\S+\s*(.*)$",
                     ln.strip())
        if not m:
            continue
        rows.append((int(m.group(1), 16), int(m.group(2), 16),
                     m.group(3), m.group(4).strip()))
    return rows


def load_cache():
    with open(CACHE, "r", encoding="utf-8") as f:
        return json.load(f)


def find_meta_lo(pid, seg_size, rows=None):
    """在当前 maps 里找尺寸等于 seg_size（允许 ±0.5MB）的匿名 rw 段。"""
    rows = rows if rows is not None else maps_rows(pid)
    cands = []
    for lo, hi, perm, nm in rows:
        if "w" not in perm:
            continue
        if nm.startswith("["):
            continue
        sz = hi - lo
        if abs(sz - seg_size) <= (1 << 19):
            cands.append((lo, hi, sz, nm))
    return cands


def u64(buf, off):
    return int.from_bytes(buf[off:off + 8], "little", signed=False)


def read_cstr(pid, addr, maxlen=64):
    b = MD.read(pid, addr, maxlen)
    if not b:
        return None
    z = b.find(b"\x00")
    if z >= 0:
        b = b[:z]
    try:
        return b.decode("utf-8")
    except Exception:
        return None


def rebuild(pid, names=None, verbose=True):
    """返回 {类名: 新 klass 绝对值}（只回校验通过的）。"""
    d = load_cache()
    seg = d.get("seg") or []
    if len(seg) != 2:
        raise SystemExit("klass_index 缺 seg 字段")
    seg_lo, seg_hi = int(seg[0]), int(seg[1])
    seg_size = seg_hi - seg_lo
    rows = maps_rows(pid)
    cands = find_meta_lo(pid, seg_size, rows)
    if verbose:
        print("[rebase] 缓存 seg=%#x-%#x (%.1f MB)" % (seg_lo, seg_hi,
                                                      seg_size / 1048576.0))
        for lo, hi, sz, nm in cands:
            print("[rebase] 候选 metadata 段 %#x-%#x %.1f MB %r"
                  % (lo, hi, sz / 1048576.0, nm))
    if not cands:
        return {}

    src = d.get("names") or {}
    keys = names or ["KHTransform", "KHPlayerActor", "KHActor",
                     "KHStatusComponent", "PlayerModel", "SkillModel"]
    best = {}
    for lo, hi, sz, nm in cands:
        got = {}
        for k in keys:
            ents = src.get(k) or []
            if not ents:
                continue
            kl = int(ents[0]["klass"])
            off = kl - seg_lo
            new_kl = lo + off
            if not (lo <= new_kl < hi):
                continue
            head = MD.read(pid, new_kl, 0x20)
            if not head or len(head) < 0x20:
                continue
            namep = u64(head, 0x10)
            if not namep:
                continue
            s = read_cstr(pid, namep, 96)
            if s == k:
                got[k] = new_kl
        if len(got) > len(best):
            best = got
    if verbose:
        print("[rebase] 校验通过 %d 个类" % len(best))
        for k, v in best.items():
            print("   %-20s %#x" % (k, v))
    return best


def main():
    pid = MD.cur_pid()
    if not pid:
        print("!! 游戏没在跑")
        return 2
    print("[rebase] pid=%d alive=%s" % (pid, MD.alive(pid)))
    got = rebuild(pid)
    print("[rebase] alive after = %s" % MD.alive(pid))
    if got:
        out = os.path.join(MODELS, "klass_rebased.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "t": __import__("time").time(),
                       "klass": {k: hex(v) for k, v in got.items()}},
                      f, ensure_ascii=False, indent=1)
        print("[rebase] 写入 %s" % out)
    return 0 if got else 1


if __name__ == "__main__":
    sys.exit(main())
