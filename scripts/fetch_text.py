#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch a URL and dump stripped text to a file. Keeps context small."""
import sys, re, os, hashlib
import urllib.request, gzip, io

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

def fetch(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept-Encoding": "gzip",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        return raw

def decode(raw, ctype=""):
    for enc in ("utf-8", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "ignore")

def strip(html):
    html = re.sub(r"(?is)<script.*?</script>", " ", html)
    html = re.sub(r"(?is)<style.*?</style>", " ", html)
    html = re.sub(r"(?is)<!--.*?-->", " ", html)
    html = re.sub(r"(?i)<br\s*/?>", "\n", html)
    html = re.sub(r"(?i)</(p|div|h1|h2|h3|h4|li|tr|table)>", "\n", html)
    html = re.sub(r"(?i)<img[^>]*alt=\"([^\"]*)\"[^>]*>", r"[图:\1]", html)
    html = re.sub(r"(?s)<[^>]+>", " ", html)
    html = html.replace("&nbsp;", " ").replace("&ldquo;", "“").replace("&rdquo;", "”")
    html = html.replace("&middot;", "·").replace("&amp;", "&").replace("&gt;", ">").replace("&lt;", "<")
    html = html.replace("&quot;", '"').replace("&#39;", "'")
    html = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))), html)
    lines = [re.sub(r"[ \t\u3000]+", " ", l).strip() for l in html.split("\n")]
    lines = [l for l in lines if l]
    return "\n".join(lines)

def main():
    outdir = sys.argv[1]
    urls = sys.argv[2:]
    os.makedirs(outdir, exist_ok=True)
    for u in urls:
        try:
            raw = fetch(u)
            text = strip(decode(raw))
        except Exception as e:
            print("FAIL", u, type(e).__name__, e)
            continue
        name = hashlib.md5(u.encode()).hexdigest()[:8] + ".txt"
        p = os.path.join(outdir, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write("URL: " + u + "\n\n" + text)
        print("OK", u, len(text), "->", p)

main()
