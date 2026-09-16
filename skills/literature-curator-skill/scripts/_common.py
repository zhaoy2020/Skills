#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""literature-curator-skill 共享工具：HTTP、限速、文本规范化、文件读写。

仅依赖 Python 标准库。所有脚本通过 scripts/ 目录直接 import 本模块。
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import html
from datetime import datetime, timezone

USER_AGENT = "literature-curator-skill/1.0 (academic literature retrieval; python-urllib)"

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(SKILL_ROOT, "assets")


# ---------------------------------------------------------------------------
# 环境变量
# ---------------------------------------------------------------------------

def ncbi_api_key() -> str:
    return os.environ.get("NCBI_API_KEY", "").strip()


def contact_email() -> str:
    """polite pool 邮箱：OpenAlex / Crossref / Unpaywall 都建议提供。"""
    for name in ("CURATOR_MAILTO", "OPENALEX_MAILTO", "CROSSREF_MAILTO", "UNPAYWALL_EMAIL"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def unpaywall_email() -> str:
    return os.environ.get("UNPAYWALL_EMAIL", "").strip() or contact_email()


def semanticscholar_api_key() -> str:
    return os.environ.get("S2_API_KEY", "").strip()


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

_HOST_INTERVAL = {
    "eutils.ncbi.nlm.nih.gov": 0.36,
    "www.ncbi.nlm.nih.gov": 0.5,
    "export.arxiv.org": 3.0,
    "arxiv.org": 1.5,
    "www.ebi.ac.uk": 0.25,
    "api.crossref.org": 0.25,
    "api.openalex.org": 0.15,
    "api.semanticscholar.org": 1.1,
    "api.biorxiv.org": 0.5,
    "api.unpaywall.org": 0.25,
    "doi.org": 1.0,
}

_host_locks: dict[str, threading.Lock] = {}
_host_last: dict[str, float] = {}
_locks_guard = threading.Lock()


def _host_lock(host: str) -> threading.Lock:
    with _locks_guard:
        if host not in _host_locks:
            _host_locks[host] = threading.Lock()
        return _host_locks[host]


def _interval(host: str) -> float:
    base = _HOST_INTERVAL.get(host, 0.2)
    if host == "eutils.ncbi.nlm.nih.gov" and ncbi_api_key():
        return 0.12
    return base


def _throttle(host: str) -> None:
    """同一主机串行化并保证最小请求间隔，避免触发限流。"""
    with _host_lock(host):
        wait = _host_last.get(host, 0.0) + _interval(host) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _host_last[host] = time.monotonic()


def http_get(url: str, headers: dict | None = None, timeout: int = 40,
             retries: int = 3) -> bytes:
    """带限速与指数退避的 GET。"""
    host = urllib.parse.urlsplit(url).netloc
    req_headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if headers:
        req_headers.update(headers)
    last_error: Exception | None = None
    for attempt in range(retries):
        _throttle(host)
        try:
            request = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code in (408, 425, 429, 500, 502, 503, 504):
                time.sleep(2 ** attempt + 1)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last_error = exc
            time.sleep(2 ** attempt + 1)
    raise RuntimeError(f"请求失败（重试 {retries} 次）：{url} -> {last_error}")


def get_json(url: str, headers: dict | None = None, timeout: int = 40) -> dict | list:
    raw = http_get(url, headers=headers, timeout=timeout)
    return json.loads(raw.decode("utf-8", errors="replace"))


def get_text(url: str, headers: dict | None = None, timeout: int = 40) -> str:
    return http_get(url, headers=headers, timeout=timeout).decode("utf-8", errors="replace")


def download_file(url: str, out_path: str, timeout: int = 120) -> int:
    """下载文件并返回字节数。"""
    data = http_get(url, headers={"Accept": "application/pdf,*/*"}, timeout=timeout)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as handle:
        handle.write(data)
    return len(data)


# ---------------------------------------------------------------------------
# 文本规范化
# ---------------------------------------------------------------------------

_KNOWN_TAG = re.compile(
    r"</?(?:i|b|em|strong|sub|sup|p|span|div|br|italic|bold|smallcaps)"
    r"(?:\s[^<>]{0,120})?/?>", re.IGNORECASE)


def clean_text(text: str | None) -> str:
    """去 HTML 实体与常见标记、压缩空白。

    检索库常返回 `&lt;i&gt;Peptostreptococcus'&lt;/i&gt;` 这类转义标记，
    不解码会让标题比对与导出结果带上噪声。只清理已知标签，
    避免误删 `p < 0.05` 之类正常文本。
    """
    if not text:
        return ""
    value = html.unescape(str(text))
    value = _KNOWN_TAG.sub(" ", value)
    return re.sub(r"\s+", " ", value).strip()


def strip_jats(text: str | None) -> str:
    return clean_text(re.sub(r"<[^>]+>", " ", text or ""))


def split_authors(author_string: str) -> list[str]:
    if not author_string:
        return []
    parts = re.split(r";|,\s*(?=[A-Z])|\band\b", author_string)
    return [p.strip() for p in parts if p and p.strip()]


def normalize_doi(doi: str | None) -> str:
    value = (doi or "").strip()
    if not value:
        return ""
    value = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", value, flags=re.I)
    value = re.sub(r"^doi:\s*", "", value, flags=re.I)
    return value.strip().strip(".").lower()


_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "and", "or", "to", "with", "by",
    "from", "at", "as", "is", "are", "be", "using", "via", "into", "over",
}


