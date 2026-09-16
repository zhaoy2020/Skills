#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""下载文献库中标为可获取的全文（PDF 或 Europe PMC 全文 XML），并回写 fulltext 字段。

用法：
    python fetch_fulltext.py --library runs/<slug>/library.json --outdir runs/<slug>/fulltext
    python fetch_fulltext.py --library runs/<slug>/library.json --only rec-0003 rec-0007
    python fetch_fulltext.py --library runs/<slug>/library.json --limit 20

只下载开放获取链接；遇到付费墙或文献海盗站链接会直接跳过并记录原因。

部分数据库（Europe PMC 的 PMC 全文）不提供可直连的 PDF，脚本会改存 JATS 全文 XML，
它是可解析的全文文本，足够后续精读、翻译与引用核对使用。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import (download_file, extract_surname, first_title_word, init_console, log,
                     now_iso, read_json, safe_filename, write_json, write_text)

BLOCKED_HOSTS = ("sci-hub", "scihub", "libgen", "bookfi", "z-lib")
MIN_PDF_BYTES = 10_000
MIN_XML_BYTES = 2_000


def target_filename(record: dict) -> str:
    surname = "anon"
    if record.get("authors"):
        surname = extract_surname(record["authors"][0])
    word = first_title_word(record.get("title", ""))
    stem = f"{surname}{record.get('year', '')}_{word}_{record.get('id', '')}".strip("_")
    return safe_filename(stem, "paper") + ".pdf"


def target_extension(record: dict) -> str:
    kind = (record.get("fulltext") or {}).get("kind") or ""
    if kind == "xml":
        return ".xml"
    url = ((record.get("fulltext") or {}).get("url") or record.get("pdf_url") or "").lower()
    return ".xml" if url.endswith(".xml") or "fulltextxml" in url else ".pdf"


def download_record(record: dict, target_dir: str) -> tuple[str, str]:
    """下载单条记录的全文，返回（本地路径 或 空字符串, 说明/失败原因）。"""
    url = (record.get("fulltext") or {}).get("url") or record.get("pdf_url") or ""
    if not url:
        return "", "没有可用的全文链接"
    lowered = url.lower()
    if any(host in lowered for host in BLOCKED_HOSTS):
        return "", "链接指向文献海盗站，已跳过"
    extension = target_extension(record)
    path = os.path.join(target_dir, os.path.splitext(target_filename(record))[0] + extension)
    minimum = MIN_PDF_BYTES if extension == ".pdf" else MIN_XML_BYTES
    if os.path.exists(path) and os.path.getsize(path) >= minimum:
        return path, "已存在，跳过"
    try:
        size = download_file(url, path)
    except Exception as exc:
        return "", f"下载失败：{exc}"
    with open(path, "rb") as handle:
        head = handle.read(400)
    if extension == ".pdf":
        valid = head.startswith(b"%PDF") and size >= MIN_PDF_BYTES
    else:
        text = head.lstrip()
        valid = (text.startswith(b"<") or text.startswith(b"\xef\xbb\xbf<")) and size >= MIN_XML_BYTES
    if not valid:
        os.remove(path)
        return "", f"返回内容不是有效的{extension[1:].upper()}（{size} 字节）"
    return path, f"已下载 {extension[1:].upper()}（{size // 1024} KB）"


def main(argv: list[str] | None = None) -> int:
    init_console()
    parser = argparse.ArgumentParser(description="下载文献库中的开放获取全文")
    parser.add_argument("--library", "-l", required=True, help="library.json 路径")
    parser.add_argument("--outdir", "-o", default="", help="PDF 目录；默认 <library 所在目录>/fulltext")
    parser.add_argument("--only", nargs="+", default=[], help="只处理指定记录 id")
    parser.add_argument("--limit", type=int, default=0, help="最多下载多少条")
    parser.add_argument("--parallel", type=int, default=3, help="并发下载数")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)

    library = read_json(args.library)
    if not isinstance(library, dict) or "records" not in library:
        print("错误：library.json 结构不正确。", file=sys.stderr)
        return 2
    records = library["records"]
    target_dir = args.outdir or os.path.join(os.path.dirname(os.path.abspath(args.library)), "fulltext")
    os.makedirs(target_dir, exist_ok=True)

    candidates = [r for r in records
                  if (args.only and r.get("id") in args.only)
                  or (not args.only and (r.get("fulltext") or {}).get("url")
                      and (r.get("fulltext") or {}).get("status") in ("available", "abstract_only", "unavailable")
                      and (r.get("fulltext") or {}).get("source") not in ("publisher", ""))]
    if args.limit:
        candidates = candidates[:args.limit]
    if not candidates:
        print("没有需要下载的记录（逐条检查 fulltext.status 与 fulltext.url）。")
        return 0

    results: dict[str, str] = {}

    def worker(record):
        path, message = download_record(record, target_dir)
        return record, path, message

    with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        for record, path, message in pool.map(worker, candidates):
            results[record.get("id", "")] = message
            if path:
                record["fulltext"].update({"status": "downloaded", "path": path})
                if record["fulltext"].get("pdf_url") in ("", None):
                    record["fulltext"]["url"] = record["fulltext"].get("url", "")
            log(f"[{record.get('id')}] {message}")

    library["updated_at"] = now_iso()
    library.setdefault("counts", {})["fulltext_downloaded"] = sum(
        1 for r in records if (r.get("fulltext") or {}).get("status") == "downloaded")
    write_json(args.library, library)

    downloaded = sum(1 for r in records if (r.get("fulltext") or {}).get("status") == "downloaded")
    lines = ["# 全文下载报告", "", f"执行时间：{now_iso()}",
             f"目标目录：{target_dir}", f"已下载累计：{downloaded} / {len(records)}",
             "", "| 记录 | 结果 |", "| --- | --- |"]
    lines += [f"| {rid} | {message} |" for rid, message in results.items()]
    write_text(os.path.join(os.path.dirname(os.path.abspath(args.library)), "fulltext_report.md"),
               "\n".join(lines) + "\n")

    print(json.dumps({"candidates": len(candidates), "downloaded_total": downloaded,
                      "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
