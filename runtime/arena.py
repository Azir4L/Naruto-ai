#!/usr/bin/env python
"""
arena.py —— 一键把游戏送回训练场（自由练习），并重启 nrtact / nrtread

每天/每次崩溃后都要走一遍这套流程，实测最稳的顺序（2026-11-03 复核）：

    1. force-stop 挡路的第三方 app（com.qy.mtjq.ld 会抢焦点）
    2. am force-stop com.tencent.KiHan → am start MainActivity
    3. 等 30 s（着色器预热）
    4. 若焦点跑到 com.itop.gcloud.msdk.pixui.webview.WebViewActivity → KEYCODE_BACK
    5. 勾选协议 (208,1213) → 与安卓好友玩 (2120,1075) → 选服开始游戏 (1275,1205)
    6. 关活动弹窗 X (2392,55)
    7. 决斗场 (1288,707) → 练习 (2386,992) → 自由练习 (1280,939)
    8. 重启 nrtact / nrtread，重建 adb forward
    9. 校验：hp_self > 0.5 且亮点数 == 4

用法
----
    py arena.py                # 全流程
    py arena.py --check        # 只校验当前是否在训练场
    py arena.py --soft         # 不重启 app，只重导航 + 重启 daemon
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fastshot as F
import relaunch as R

ADB = os.environ.get("NRT_ADB", "D:/leidian/LDPlayer14/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "emulator-5554")

T_PROTOCOL = (208, 1213)
T_QQ = (2120, 1075)
T_SERVER = (1275, 1205)
T_NOTICE = (2164, 176)
T_POPUP_X = (2392, 55)
T_DUEL = (1288, 707)
T_PRACTICE = (2386, 992)
T_FREE = (1280, 939)

PKG = "com.tencent.KiHan"
BLOCKERS = ("com.qy.mtjq.ld",)


def focus():
    return R.focus()


def in_webview():
    return "WebViewActivity" in focus()


def pid():
    out = R.sh("pidof %s" % PKG).stdout.strip()
    return int(out.split()[0]) if out else 0


def bars():
    return F.state()


def healthy(min_hp=0.5, want_orbs=4):
    b = bars()
    lit = sum(1 for v in b["orbs_detail"] if v > 0.15)
    return b["hp_self"] >= min_hp and lit == want_orbs, b, lit


def restart_daemons(p):
    R.su("pkill -x nrtact; pkill -x nrtread; sleep 0.5")
    R.su("chmod 755 /data/local/tmp/nrtact /data/local/tmp/nrtread")
    R.su("setsid /data/local/tmp/nrtact --tcp 9701 </dev/null "
         ">/data/local/tmp/act.log 2>&1 &")
    R.su("setsid /data/local/tmp/nrtread --tcp 9703 --pid %d </dev/null "
         ">/data/local/tmp/read.log 2>&1 &" % p)
    time.sleep(1.2)
    for port in ("9701", "9703", "9702"):
        subprocess.run([ADB, "-s", SERIAL, "forward", "tcp:%s" % port, "tcp:%s" % port],
                       capture_output=True)
    # ★ 2026-12-08：nrtread 已按新 pid 重启，但 nrt_state 的 pid 缓存里可能
    #   还是崩溃前的旧 pid（daemon 的 P 命令回旧值）。这里强制对齐一次，
    #   否则后续 cat /proc/<旧pid>/maps 会拿到 0 行、定位静默失败。
    try:
        import nrt_state as _S
        _S.refresh_pid()
    except Exception:
        pass


def navigate():
    R.tap(*T_DUEL, wait=4.5)
    R.tap(*T_PRACTICE, wait=4.5)
    R.tap(*T_FREE, wait=9.0)


def ensure(soft=False, verbose=True):
    """把游戏送回训练场。返回 pid（失败返回 0）。"""
    ok, b, lit = healthy()
    if ok:
        if verbose:
            print("[arena] 已在训练场  hp=%.3f  点=%d" % (b["hp_self"], lit))
        return pid()

    if not soft:
        for pkg in BLOCKERS:
            R.su("am force-stop %s" % pkg)
        R.su("am force-stop %s; sleep 2" % PKG)
        R.su("am start -n %s/%s.MainActivity" % (PKG, PKG))
        if verbose:
            print("[arena] 启动游戏，等着色器预热 30 s …")
        time.sleep(30)
        if in_webview():
            R.sh("input keyevent KEYCODE_BACK")
            time.sleep(2.0)
        # 登录链（已登录会跳过后两步）
        R.tap(*T_PROTOCOL, wait=1.2)
        R.tap(*T_QQ, wait=6.0)
        R.tap(*T_SERVER, wait=20.0)
        R.tap(*T_NOTICE, wait=2.5)
        if in_webview():
            R.sh("input keyevent KEYCODE_BACK")
            time.sleep(2.0)
        R.tap(*T_POPUP_X, wait=2.0)

    navigate()
    b = bars()
    if b["hp_self"] <= 0.05:
        # 还在读条/过场，再等
        for _ in range(6):
            time.sleep(5)
            b = bars()
            if b["hp_self"] > 0.05:
                break

    p = pid()
    if p:
        restart_daemons(p)
    ok, b, lit = healthy()
    if verbose:
        print("[arena] %s  pid=%s  hp=%.3f/%.3f  点=%d %s" % (
            "就位" if ok else "仍未就位", p, b["hp_self"], b["hp_opp"], lit,
            ["%.2f" % v for v in b["orbs_detail"]]))
    return p if ok else 0


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--soft", action="store_true")
    args = ap.parse_args()
    if args.check:
        ok, b, lit = healthy()
        print("训练场就位:", ok, " hp=%.3f/%.3f  点=%d  pid=%s" % (
            b["hp_self"], b["hp_opp"], lit, pid()))
        return 0 if ok else 1
    p = ensure(soft=args.soft)
    return 0 if p else 1


if __name__ == "__main__":
    sys.exit(main())
