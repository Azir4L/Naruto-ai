# -*- coding: utf-8 -*-
"""一键查看采集器状态（读 models/live_status.json）。"""
import os, sys, json, time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = os.path.join(_ROOT, "models", "live_status.json")

def main():
    if not os.path.exists(P):
        print("还没有状态文件：%s" % P)
        print("采集器未启动，或启动的是旧版代码。")
        return 1
    try:
        with open(P, encoding="utf-8") as f:
            d = json.load(f)
    except Exception as e:
        print("状态文件读失败：%r" % (e,))
        return 1
    age = time.time() - float(d.get("updated") or 0)
    print("=" * 56)
    print("采集器状态  %s" % d.get("updated_local"))
    print("  状态         %s%s" % (d.get("state"), "  [录制中]" if d.get("recording") else ""))
    print("  采集器 pid    %s    游戏 pid %s" % (d.get("collector_pid"), d.get("game_pid")))
    print("  静态链       how=%s  cop=%s  tabs=%s" % (d.get("how"), d.get("cop"), d.get("tabs")))
    print("  会话         %s  拍数=%s  最后拍=%ss 前" % (
        d.get("session"), d.get("rows"),
        d.get("last_row_age") if d.get("last_row_age") is not None else "-"))
    if d.get("state") in ("idle_frozen", "idle_chainfail") and d.get("last_reason"):
        print("  备注         %s" % d.get("last_reason"))
    inp = d.get("input")
    if inp is not None:
        print("  按键侧车     %s %s" % ("启用" if inp.get("enabled") else "未启用", inp.get("reason") or ""))
    g = d.get("guard")
    if g:
        print("  预算闸       scan=%s MB  opens=%s  blocked=%s" % (g.get("scan_mb"), g.get("opens"), g.get("blocked")))
    lc = d.get("last_closed")
    if lc:
        print("  上一局       %s  %s  %s拍  %.2fHz  %s" % (
            lc.get("file"), lc.get("why"), lc.get("rows"), lc.get("hz") or 0, lc.get("secs")))
    if age > 10:
        print("  [注意] 状态已 %.0f 秒未更新：采集器可能已停止" % age)
    else:
        print("  刷新正常（%.1f 秒前）" % age)
    print("=" * 56)
    return 0

if __name__ == "__main__":
    sys.exit(main())
