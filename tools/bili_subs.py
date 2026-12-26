"""直接问 B 站要官方 AI 字幕（player/v2 的 subtitle.subtitles[].subtitle_url）。

背景：本地 whisper 转写 2 小时片子要 30+ 分钟，而 B 站自己已经有 AI 字幕，
直接拿 json 是零成本。之前「shim 走 playurl 时 subtitles 恒空」的结论是
**yt-dlp 那条路的问题**（playurl 不含字幕信息），不代表 API 拿不到。

★ 必须登录态：`player/v2` 未登录时 `subtitle.subtitles` **恒为空**。
  实测（2026-11-08）：不带 cookie → 0 条；带 SESSDATA → 1 条 `lan=ai-zh`。
  cookie 从环境变量 `BILI_SESSDATA` 读，不写死在源码里（账号凭证，不进 git）。

用法：
  $env:BILI_SESSDATA = "..."           # 从浏览器 document.cookie 里取 SESSDATA
  py -u tools/bili_subs.py --bvid BV1W7Hh6mEJh
  py -u tools/bili_subs.py --bvid BV1W7Hh6mEJh --out .cap/video/BVxxx.srt
"""
import argparse
import json
import os
import sys
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

SESSDATA = os.environ.get("BILI_SESSDATA", "").strip()

HEAD = {"User-Agent": UA, "Referer": "https://www.bilibili.com/"}
if SESSDATA:
    HEAD["Cookie"] = "SESSDATA=" + SESSDATA


def api(url):
    req = urllib.request.Request(url, headers=HEAD)
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))


def fmt_ts(t):
    h, m, s = int(t // 3600), int((t % 3600) // 60), t % 60
    return ("%02d:%02d:%06.3f" % (h, m, s)).replace(".", ",")


def to_srt(items):
    out = []
    for i, it in enumerate(items, 1):
        out.append(str(i))
        out.append("%s --> %s" % (fmt_ts(it["from"]), fmt_ts(it["to"])))
        out.append(it["content"].strip())
        out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bvid", required=True)
    ap.add_argument("--page", type=int, default=1, help="分P 序号，默认 1")
    ap.add_argument("--out", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    if not SESSDATA:
        print("[bili] 警告：未设 BILI_SESSDATA，AI 字幕会返回 0 条")

    d = api("https://api.bilibili.com/x/web-interface/view?bvid=%s" % a.bvid)
    if d.get("code") != 0:
        print("[bili] view 失败:", d.get("code"), d.get("message"))
        return 1
    v = d["data"]
    pages = v.get("pages") or [{"cid": v["cid"], "part": v["title"]}]
    print("[bili] %s" % v["title"])
    print("[bili] aid=%s 分P=%d" % (v["aid"], len(pages)))
    pg = pages[min(a.page, len(pages)) - 1]
    cid = pg["cid"]
    print("[bili] 取 P%d cid=%s %s" % (a.page, cid, pg.get("part", "")))

    p = api("https://api.bilibili.com/x/player/v2?aid=%s&cid=%s" % (v["aid"], cid))
    print("[bili] player/v2 code =", p.get("code"), p.get("message"))
    if p.get("code") != 0:
        return 1
    sub = (p.get("data") or {}).get("subtitle") or {}
    subs = sub.get("subtitles") or []
    print("[bili] 字幕轨 %d 条" % len(subs))
    for s in subs:
        print("   lan=%s lan_doc=%s ai_status=%s ai_type=%s"
              % (s.get("lan"), s.get("lan_doc"), s.get("ai_status"), s.get("ai_type")))
    if not subs:
        print("[bili] 没有字幕轨。未登录 / 该视频未生成 AI 字幕 / 被限制。")
        return 2

    # 优先挑中文（ai-zh）
    pick = None
    for s in subs:
        if (s.get("lan") or "").startswith(("ai-zh", "zh")):
            pick = s
            break
    pick = pick or subs[0]
    url = pick["subtitle_url"]
    if url.startswith("//"):
        url = "https:" + url
    body = api(url)
    items = body.get("body") or []
    print("[bili] 正文 %d 条（%s）" % (len(items), pick.get("lan_doc")))
    if items:
        print("[bili] 首条:", json.dumps(items[0], ensure_ascii=False)[:160])
        print("[bili] 末条:", json.dumps(items[-1], ensure_ascii=False)[:160])
        dur = items[-1]["to"]
        print("[bili] 覆盖到 %.1fs（%.1f 分钟）" % (dur, dur / 60.0))

    out = a.out or os.path.join(".cap", "video", a.bvid + ".bili.srt")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(to_srt(items))
    print("[bili] ->", out, os.path.getsize(out), "B")

    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        print("[bili] ->", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
