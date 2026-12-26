"""nrt_lua —— 把一段内存按 Lua 的 TValue 插槽（8 字节）解读。

依据（本机实测）：血量字段所在区域形如
    0x...5010  低=1260743936 高=30868(0x7894)   -> 指针 0x78944B25A000 附近
    0x...5018  低=1984244    高=0                -> Lua 整数（当前血量）
    0x...5020  低=3105960    高=0                -> Lua 整数（最大血量）
即每个插槽 8 字节：高 4 字节为 0 视为整数，否则拼成指针。
这解释了「按 float32/f64 扫都扫不到血量」：xLua 的整数在 TValue 里是 64 位整数，
不是 float。
"""
import json
import subprocess
import sys

ADB = "D:/leidian/LDPlayer14/adb.exe"
SERIAL = "emulator-5554"
HUNT = "/data/local/tmp/nrthunt"


def sh(cmd, timeout=90):
    r = subprocess.run([ADB, "-s", SERIAL, "shell", "su -c '%s'" % cmd],
                       capture_output=True, text=True, timeout=timeout)
    return r.stdout


def pid():
    return sh("pidof com.tencent.KiHan").strip().split()[-1]


def read_words(base, n_words):
    """一次 --watch 读 n_words 个 int32（同一时刻），返回 list[int]"""
    addrs = [base + 4 * i for i in range(n_words)]
    out = sh("%s --pid %s --i32 --watch %s --rounds 1 --interval 80"
             % (HUNT, pid(), ",".join("0x%x" % a for a in addrs)))
    for ln in out.splitlines():
        ln = ln.strip()
        if ln.startswith("{"):
            return [int(x) & 0xFFFFFFFF for x in json.loads(ln)["v"]]
    return []


def slots(base, n_slots):
    """返回 [(addr, kind, value)]；kind ∈ {'int','ptr','zero'}"""
    words = read_words(base, n_slots * 2)
    out = []
    for i in range(n_slots):
        if 2 * i + 1 >= len(words):
            break
        lo, hi = words[2 * i], words[2 * i + 1]
        addr = base + 8 * i
        if lo == 0 and hi == 0:
            out.append((addr, "zero", 0))
        elif hi == 0:
            out.append((addr, "int", lo))
        else:
            p = (hi << 32) | lo
            out.append((addr, "ptr", p))
    return out


def show(base, n_slots):
    print("base=0x%x  %d slots" % (base, n_slots))
    for addr, kind, v in slots(base, n_slots):
        if kind == "zero":
            if "--all" not in sys.argv:
                continue
            print("0x%x  zero" % addr)
        elif kind == "int":
            print("0x%x  int   %d" % (addr, v))
        else:
            print("0x%x  ptr   0x%x" % (addr, v))


if __name__ == "__main__":
    show(int(sys.argv[1], 0), int(sys.argv[2]) if len(sys.argv) > 2 else 32)
