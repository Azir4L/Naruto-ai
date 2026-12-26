# -*- coding: utf-8 -*-
r"""核对 libil2cpp.so 的 il2cpp_* 符号是「已定义导出」还是「未定义导入」。

上一步只读了 `.dynstr`（字符串表），**字符串表里同时包含导入与导出名**，
所以「符号名存在」不等于「这个 .so 导出它」。真正要看 `.dynsym` 里每条的
`st_shndx`：0 = SHN_UNDEF（本模块没定义，是导入），非 0 = 定义在本 .so 的某个节里。

.dynsym off=210830448 size=64536 → 64536/24 = 2689 条
Elf64_Sym（24 B，小端）：
  +0  st_name  u32   (offset into .dynstr)
  +4  st_info  u8
  +5  st_other u8
  +6  st_shndx u16
  +8  st_value u64   (虚拟地址；文件偏移 = st_value - 段 vaddr 的基)
  +16 st_size  u64
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relaunch as R                       # noqa: E402

LIB = ("/data/app/~~KUgBAeztK9IR3mIdLn11lQ==/"
       "com.tencent.KiHan-wDZ2_Le2jeJ05eNrONOtPw==/lib/arm64/libil2cpp.so")
DYNSYM_OFF = 210830448
DYNSYM_SIZE = 64536
DYNSTR_OFF = 21478272
DYNSTR_SIZE = 110471

WATCH = [
    "il2cpp_domain_get", "il2cpp_domain_get_assemblies", "il2cpp_domain_assembly_open",
    "il2cpp_assembly_get_image", "il2cpp_image_get_name", "il2cpp_image_get_class_count",
    "il2cpp_image_get_class", "il2cpp_class_from_name", "il2cpp_class_get_name",
    "il2cpp_class_get_fields", "il2cpp_class_get_field_from_name",
    "il2cpp_field_get_offset", "il2cpp_field_static_get_value", "il2cpp_field_get_value",
    "il2cpp_field_get_value_object", "il2cpp_class_get_method_from_name",
    "il2cpp_runtime_invoke", "il2cpp_object_new", "il2cpp_thread_attach",
    "il2cpp_thread_current", "il2cpp_class_instance_size", "il2cpp_object_get_class",
    "__start_il2cpp", "__stop_il2cpp",
    "ELF_HOOK_il2cpp_init", "ELF_HOOK_BRIDGE_il2cpp_init",
]


def read_bytes(off, n, chunk=65536):
    """dd 残废 → head|tail|od。大块分次读，避免单次 od 输出被截。"""
    out = bytearray()
    pos = 0
    while pos < n:
        take = min(chunk, n - pos)
        cmd = "head -c %d '%s' | tail -c %d | od -An -tu1 -v" % (off + pos + take, LIB, take)
        p = R.su(cmd)
        s = p.stdout.decode("utf-8", "replace") if isinstance(p.stdout, bytes) else p.stdout
        vals = []
        for tok in s.split():
            try:
                vals.append(int(tok))
            except ValueError:
                pass
        if not vals:
            raise RuntimeError("empty read at %d" % (off + pos))
        out += bytes(bytearray(vals))
        pos += take
    return bytes(out)


def main():
    print("读 .dynstr %d B …" % DYNSTR_SIZE)
    strtab = read_bytes(DYNSTR_OFF, DYNSTR_SIZE)
    print("读 .dynsym %d B …" % DYNSYM_SIZE)
    symtab = read_bytes(DYNSYM_OFF, DYNSYM_SIZE)

    n = len(symtab) // 24
    print("dynsym 条目 %d / 期望 %d" % (n, DYNSYM_SIZE // 24))

    def name_at(off):
        end = strtab.find(b"\x00", off)
        if end < 0:
            end = len(strtab)
        return strtab[off:end].decode("utf-8", "replace")

    defined = {}       # name -> (shndx, value, size)
    undefined = set()
    for i in range(n):
        o = i * 24
        st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from(
            "<IBBHQQ", symtab, o)
        if st_name == 0:
            continue
        nm = name_at(st_name)
        if not nm:
            continue
        if st_shndx == 0:
            undefined.add(nm)
        else:
            defined[nm] = (st_shndx, st_value, st_size)

    print("已定义 %d 个 / 未定义(导入) %d 个" % (len(defined), len(undefined)))

    il2_defined = sorted(x for x in defined if "il2cpp" in x)
    il2_undef = sorted(x for x in undefined if "il2cpp" in x)
    print("\nil2cpp 名：已定义 %d / 未定义 %d" % (len(il2_defined), len(il2_undef)))
    if il2_undef:
        print("  未定义样例: %s" % il2_undef[:8])

    print("\n=== 关键符号逐个核对（已定义 = 可直接 dlsym）===")
    ok = 0
    for fn in WATCH:
        if fn in defined:
            sh, val, sz = defined[fn]
            print("  DEFINED  shndx=%-3d value=0x%-10x size=%-6d  %s" % (sh, val, sz, fn))
            ok += 1
        elif fn in undefined:
            print("  UNDEF    (st_shndx=0，本 .so 未定义)            %s" % fn)
        else:
            print("  ABSENT   (符号表里没有)                        %s" % fn)

    print("\n关键符号：%d / %d 已定义" % (ok, len(WATCH)))

    # 所有已定义 il2cpp_* 的 st_value 区间（判断是否集中在某段）
    if il2_defined:
        vals = sorted(defined[x][1] for x in il2_defined)
        print("\nil2cpp 已定义 st_value 范围 0x%x ~ 0x%x（%d 个）"
              % (vals[0], vals[-1], len(vals)))

    print("\n=== 已定义的 il2cpp 全清单（%d）===" % len(il2_defined))
    for i in range(0, len(il2_defined), 3):
        print("  " + "  ".join("%-40s" % x for x in il2_defined[i:i + 3]))


if __name__ == "__main__":
    main()
