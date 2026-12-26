#!/usr/bin/env python
"""
ninja.py —— 训练场「更换忍者」全流程（已实测走通）

背景
----
训练场右上角「更换 (776,90)」进入选人页，页面结构：
  顶部  我方忍者名 / 更换 / 复位 / 场景 / 键位 / 音乐 / 更换(敌方)
  中部  「忍者 | 通灵 | 秘卷」三个页签
  搜索框 「点击输入搜索」(x≈1240, y≈500)，右侧 X 清空
  网格  点搜索后整个网格消失，只剩搜索结果；按 S / A / B 等级从左到右成堆排列
  底部  蓝色「确定」按钮 (1630, 1265)

中文输入的坑（实测结论）
------------------------
1. `adb shell input text 带土` → 失败（Java 层抛异常，只支持 ASCII）
2. 宿主 `keybd_event` 敲字母只能进拼音字母，`input keyevent KEYCODE_*` 也一样，
   输入法的候选窗在雷电里根本不渲染 → 拿不到中文
3. 宿主剪贴板 + Ctrl+V → 雷电不吃（Unity 输入框没有粘贴实现）
4. **可用方案：装 ADBKeyboard（`com.android.adbkeyboard`），然后广播**
   ```
   am broadcast -a ADB_INPUT_TEXT --es msg 带土
   ```
   注意：APK 必须从 /sdcard 安装（`pm install /data/local/tmp/x.apk` 会
   `INSTALL_FAILED_MEDIA_UNAVAILABLE: Failed to restorecon`），
   而且必须用 `su -c 'settings put secure default_input_method ...'` 强制切换 IME，
   `ime set` 会报「Unknown input method ... cannot be selected」。

已实测的成功序列（2026-11-03，pid 21083）
----------------------------------------
    R.tap(776, 90)                 # 打开选人页
    R.tap(1240, 500)               # 聚焦搜索框（IME 启动）
    adb broadcast ADB_INPUT_TEXT msg=带土
    R.tap(512, 620)                # 选 S 卡（忍战带土）
    R.tap(1630, 1265)              # 确定
    → 左上角变「宇智波带土[忍界大战]」

搜索结果卡片坐标（2560x1440，搜索「带土」时是 4 张）
----------------------------------------------------
    S 卡 (512, 620)   ← 宇智波带土[忍界大战]
    A 卡 (620, 620)
    A 卡 (700, 620)
    B 卡 (780, 620)
"""
import os
import subprocess
import time

import relaunch as R

