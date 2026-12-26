"""阶段 1：把满血常数 3105960 的 30 个命中地址拿去「打斗中看谁跟着掉」。

修掉 --exact 的路由 bug 之后，`nrthunt --exact 3105960` 真的进了采样分支，
捞到 30 个地址（之前一直是 0，因为参数被 `g_drop=1` 劫持到差分分支了）。

这一步只做一件事：watch 这 30 个地址，同时连打，看哪个的下滑和血条一致。
不猜、不筛、不改代码 —— 先拿到「有没有一个字段确实跟着血量走」这个事实。
"""
import subprocess, time, io, os, sys
import numpy as np
from PIL import Image

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hp_bar

FULL = 3105960


def sh(cmd, timeout=120):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def pid():
    out = sh("su -c 'pidof com.tencent.KiHan'").stdout.strip()
    return out.split()[0] if out else None


def itap(x, y):
    sh("input tap %d %d" % (x, y), timeout=20)


def grab():
    with open("../.cap/_hpw.png", "wb") as f:
        subprocess.run([ADB, "-s", S, "exec-out", "screencap", "-p"],
                       stdout=f, stderr=subprocess.DEVNULL, timeout=25)
    im = Image.open("../.cap/_hpw.png")
    im.load()
    return np.asarray(im.convert("RGB"))


def bars():
    im = grab()
    return hp_bar.red_ratio(im, *hp_bar.SELF_X), hp_bar.red_ratio(im, *hp_bar.OPP_X)


def find_addrs(p):
    """跑一次 exact 采样，从 bin 里读地址表。"""
    out = "/data/local/tmp/hp8.bin"
    r = sh("su -c '/data/local/tmp/nrthunt --pid %s --exact %d --sample 1 --hz 2 --out %s'"
           % (p, FULL, out), timeout=180)
    print(r.stdout.strip().splitlines()[-3:], flush=True)
    blob = subprocess.run([ADB, "-s", S, "exec-out", "su -c 'cat %s'" % out],
                          capture_output=True, timeout=120).stdout
    import struct
    magic, nc, rounds, hz = struct.unpack_from("<IIII", blob, 0)
    if magic != 0x4E525448:
        raise ValueError("bad magic")
    addrs = np.frombuffer(blob, dtype="<u8", count=nc, offset=16)
    return [int(a) for a in addrs]


def main():
    p = pid()
    print("pid", p, flush=True)
    addrs = find_addrs(p)
    print("addrs", len(addrs), flush=True)

    # 后台 watch：40 轮 @2Hz = 20 秒。
    # 必须带 --i32：do_watch 按 float 解读会把这些 int32 血量读成 denormal 的 0.000000
    lst = ",".join("0x%x" % a for a in addrs)
    watch = subprocess.Popen(
        [ADB, "-s", S, "shell",
         "su -c '/data/local/tmp/nrthunt --pid %s --i32 --watch %s --rounds 40 --interval 500'"
         % (p, lst)],
        stdout=subprocess.PIPE, text=True)

    time.sleep(1.0)
    print("bars before", bars(), flush=True)
    # 连打 8 秒（hunt2 验证过 (2340,1200) 一带能命中）
    for i in range(34):
        itap(2340, 1200)
        time.sleep(0.22)
    print("bars after", bars(), flush=True)
    try:
        out = watch.communicate(timeout=90)[0]
    except subprocess.TimeoutExpired:
        watch.kill()
        out = watch.communicate()[0]
    print("--- watch 输出 ---")
    print(out[-3000:])


if __name__ == "__main__":
    main()
