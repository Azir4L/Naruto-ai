# -*- coding: utf-8 -*-
"""gc_artifacts.py —— 清理一次性截图/脚本（用户 m00968 设定）

规则（保守优先，宁可漏删不可误删）：
  1. 任何被 docs/*.md 或 .tmp/*.py 提及文件名的截图/脚本 —— 一律保留（它们是结论的证据）。
  2. 今天（含昨天）产生的文件 —— 保留（可能还在用）。
  3. 其余 .cap/*.png 、.tmp/*.png —— 删除（单张 3~4 MB，占盘主力）。
  4. .tmp/*.py 只有 2.9 MB，不是占盘主力 —— 不删，只在 >3 天时按日打包成
     .tmp/_archive/<date>.zip 后删除原文件，保留可复现性。
  5. 绝不触碰：models/ docs/ runtime/ train/ data/ device/ prog/ dist/ ckpt/ scripts/。

用法：
    py scripts/gc_artifacts.py              # dry-run，只报告
    py scripts/gc_artifacts.py --apply      # 真删
    py scripts/gc_artifacts.py --apply --keep-days 3
"""
import argparse
import os
import re
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

NAME_RE = re.compile(r"[A-Za-z0-9_\-]{2,64}\.(?:png|jpg|jpeg|webp|py|js)\b")


def referenced_names():
    """扫 docs/ 与 .tmp/*.py 里出现过的文件名。"""
    names = set()
    docs = os.path.join(ROOT, "docs")
    for dp, _dn, fn in os.walk(docs):
        for f in fn:
            if not f.lower().endswith(".md"):
                continue
            try:
                with open(os.path.join(dp, f), "r", encoding="utf-8", errors="replace") as fh:
                    names.update(NAME_RE.findall(fh.read()))
            except OSError:
                pass
    tmp = os.path.join(ROOT, ".tmp")
    for f in os.listdir(tmp):
        if not f.endswith(".py"):
            continue
        try:
            with open(os.path.join(tmp, f), "r", encoding="utf-8", errors="replace") as fh:
                names.update(NAME_RE.findall(fh.read()))
        except OSError:
            pass
    return names


def is_keep(path, refs, keep_days):
    b = os.path.basename(path)
    if b in refs:
        return "referenced"
    age_d = (time.time() - os.path.getmtime(path)) / 86400.0
    if age_d <= keep_days:
        return "recent(%.1fd)" % age_d
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--keep-days", type=float, default=1.0)
    ap.add_argument("--archive-scripts-after", type=float, default=3.0)
    a = ap.parse_args()

    refs = referenced_names()
    print("[gc] 被 docs/.tmp 引用的文件名：%d 个" % len(refs), flush=True)

    cap = os.path.join(ROOT, ".cap")
    tmp = os.path.join(ROOT, ".tmp")

    # ---- 1) 截图 ----
    kill, keep, keep_mb, kill_mb = [], 0, 0.0, 0.0
    for d in (cap, tmp):
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            p = os.path.join(d, f)
            if not os.path.isfile(p) or not f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                continue
            sz = os.path.getsize(p)
            why = is_keep(p, refs, a.keep_days)
            if why:
                keep += 1
                keep_mb += sz / 1048576.0
            else:
                kill.append(p)
                kill_mb += sz / 1048576.0
    print("[gc] 截图：删除 %d 张 / %.0f MB；保留 %d 张 / %.0f MB"
          % (len(kill), kill_mb, keep, keep_mb), flush=True)

    # ---- 2) 脚本归档 ----
    arch_dir = os.path.join(tmp, "_archive")
    scripts = []
    if os.path.isdir(tmp):
        for f in os.listdir(tmp):
            p = os.path.join(tmp, f)
            if os.path.isfile(p) and f.endswith((".py", ".js")) and is_keep(p, refs, a.keep_days) is None:
                age_d = (time.time() - os.path.getmtime(p)) / 86400.0
                if age_d > a.archive_scripts_after:
                    scripts.append((p, time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(p)))))
    by_day = {}
    for p, day in scripts:
        by_day.setdefault(day, []).append(p)
    print("[gc] 脚本归档：%d 个 -> %d 个日包" % (len(scripts), len(by_day)), flush=True)

    if not a.apply:
        for p in kill[:8]:
            print("   would rm", os.path.relpath(p, ROOT), flush=True)
        if len(kill) > 8:
            print("   ... 还有 %d 张" % (len(kill) - 8), flush=True)
        for day, ps in sorted(by_day.items())[:5]:
            print("   would zip %s <- %d files" % (day, len(ps)), flush=True)
        print("[gc] dry-run，未改动。加 --apply 执行。", flush=True)
        return 0

    n = 0
    for p in kill:
        try:
            os.remove(p)
            n += 1
        except OSError as e:
            print("   rm 失败 %s: %s" % (os.path.relpath(p, ROOT), e), flush=True)
    print("[gc] 已删 %d 张截图，释放 %.0f MB" % (n, kill_mb), flush=True)

    if by_day:
        os.makedirs(arch_dir, exist_ok=True)
    for day, ps in sorted(by_day.items()):
        z = os.path.join(arch_dir, "%s.zip" % day)
        mode = "a" if os.path.exists(z) else "w"
        with zipfile.ZipFile(z, mode, zipfile.ZIP_DEFLATED) as zf:
            have = set(zf.namelist()) if mode == "a" else set()
            for p in ps:
                b = os.path.basename(p)
                if b not in have:
                    zf.write(p, b)
        for p in ps:
            os.remove(p)
        print("   [zip] %s <- %d 个脚本" % (os.path.relpath(z, ROOT), len(ps)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
