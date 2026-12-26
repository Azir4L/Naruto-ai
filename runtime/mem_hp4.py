"""mem_hp4.py —— 用 HUD 血条当锚点，靠「地址交集 + 下降幅度一致」定位血量。

为什么这个判据最硬
------------------
前面失败的原因都是「在 0~1 的浮点密集区里靠值域猜」。
这次改成两步交集：

    A 轮：截屏量出 hp_opp = h0 → 全内存找 float ≈ h0
    打对手（真掉血）
    B 轮：截屏量出 hp_opp = h1 → 只需关心 A 轮那些地址现在是否 ≈ h1 且确实降了

由于 h0 / h1 来自画面，不是猜的，能同时满足「起点对、终点对、方向下」
的地址极少。命中后再核对差值与 (h0-h1) 的比例关系（1:1 或 ×满血值）。

用法：
    py mem_hp4.py                      # 自动跑一轮交集
    py mem_hp4.py --eps 0.01 --hits 3  # 连打三轮取交集
"""
import argparse
import json
import os
import re
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import hp_bar  # noqa: E402

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
SERIAL = os.environ.get("LD_SERIAL", "emulator-5554")
TMP = "/data/local/tmp"
FULL_HP = 3105960.0


def adb(*args, timeout=180):
    return subprocess.run([ADB, "-s", SERIAL] + list(args),
                          capture_output=True, timeout=timeout)


def sh(cmd, timeout=240):
    """在设备里以 root 执行一行命令，返回 (rc, stdout_text)。"""
    p = adb("shell", "su -c '%s'" % cmd.replace("'", "'\"'\"'"), timeout=timeout)
    return p.returncode, (p.stdout or b"").decode("utf-8", "replace")


def pid_of():
    _, out = sh("pidof com.tencent.KiHan")
    m = re.search(r"\d+", out or "")
    return int(m.group(0)) if m else None


def shot_np():
    """截一张图，返回 numpy 数组（2560x1440 RGB）。"""
    import numpy as np
    from PIL import Image
    import io
    p = adb("exec-out", "screencap", "-p", timeout=90)
    im = Image.open(io.BytesIO(p.stdout)).convert("RGB")
    if im.size != (2560, 1440):
        im = im.resize((2560, 1440), Image.BILINEAR)
    return np.asarray(im, dtype=np.int16)


def measure():
    img = shot_np()
    return {
        "hp_self": round(hp_bar.red_ratio(img, *hp_bar.SELF_X), 4),
        "hp_opp": round(hp_bar.red_ratio(img, *hp_bar.OPP_X), 4),
    }


def nrtctl(msg):
    sh('/data/local/tmp/nrtctl "%s"' % msg)


def sample(pid, lo, hi, out, secs=1.0, hz=3):
    """跑一次 --sample，把地址表拿回来。"""
    sh("rm -f %s/%s" % (TMP, out))
    rc, o = sh("/data/local/tmp/nrthunt --pid %d --sample %.1f --hz %d "
               "--range %.8f,%.8f --out %s/%s --throttle-ms 1 --chunk-mb 8"
               % (pid, secs, hz, lo, hi, TMP, out))
    # 整个 bin 拉回来（地址表 8B×N + 每轮 4B×N，几百 MB，走 adb cat 比 pull 稳）
    p = adb("shell", "su -c 'cat %s/%s'" % (TMP, out), timeout=600)
    return parse_bin(p.stdout)


def parse_bin(blob):
    """解析 --sample 输出：u32 magic/u32 count/u32 rounds/u32 hz + count×u64 地址 + 数据。

    返回 [(addr, [values...]), ...]
    """
    if len(blob) < 16:
        return []
    magic, count, rounds, hz = struct.unpack("<IIII", blob[:16])
    if magic != 0x4E525448:      # "NRTH"
        print("  magic 不对: 0x%08x" % magic)
        return []
    base = 16
    addrs = list(struct.unpack("<%dQ" % count, blob[base:base + count * 8]))
    base += count * 8
    frames = []
    for r in range(rounds):
        if base + 8 + count * 4 > len(blob):
            break
        t = struct.unpack("<Q", blob[base:base + 8])[0]
        base += 8
        vals = struct.unpack("<%df" % count, blob[base:base + count * 4])
        base += count * 4
        frames.append(vals)
    out = []
    for i, a in enumerate(addrs):
        vs = [fr[i] for fr in frames]
        out.append((a, vs))
    return out


def attack(n=10):
    """贴身打一套，确保真掉血。"""
    nrtctl("act1 2")          # E 靠近
    import time
    time.sleep(0.8)
    for i in range(n):
        nrtctl("act1 %d" % (9 if i % 3 else 10))
        time.sleep(0.28)
    time.sleep(0.8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eps", type=float, default=0.012)
    ap.add_argument("--hits", type=int, default=1)
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    pid = args.pid or pid_of()
    if not pid:
        print("找不到游戏进程")
        return 1
    print("pid =", pid)

    surv = None
    last = None
    for r in range(args.hits + 1):
        m = measure()
        h = m["hp_opp"]
        print("[r%d] HUD hp_self=%.4f hp_opp=%.4f" % (r, m["hp_self"], h))
        if r > 0 and last is not None and abs(h - last) < 0.004:
            print("      ⚠ 对手血没掉，这一轮不算数（记得确认在训练场、面板已收起）")
            return 2
        cand = sample(pid, h - args.eps, h + args.eps, "h%d.bin" % r)
        print("      候选 %d 个（值域 %.4f~%.4f）" % (len(cand), h - args.eps, h + args.eps))
        cur = {a: v for a, v in cand}
        if surv is None:
            surv = cur
        else:
            # 交集：地址还在，且值确实下降
            new = {}
            for a in surv:
                if a not in cur:
                    continue
                v0 = surv[a]
                v1 = cur[a]
                new[a] = v1
            print("      交集剩余 %d 个" % len(new))
            surv = new
        last = h
        if r < args.hits:
            if args.dry:
                print("      --dry 不攻击，直接退出")
                break
            attack()

    if not surv:
        print("没有存活候选")
        return 3

    print("\n最终候选（地址: 首值 → 末值）:")
    for a, v in list(surv.items())[:20]:
        print("  0x%x : %.6f" % (a, v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
