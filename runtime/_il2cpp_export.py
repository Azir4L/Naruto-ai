# -*- coding: utf-8 -*-
r"""★ 关键验证：游戏自己的 libil2cpp.so 是否还**导出** il2cpp_* API？

这决定「注入 .so」这条路能不能走通：
  - 若导出（.dynsym/.dynstr 里有 il2cpp_class_from_name / il2cpp_field_get_offset ...）
    → 任何被 dlopen 进游戏进程的 .so 都能直接做 IL2CPP 反射，
      按 KH.ActorData 的字段名拿真实偏移，彻底摆脱「扫内存 + 实测反推」。
  - 若被剥（只剩 JNI_OnLoad 等）
    → 只能靠 get_module_base + 手工偏移，价值大减。

注意：这台雷电的 /system/bin/dd 是残的（`dd: no such tool`），
      必须用 `head -c N`（整份文件流式截断，不落地）。
"""
import re
import sys

sys.path.insert(0, ".")
import relaunch as R

PKG = "com.tencent.KiHan"
LIB = ("/data/app/~~KUgBAeztK9IR3mIdLn11lQ==/"
       "com.tencent.KiHan-wDZ2_Le2jeJ05eNrONOtPw==/lib/arm64/libil2cpp.so")


def sh(cmd, timeout=120):
    p = R.su(cmd)
    return (p.stdout or "") if p else ""


def read_bytes(path, off, n):
    """head -c (off+n) 再 tail -c n —— 不用 dd。"""
    if off == 0:
        cmd = "head -c %d '%s' | od -An -tu1 -v" % (n, path)
    else:
        cmd = "head -c %d '%s' | tail -c %d | od -An -tu1 -v" % (off + n, path, n)
    s = sh(cmd, timeout=180)
    vals = [int(x) for x in re.findall(r"\d+", s)]
    return bytes(vals)


print("=== ELF 头 ===")
h = read_bytes(LIB, 0, 64)
print("bytes", len(h))
if len(h) < 64 or h[:4] != b"\x7fELF":
    print("读头失败:", h[:32])
    sys.exit(0)

e_shoff = int.from_bytes(h[40:48], "little")
e_shentsize = int.from_bytes(h[58:60], "little")
e_shnum = int.from_bytes(h[60:62], "little")
e_shstrndx = int.from_bytes(h[62:64], "little")
print("machine=%d shoff=%d shentsize=%d shnum=%d shstrndx=%d"
      % (int.from_bytes(h[18:20], "little"), e_shoff, e_shentsize, e_shnum, e_shstrndx))

print("\n=== 节表 ===")
sh_tab = read_bytes(LIB, e_shoff, e_shentsize * e_shnum)
print("节表 bytes", len(sh_tab))
secs = []
for i in range(e_shnum):
    o = i * e_shentsize
    if o + 40 > len(sh_tab):
        break
    name_off = int.from_bytes(sh_tab[o:o+4], "little")
    typ = int.from_bytes(sh_tab[o+4:o+8], "little")
    off = int.from_bytes(sh_tab[o+24:o+32], "little")
    size = int.from_bytes(sh_tab[o+32:o+40], "little")
    secs.append((name_off, typ, off, size))

# 节名
stroff = secs[e_shstrndx][2]
strsize = secs[e_shstrndx][3]
shstr = read_bytes(LIB, stroff, min(strsize, 4096))


def nm_at(o):
    if o >= len(shstr):
        return "?"
    e = shstr.find(b"\0", o)
    return shstr[o:e].decode("ascii", "replace")


for (name_off, typ, off, size) in secs:
    nm = nm_at(name_off)
    if size:
        print("  %-22s type=%-3d off=%-10d size=%d" % (nm, typ, off, size))

# .dynstr + .dynsym
dynstr = next((s for s in secs if nm_at(s[0]) == ".dynstr"), None)
dynsym = next((s for s in secs if nm_at(s[0]) == ".dynsym"), None)
print("\n.dynstr", dynstr, "\n.dynsym", dynsym)
if dynstr:
    ds = read_bytes(LIB, dynstr[2], min(dynstr[3], 2_000_000))
    print(".dynstr bytes", len(ds))
    syms = [x.decode("ascii", "replace") for x in ds.split(b"\0") if len(x) > 3]
    print("符号 %d" % len(syms))
    il = [x for x in syms if "il2cpp" in x.lower()]
    print("\n=== 含 il2cpp 的导出符号 %d ===" % len(il))
    for x in sorted(set(il))[:200]:
        print("  ", x)
    print("\n=== 前 40 个符号 ===")
    for x in syms[:40]:
        print("  ", x)
