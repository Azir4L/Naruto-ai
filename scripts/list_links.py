#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch URL(s), list <a href> + anchor text, filtered by keyword regex."""
import sys, re, gzip
import urllib.request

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

def decode(raw):
    for enc in ("utf-8", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "ignore")

def main():
    kw = sys.argv[1]
    urls = sys.argv[2:]
    pat = re.compile(kw)
    seen = set()
    for u in urls:
        try:
            html = decode(fetch(u))
        except Exception as e:
            print("FAIL", u, type(e).__name__, e)
            continue
        for m in re.finditer(r'(?is)<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html):
            href, inner = m.group(1), m.group(2)
            text = re.sub(r"(?s)<[^>]+>", "", inner)
            text = re.sub(r"\s+", " ", text).strip()
            if not text or not pat.search(text):
                continue
            key = (text, href)
            if key in seen:
                continue
            seen.add(key)
            print(f"{text}\t{href}")

main()
