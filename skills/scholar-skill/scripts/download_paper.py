#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scholar-skill 文献全文下载工具。

支持三种输入方式（三选一）：
  --arxiv 2401.01234         按 arXiv ID 下载（自动匹配 v 最新版本）
  --url https://.../x.pdf    直接下载指定 URL
  --doi 10.1000/xyz123       按 DOI 跳转下载（跟随 doi.org 重定向）

示例：
  python download_paper.py --arxiv 2401.01234 --outdir papers/
  python download_paper.py --doi 10.1038/s41586-024-00000-0 --outdir papers/

仅依赖 Python 标准库。下载失败时打印原因并返回非零退出码。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


USER_AGENT = "scholar-skill/0.1 (research automation; mailto:research@example.com)"


def _safe_filename(name: str) -> str:
    name = re.sub(r"[^\w\-.]", "_", name, flags=re.UNICODE)
    return name.strip("_") or "paper"


def _download(url: str, out_path: str, timeout: int = 60) -> None:
    """带重试的下载；服务端 429/5xx 时指数退避。"""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                content = resp.read()
            with open(out_path, "wb") as f:
                f.write(content)
            return
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt + 1)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last_error = exc
            time.sleep(2 ** attempt + 1)
    raise RuntimeError(f"下载失败（重试 3 次后）：{url} -> {last_error}")


def _arxiv_latest(url: str, timeout: int = 30) -> str:
    """arXiv 的 /pdf/ 链接不重定向到最新版，先请求 abs 页拿 canonical 链接。"""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    match = re.search(r'<meta name="citation_pdf_url" content="([^"]+)"', html)
    return match.group(1) if match else url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="scholar-skill 文献全文下载")
    parser.add_argument("--arxiv", type=str, help="arXiv ID，如 2401.01234")
    parser.add_argument("--url", type=str, help="PDF 直链")
    parser.add_argument("--doi", type=str, help="DOI，如 10.1000/xyz123")
    parser.add_argument("--outdir", "-o", type=str, default="papers",
                        help="输出目录（默认 ./papers）")
    parser.add_argument("--name", type=str, default="",
                        help="保存文件名（不含扩展名），缺省自动生成")
    args = parser.parse_args(argv)

    sources = [bool(args.arxiv), bool(args.url), bool(args.doi)]
    if sum(sources) != 1:
        print("错误：--arxiv / --url / --doi 三选一提供。", file=sys.stderr)
        return 2

    if args.arxiv:
        arxiv_id = args.arxiv
        base = f"https://arxiv.org/abs/{arxiv_id}"
        try:
            pdf_url = _arxiv_latest(base)
        except Exception:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}"
        display = arxiv_id
    elif args.url:
        pdf_url = args.url
        display = _safe_filename(args.url)
    else:
        pdf_url = f"https://doi.org/{args.doi}"
        display = args.doi

    os.makedirs(args.outdir, exist_ok=True)
    filename = args.name or _safe_filename(display)
    if not filename.lower().endswith(".pdf"):
        filename += ".pdf"
    out_path = os.path.join(args.outdir, filename)

    print(f"下载中：{pdf_url}", file=sys.stderr)
    try:
        _download(pdf_url, out_path)
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    size = os.path.getsize(out_path)
    if size < 1000:
        print(f"警告：文件过小（{size} 字节），可能不是有效 PDF。", file=sys.stderr)
    print(out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