def norm_title(title: str | None) -> str:
    """标题归一化：去重音、去标点与停用词、统一小写。"""
    text = unicodedata.normalize("NFKD", (title or "").lower())
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", text)
    tokens = [t for t in text.split() if t and t not in _STOPWORDS]
    return " ".join(tokens)


def title_tokens(title: str | None) -> set[str]:
    return set(norm_title(title).split())


def title_similarity(left: str | None, right: str | None) -> float:
    """词元集合相似度，返回 0~1。

    主判据是 Jaccard；当较短标题的每个词都出现在较长标题中（副标题变体）时，
    用包含度补充，避免"同一文献带副标题"被误判为不同文献。
    """
    a, b = title_tokens(left), title_tokens(right)
    if not a or not b:
        return 0.0
    intersection = len(a & b)
    jaccard = intersection / len(a | b)
    if min(len(a), len(b)) >= 5:
        containment = intersection / min(len(a), len(b))
        return max(jaccard, containment * 0.95)
    return jaccard


def year_of(record: dict) -> str:
    value = str(record.get("year") or "")
    match = re.search(r"\d{4}", value)
    return match.group(0) if match else ""


def slugify(text: str, fallback: str = "run") -> str:
    value = unicodedata.normalize("NFKD", (text or "").lower())
    value = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", value).strip("-")
    value = re.sub(r"-{2,}", "-", value)
    if not value:
        return fallback
    return value[:60]


def extract_surname(author: str) -> str:
    """兼容 "Smith J"（姓在前）与 "John Smith"（姓在后）两种作者串格式。"""
    text = (author or "").strip()
    if not text:
        return "anon"
    if "," in text:
        candidate = text.split(",")[0].strip()
    else:
        tokens = text.split()
        if len(tokens) == 1:
            candidate = tokens[0]
        else:
            last = tokens[-1]
            initial_like = len(last) <= 2 or (last.isupper() and len(last) <= 3)
            candidate = tokens[0] if initial_like else last
    cleaned = re.sub(r"[^A-Za-z]", "", candidate)
    return cleaned or "anon"


def first_title_word(title: str) -> str:
    for token in re.findall(r"[A-Za-z]+", title or ""):
        if token.lower() not in ("a", "an", "the", "on", "in", "of", "for", "and", "with"):
            return token
    return ""


def safe_filename(text: str, fallback: str = "file") -> str:
    value = re.sub(r"[^\w\-.]+", "_", (text or ""), flags=re.UNICODE)
    value = value.strip("_.")
    return value[:120] or fallback


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# 文件读写
# ---------------------------------------------------------------------------

def read_json(path: str) -> dict | list:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: str, payload) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def load_query_config(path: str) -> dict[str, dict]:
    """读取检索配置：值为字符串或 {"query": ..., "params": {...}}，统一为 dict。"""
    raw = read_json(path)
    if not isinstance(raw, dict):
        raise ValueError(f"检索配置必须是 JSON 对象：{path}")
    config: dict[str, dict] = {}
    for database, value in raw.items():
        if database.startswith("_"):
            continue
        if isinstance(value, str):
            config[database] = {"query": value, "params": {}}
        elif isinstance(value, dict):
            config[database] = {
                "query": str(value.get("query", "")),
                "params": dict(value.get("params", {}) or {}),
            }
        else:
            raise ValueError(f"配置项 {database} 必须是字符串或对象")
    return config


def init_console() -> None:
    """Windows 控制台强制 UTF-8，避免非 GBK 字符导致崩溃。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)
