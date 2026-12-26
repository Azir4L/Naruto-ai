"""在「攻击真的能掉血」的前提下重跑 --drop。

之前所有 --drop 都是白跑的：那时坐标映射还是 MuMu 的 rot90，攻击全打空，
血量从没变过，`--drop` 捞到的 4077 个命中全是动画/计时器的假阳性。

现在 hp_opp 能从 1.0000 掉到 0.8496，所以：
  快照 A（满血） → 打掉 ~10% → 快照 B（差分）
真正的血量字段必须在这 4 秒里**下降 1000~3000000**（int32 原始值量级），
这个判据几乎没有别的东西能满足。
"""
import subprocess, time, os, sys

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")


def sh(cmd, timeout=300):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, text=True, timeout=timeout)


def pid():
    out = sh("su -c 'pidof com.tencent.KiHan'").stdout.strip()
    return out.split()[0] if out else None


def itap(x, y):
    sh("input tap %d %d" % (x, y), timeout=20)


def reset_hp():
    for x in (700, 620, 560):
        itap(x, 52)
        time.sleep(0.3)


def main():
    p = pid()
    print("pid", p, flush=True)
    reset_hp()
    time.sleep(0.8)

    vlo, vhi = 1000000, 3105960
    dmin, dmax = 1000, 3000000
    gap = 4200

    cmd = ("su -c '/data/local/tmp/nrthunt --pid %s --drop --i32 "
           "--vlo %d --vhi %d --dmin %d --dmax %d --gap-ms %d --throttle-ms 2 --top 25'"
           % (p, vlo, vhi, dmin, dmax, gap))
    print(cmd, flush=True)
    proc = subprocess.Popen([ADB, "-s", S, "shell", cmd],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True)

    # 快照 A 大约需要 3~5 秒（2.4GB / 限速），等它进到 waiting 再打
    time.sleep(9.0)
    for i in range(26):
        itap(2340, 1200)
        time.sleep(0.16)

    try:
        out = proc.communicate(timeout=180)[0]
    except subprocess.TimeoutExpired:
        proc.kill()
        out = proc.communicate()[0]
    print(out[-4000:])


if __name__ == "__main__":
    main()
