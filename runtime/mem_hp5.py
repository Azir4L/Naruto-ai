"""低内存两段式找血量：先采样（小地址表），再边打边回读筛。

为什么必须这样：全量扫 2.4GB rw 段（1398 个 [anon]）会把 8GB 雷电上的
KiHan 挤崩。而 `--sample` 只存命中的地址表（几万条 × 8B），之后所有筛选
都用 `--refine` 逐地址回读，占用与内存总量无关。

关键前提（本段才成立）：攻击现在真的能掉血了 —— 之前的 rot90/scale 映射
错误让攻击全部落空，血量从没变过，所以任何"找血量"的扫描注定失败。

流程：
  1. 确认满血（截屏读血条）。
  2. sample 一次，拿到"值落在满血附近"的地址表（不攻击）。
  3. 连点普攻直到血条确认下降（打不中就换方向），记下实际掉到什么值。
  4. refine 到"明显掉了"的区间 —— 此时只剩真正跟着血量走的地址。
  5. 再打一轮，watch 幸存者，看谁继续跟着掉。
"""
import subprocess, time, sys, os, re, json

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(HERE, "..", ".cap", "_hp5.png")
sys.path.insert(0, HERE)
import hp_bar, nrt_ring

ATTACK = (2340, 1200)


def sh(cmd, timeout=180):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def hunt(*args, timeout=240):
    return sh("su -c '/data/local/tmp/nrthunt %s'" % " ".join(str(a) for a in args),
              timeout=timeout).stdout


def grab(tries=5):
    import numpy as np
    from PIL import Image
    last = None
    for _ in range(tries):
        try:
            with open(TMP, "wb") as f:
                subprocess.run([ADB, "-s", S, "exec-out", "screencap", "-p"],
                               stdout=f, stderr=subprocess.DEVNULL, timeout=25)
            im = Image.open(TMP)
            im.load()
            return np.asarray(im.convert("RGB"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.15)
    raise RuntimeError("screencap: %s" % last)


def bar():
    return hp_bar.red_ratio(grab(), *hp_bar.OPP_X)


def itap(pt):
    sh("input tap %d %d" % pt, timeout=20)


def ctl(c, timeout=20):
    sh("su -c '/data/local/tmp/nrtctl %s'" % c, timeout=timeout)


def pid():
    out = sh("su -c 'pidof com.tencent.KiHan'").stdout.strip()
    if not out:
        raise RuntimeError("游戏没在跑，先跑 relaunch.py")
    return out.split()[0]


def walk(d, secs=0.4):
    ctl("move %d" % d)
    time.sleep(secs)
    ctl("release")
    time.sleep(0.1)


def hurt(target_drop=0.01, rounds=10):
    """连点普攻直到血条确认下降；打不中就换方向。返回 (h0, low)。"""
    h0 = bar()
    low = h0
    d = 2
    for _ in range(rounds):
        walk(d, 0.4)
        for _ in range(5):
            itap(ATTACK)
            time.sleep(0.13)
        for _ in range(4):
            low = min(low, bar())
        if h0 - low >= target_drop:
            return h0, low
        d = (d + 1) % 8
    return h0, low


def main():
    p = pid()
    print("pid =", p, flush=True)
    h0 = bar()
    print("满血读数 = %.4f" % h0, flush=True)

    lo = max(0.0, h0 - 0.006)
    hi = min(1.0, h0 + 0.006)
    print("\n[1] sample float [%.3f, %.3f] ..." % (lo, hi), flush=True)
    out = hunt("--pid", p, "--sample", "0.5", "--hz", "2",
               "--range", "%.4f,%.4f" % (lo, hi), "--out", "/data/local/tmp/hp5a.bin")
    print(out.strip()[-400:], flush=True)
    m = re.search(r"\[stable\]\s+(\d+)", out)
    print("稳定地址数 =", m.group(1) if m else "?", flush=True)

    print("\n[2] 打一轮让血量掉下来 ...", flush=True)
    hb, ha = hurt()
    print("血条 %.4f -> %.4f (掉 %.4f)" % (hb, ha, hb - ha), flush=True)
    if hb - ha < 0.008:
        print("!! 这一轮完全没打中，扫描结果不可信，先修命中再回来", flush=True)
        return

    rlo = max(0.0, ha / hb - 0.02)
    rhi = min(1.0, ha / hb + 0.02)
    print("\n[3] refine-rel [%.3f, %.3f] ..." % (rlo, rhi), flush=True)
    out = hunt("--pid", p, "--refine-rel", "/data/local/tmp/hp5a.bin",
               "--rlo", "%.4f" % rlo, "--rhi", "%.4f" % rhi,
               "--out", "/data/local/tmp/hp5b.bin")
    print(out.strip()[-1500:], flush=True)

    print("\n[4] 再打一轮，验证幸存者是否继续跟 ...", flush=True)
    hb2, ha2 = hurt()
    print("血条 %.4f -> %.4f" % (hb2, ha2), flush=True)
    out = hunt("--pid", p, "--refine", "/data/local/tmp/hp5b.bin",
               "--lo", "0.0", "--hi", "%.4f" % (min(1.0, ha2 + 0.02)),
               "--out", "/data/local/tmp/hp5c.bin")
    print(out.strip()[-1500:], flush=True)


if __name__ == "__main__":
    main()
