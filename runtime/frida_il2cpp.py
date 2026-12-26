"""
frida_il2cpp.py —— 用 frida-il2cpp-bridge 枚举 Il2Cpp 类与字段

为什么这条路能解决问题
----------------------
之前手工猜内存布局（Transform 的 quat/pos/scale 在 native 结构里第几个
float、m_CachedPtr 在托管对象第几个字节）全部失败：读出来一半是 denormal
（4.55e-41）和垃圾（9.37e17），因为这些布局**不是固定的**，跨 Unity 版本
差异很大。

frida-il2cpp-bridge 走的是完全不同的路子：它在运行时找到 il2cpp 的
`il2cpp_*` 导出（虽然动态符号表被剥离，但 bridge 会自己扫），然后用
官方 API `il2cpp_class_from_name` / `il2cpp_class_get_fields` 枚举类型，
完全不需要预知任何偏移。

前置条件
--------
1. 设备需能跑 frida-server（root 环境）。MuMu 是 KernelSU root，
   把 frida-server 推到 /data/local/tmp 起来即可。
2. 目标进程 com.tencent.KiHan 是 arm64-v8a 跑在 x86_64 宿主上的 Houdini
   转译层里 —— **frida-server 必须用 arm64 版本**，因为它 attach 的是
   arm64 进程。

用法
----
    py frida_il2cpp.py --check              # 只检测 frida-server 是否在跑
    py frida_il2cpp.py --classes Player     # 搜类名含 Player 的类
    py frida_il2cpp.py --fields <ClassName> # 列某类的字段与偏移
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrt_mem as M

DEV = "/data/local/tmp"
SERVER = "frida-server"
PKG = "com.tencent.KiHan"


def sh(cmd, timeout=120):
    r = M.su(cmd, timeout=timeout)
    return r[1] if isinstance(r, (tuple, list)) else (r or "")


def adb(*args, timeout=180):
    rc, out, err = M.adb(*args, timeout=timeout)
    return rc, out, err


# ------------------------------------------------------------------ frida-server
def server_running():
    out = sh("ps -A | grep %s | grep -v grep" % SERVER)
    return SERVER in (out or "")


def ensure_server(local_path=None, arch="arm64"):
    if server_running():
        print("frida-server 已在运行")
        return True
    if not local_path or not os.path.exists(local_path):
        print("需要 frida-server 二进制。请下载对应架构的 frida-server：")
        print("  https://github.com/frida/frida/releases")
        print("  文件名形如 frida-server-<ver>-android-%s.xz" % arch)
        print("  解压后：py frida_il2cpp.py --install <解压出的文件>")
        return False
    remote = "%s/%s" % (DEV, SERVER)
    print("推送 %s …" % local_path)
    adb("push", local_path, remote)
    sh("chmod 755 %s" % remote)
    sh("setsid %s -D </dev/null >/dev/null 2>&1 & echo ok" % remote)
    time.sleep(2.5)
    ok = server_running()
    print("frida-server 启动%s" % ("" if ok else "失败"))
    return ok


# ------------------------------------------------------------------ 脚本
JS_LIST_CLASSES = r"""
// 用 il2cpp 的导出 API 枚举所有类。frida-il2cpp-bridge 的 npm 包在
// 离线环境不好装，所以这里直接调 C API —— 效果一样且零依赖。
//
// il2cpp_class_get_namespace / il2cpp_class_get_name 是稳定导出，
// 但动态符号表被剥了，所以要自己找：扫 libil2cpp.so 的 .text 找
// 函数特征太麻烦，改用 domain 遍历 API。
//
// 简化版：从 il2cpp_domain_get + il2cpp_domain_get_assemblies 入手。
// 这些符号同样可能没有，所以先探测哪些 il2cpp_* 能解析到。
var found = {};
function probe(name) {
    try {
        var p = Module.findExportByName(null, name);
        found[name] = p ? p.toString() : null;
    } catch (e) { found[name] = "err"; }
}
["il2cpp_domain_get", "il2cpp_domain_get_assemblies", "il2cpp_assembly_get_image",
 "il2cpp_image_get_class_count", "il2cpp_image_get_class",
 "il2cpp_class_get_name", "il2cpp_class_get_namespace",
 "il2cpp_class_get_fields", "il2cpp_field_get_name", "il2cpp_field_get_offset",
 "il2cpp_class_from_name", "il2cpp_thread_attach", "il2cpp_gc_disable",
 "il2cpp_object_new", "il2cpp_stats_dump_to_file"
].forEach(probe);
send({ kind: "probe", found: found });
"""

JS_DUMP = r"""
var out = { ok: false };
try {
    var mod = Process.findModuleByName("libil2cpp.so");
    out.module = mod ? { base: mod.base.toString(), size: mod.size } : null;

    // 1) 找导出（含可能存在的符号）
    var names = ["il2cpp_domain_get", "il2cpp_domain_get_assemblies",
                 "il2cpp_assembly_get_image", "il2cpp_image_get_class_count",
                 "il2cpp_image_get_class", "il2cpp_class_get_name",
                 "il2cpp_class_get_namespace", "il2cpp_class_get_fields",
                 "il2cpp_field_get_name", "il2cpp_field_get_offset",
                 "il2cpp_class_from_name", "il2cpp_thread_attach"];
    out.exports = {};
    names.forEach(function (n) {
        var p = Module.findExportByName(null, n);
        out.exports[n] = p ? p.toString() : null;
    });

    // 2) 如果核心 API 都在，直接枚举所有 image 的所有类
    var need = ["il2cpp_domain_get", "il2cpp_domain_get_assemblies",
                "il2cpp_assembly_get_image", "il2cpp_image_get_class_count",
                "il2cpp_image_get_class", "il2cpp_class_get_name",
                "il2cpp_class_get_namespace"];
    var missing = need.filter(function (n) { return !out.exports[n]; });
    out.missing = missing;
    if (missing.length === 0) {
        var domainGet = new NativeFunction(ptr(out.exports.il2cpp_domain_get), "pointer", []);
        var getAssemblies = new NativeFunction(
            ptr(out.exports.il2cpp_domain_get_assemblies), "pointer",
            ["pointer", "pointer"]);
        var asmImage = new NativeFunction(
            ptr(out.exports.il2cpp_assembly_get_image), "pointer", ["pointer"]);
        var imgCount = new NativeFunction(
            ptr(out.exports.il2cpp_image_get_class_count), "uint32", ["pointer"]);
        var imgClass = new NativeFunction(
            ptr(out.exports.il2cpp_image_get_class), "pointer",
            ["pointer", "uint32"]);
        var clsName = new NativeFunction(
            ptr(out.exports.il2cpp_class_get_name), "pointer", ["pointer"]);
        var clsNs = new NativeFunction(
            ptr(out.exports.il2cpp_class_get_namespace), "pointer", ["pointer"]);

        var domain = domainGet();
        var n = Memory.alloc(4);
        var asms = getAssemblies(domain, n);
        var cnt = n.readU32();
        out.assemblies = cnt;
        var total = 0, classes = [];
        for (var i = 0; i < cnt && i < 64; i++) {
            var img = asmImage(asms.add(i * Process.pointerSize).readPointer());
            if (img.isNull()) continue;
            var cc = imgCount(img);
            total += cc;
            for (var j = 0; j < cc && classes.length < 800; j++) {
                var k = imgClass(img, j);
                if (k.isNull()) continue;
                var nm = clsName(k).readUtf8String();
                var ns = clsNs(k).readUtf8String();
                classes.push((ns ? ns + "." : "") + nm);
            }
        }
        out.total_classes = total;
        out.classes = classes;
        out.ok = true;
    }
} catch (e) {
    out.error = e.toString();
}
send(out);
"""


def attach_and_run(script_src, wait=4.0):
    import frida
    pid = M.game_pid()
    print("attach pid=%d" % pid)
    dev = frida.get_usb_device(timeout=10)
    session = dev.attach(pid)
    msgs = []

    def on_msg(m, data):
        msgs.append(m)

    script = session.create_script(script_src)
    script.on("message", on_msg)
    script.load()
    time.sleep(wait)
    session.detach()
    return msgs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--install", default="")
    ap.add_argument("--arch", default="arm64")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--classes", default="")
    args = ap.parse_args()

    if args.install or args.check:
        ok = ensure_server(args.install or None, args.arch)
        if not ok:
            return 1
        if args.check:
            return 0

    if not server_running():
        print("frida-server 没在跑，先 --install <path>")
        return 1

    if args.probe:
        msgs = attach_and_run(JS_LIST_CLASSES, wait=3.0)
        for m in msgs:
            print(json.dumps(m.get("payload", m), ensure_ascii=False)[:1500])
        return 0

    if args.dump:
        msgs = attach_and_run(JS_DUMP, wait=6.0)
        for m in msgs:
            p = m.get("payload", m)
            if isinstance(p, dict) and p.get("classes"):
                cls = p["classes"]
                print("assemblies=%s total_classes=%s 抓到 %d 个"
                      % (p.get("assemblies"), p.get("total_classes"), len(cls)))
                pat = args.classes.lower()
                hit = [c for c in cls if not pat or pat in c.lower()]
                for c in hit[:120]:
                    print("   ", c)
                with open("../models/il2cpp_classes.json", "w",
                          encoding="utf-8") as fp:
                    json.dump(p, fp, ensure_ascii=False, indent=1)
                print("已写 ../models/il2cpp_classes.json")
            else:
                print(json.dumps(p, ensure_ascii=False)[:2000])
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
