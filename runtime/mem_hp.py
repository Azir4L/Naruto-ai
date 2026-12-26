"""mem_hp.py —— 用「满血常数 + 掉血时序」锁定血量 int32 地址。

思路（比之前的形状打分硬得多）：
  1. 复位战斗 → 血量回满 = 3105960（子 agent 查到的官方数值）
  2. 全内存搜 int32 == 3105960，通常只剩几百个
  3. 打一套 → 再搜「刚才那几个地址里，谁的值掉了」
  4. 掉的那个就是血量。攻防两条血分开：我方挨打时掉的 = hp_self，对手掉的 = hp_opp

用法：
  py mem_hp.py --pid 2151 --reset
  py mem_hp.py --pid 2151 --find          # 扫满血常数
  py mem_hp.py --pid 2151 --hit 20        # 打 20 秒，看谁掉
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ADB = os.environ.get("NRT_ADB", "D:/MuMu Player 12/shell/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "127.0.0.1:16416")
HP_FULL = 3105960
CACHE = os.path.join(HERE, "..", "models", "mem_hp.json")


def adb(*args, timeout=180):
    cmd = [ADB, "-s", SERIAL] + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       errors="replace")
    return p.returncode, p.stdout, p.stderr


def su(cmd, timeout=300):
    """在设备 root shell 里执行。单引号要转义，否则会被 shell 拆开。"""
    esc = cmd.replace("'", "'\"'\"'")
    return adb("shell", "su -c '%s'" % esc, timeout=timeout)


def pid_of():
    rc, out, _ = su("pidof com.tencent.KiHan")
    m = re.search(r"\d+", out or "")
    return int(m.group(0)) if m else None


def nrtctl(msg, port=9701):
    return su('/data/local/tmp/nrtctl "%s"' % msg)


def tap(lx, ly):
    """input tap 吃 2560x1440 横屏坐标，不做换算。"""
    return adb("shell", "input", "tap", str(int(lx)), str(int(ly)))


def parse_blocks(text):
    """从日志里抠出最外层 JSON。"""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def scan_exact(pid, value=HP_FULL):
    rc, out, err = su("/data/local/tmp/nrthunt --pid %d --exact %d "
                      "--sample 1 --hz 4 --out /data/local/tmp/hpx.bin" % (pid, value))
    blobs = parse_blocks(out + err)
    n = 0
    for b in blobs:
        if "candidates" in b:
            n = b["candidates"]
    return n, out + err


def read_addrs(pid, addrs, rounds=1, interval=200):
    """用 --watch 读一批地址的当前值。"""
    if not addrs:
        return []
    args = ",".join(a if isinstance(a, str) else "0x%x" % a for a in addrs)
    rc, out, err = su("/data/local/tmp/nrthunt --pid %d --watch %s "
                      "--rounds %d --interval %d" % (pid, args, rounds, interval))
    vals = []
    for b in parse_blocks(out):
        if "v" in b:
            vals.append(b["v"])
    return vals


def find_candidates(pid):
    """先复位回满血，再扫满血常数；返回地址列表。"""
    print("[1] 复位战斗（点复位按钮 1030,130）")
    tap(1030, 130)
    time.sleep(3.0)
    print("[2] 扫 int32 == %d" % HP_FULL)
    n, raw = scan_exact(pid, HP_FULL)
    print("    候选 %d 个" % n)
    # nrthunt 的 --sample 会写 bin，地址在表里；但为了拿到名单，改读 bin
    addrs = read_addr_table("/data/local/tmp/hpx.bin")
    print("    地址表 %d 项" % len(addrs))
    return addrs


def read_addr_table(path):
    """从设备拉回 hpx.bin 的前段地址表。"""
    local = os.path.join(HERE, "..", ".cap", "hpx.bin")
    rc, _, _ = adb("pull", path, os.path.abspath(local), timeout=120)
    if not os.path.exists(local):
        return []
    import struct
    with open(local, "rb") as f:
        magic, count, rounds, hz = struct.unpack("<IIII", f.read(16))
        if magic != 0x4E525448:
            return []
        raw = f.read(8 * count)
        return list(struct.unpack("<%dQ" % count, raw)) if len(raw) == 8 * count else []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--hit", type=float, default=0.0, help="攻击多少秒")
    ap.add_argument("--idle", action="store_true", help="不动作，只看干扰")
    args = ap.parse_args()

    pid = args.pid or pid_of()
    if not pid:
        print("找不到游戏进程")
        return 1
    print("pid = %d" % pid)

    if args.find:
        addrs = find_candidates(pid)
        base = read_addrs(pid, addrs[:60])
        if base:
            print("基线前 60 个值:", base[0])
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "hp_full": HP_FULL,
                       "candidates": ["0x%x" % a for a in addrs]}, f, indent=2)
        print("已写 %s" % CACHE)
        return 0

    if args.hit or args.idle:
        with open(CACHE, encoding="utf-8") as f:
            meta = json.load(f)
        cands = [int(a, 16) for a in meta["candidates"]]
        print("候选 %d，pid=%s（缓存）" % (len(cands), meta.get("pid")))
        before = read_addrs(pid, cands)
        print("before:", before[0][:10] if before else None)
        if args.hit:
            print("攻击 %.1fs ..." % args.hit)
            t0 = time.time()
            i = 0
            while time.time() - t0 < args.hit:
                nrtctl("act1 %d" % (9 + (i % 3)))
                time.sleep(0.35)
                i += 1
        else:
            time.sleep(args.hit or 5.0)
        after = read_addrs(pid, cands)
        print("after :", after[0][:10] if after else None)
        if before and after:
            b, a = before[0], after[0]
            drops = [(cands[i], b[i], a[i]) for i in range(min(len(b), len(a)))
                     if b[i] - a[i] > 1000]
            print("掉血候选:", [("0x%x" % x, int(y), int(z)) for x, y, z in drops])
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