ADB = os.environ.get("NRT_ADB", "D:/leidian/LDPlayer14/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "emulator-5554")

# 选人页坐标（2560x1440）
CHANGE_BTN = (776, 90)
SEARCH_BOX = (1240, 500)
SEARCH_X = (1453, 447)          # 搜索框右侧 X（清空）
OK_BTN = (1630, 1265)
TAB_NINJA = (280, 300)

# 搜索结果卡片（搜索词不同位置会变，见 docstring）
CARD_SLOT_X = (512, 620, 700, 780)
CARD_Y = 620

IME_PKG = "com.android.adbkeyboard/.AdbIME"
PINYIN_IME = "com.android.inputmethod.pinyin/.InputService"


def sh(cmd, timeout=20):
    return R.sh(cmd, timeout=timeout)


def ensure_ime():
    """确保 ADBKeyboard 已安装并设为默认输入法。返回 True 表示可用。"""
    out = sh("pm list packages | grep adbkeyboard").stdout or ""
    if "adbkeyboard" not in out:
        print("[ninja] ADBKeyboard 未安装，见 docstring 的安装说明")
        return False
    cur = (sh("settings get secure default_input_method").stdout or "").strip()
    if "adbkeyboard" not in cur:
        R.su("settings put secure enabled_input_methods %s:%s" % (IME_PKG, PINYIN_IME))
        R.su("settings put secure default_input_method %s" % IME_PKG)
        time.sleep(0.8)
        cur = (sh("settings get secure default_input_method").stdout or "").strip()
        print("[ninja] 切换输入法 ->", cur)
    return "adbkeyboard" in cur


def type_text(text, wait=1.6):
    """通过 ADBKeyboard 广播输入中文。"""
    r = sh("am broadcast -a ADB_INPUT_TEXT --es msg %s" % text)
    ok = "result=0" in (r.stdout or "")
    time.sleep(wait)
    return ok


def clear_text(wait=0.9, n=12):
    """清空当前输入框。三条路都试过，可靠性排序：

    1. `am broadcast -a ADB_CLEAR_TEXT` —— **无效**（Unity 输入框不响应）
    2. `KEYCODE_MOVE_END` + 连发 `KEYCODE_DEL` —— 时灵时不灵
    3. **点搜索框右侧的 X（SEARCH_X）—— 最可靠**，本函数用这个
    """
    R.tap(*SEARCH_X, wait=wait)


def clear_by_del(n=12, wait=0.9):
    """备用清空：MOVE_END + 连发 DEL。"""
    sh("input keyevent KEYCODE_MOVE_END")
    for _ in range(n):
        sh("input keyevent KEYCODE_DEL")
    time.sleep(wait)


def open_select():
    R.tap(*CHANGE_BTN, wait=2.6)


def clear_search():
    R.tap(*SEARCH_X, wait=1.0)


def search(keyword):
    """在已打开的选人页里搜索，返回是否成功。会先清空输入框。"""
    R.tap(*SEARCH_BOX, wait=1.0)
    clear_text()
    return type_text(keyword)


def pick_slot(i, confirm=True):
    """点第 i 张搜索结果卡（0-based），可选直接确定。"""
    x = CARD_SLOT_X[i]
    R.tap(x, CARD_Y, wait=1.2)
    if confirm:
        R.tap(*OK_BTN, wait=2.6)


def current_name():
    """读左上角我方忍者名（走 shot.py 整幅 + 裁名字区）。
    返回裁好的 PIL 图，调用方自己看。不做 OCR。"""
    import shot
    from PIL import Image
    im = shot.full()
    return Image.fromarray(im[30:90, 240:900])


def switch(keyword, slot=0, name="?"):
    """一步到位：打开选人页 → 搜索 → 选第 slot 张 → 确定。"""
    if not ensure_ime():
        return False
    open_select()
    if not search(keyword):
        print("[ninja] 输入失败")
        return False
    pick_slot(slot)
    print("[ninja] 已选 %s（slot %d），焦点 %s" % (name, slot, R.focus()))
    return True


# 三个目标忍者（用户 m12804 指定）的搜索词与卡片槽位
TARGETS = {
    "忍战带土": {"keyword": "带土", "slot": 0},
    "暴怒带土": {"keyword": "暴怒", "slot": 0},
    "侠隐佐助": {"keyword": "佐助", "slot": 0},
}


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--ime", action="store_true", help="只检查/修复输入法")
    ap.add_argument("--list", action="store_true", help="列出目标忍者")
    ap.add_argument("--switch", default="", help="按名字切换，如 忍战带土")
    ap.add_argument("--slot", type=int, default=-1, help="覆盖默认卡片槽位")
    ap.add_argument("--name", action="store_true", help="抓当前忍者名截图")
    args = ap.parse_args()

    if args.list:
        for k, v in TARGETS.items():
            print("%-8s 搜索「%s」 槽位 %d" % (k, v["keyword"], v["slot"]))
        return
    if args.ime:
        print("[ninja] ime ok =", ensure_ime())
        return
    if args.name:
        p = "../.cap/name.png"
        current_name().save(p)
        print(p)
        return
    if args.switch:
        t = TARGETS.get(args.switch)
        if not t:
            print("[ninja] 未登记:", args.switch)
            return
        slot = t["slot"] if args.slot < 0 else args.slot
        switch(t["keyword"], slot, args.switch)
        return
    print(__doc__)


if __name__ == "__main__":
    main()
