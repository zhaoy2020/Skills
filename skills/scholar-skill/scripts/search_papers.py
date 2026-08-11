#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scholar-skill 多数据库学术文献检索 CLI。

支持数据库：pubmed, arxiv, europepmc, openalex, crossref, google_scholar。
仅依赖 Python 标准库；Google Scholar 需要可选安装 scholarly（见 requirements.txt）。

用法示例：
  python search_papers.py --query "gut microbiome AND machine learning" \
      --databases pubmed arxiv europepmc --max-results 10
  python search_papers.py --config search_config.json --format markdown --output out.md
  python search_papers.py --query "microbiome" --databases pubmed --since 2020 --sort year

输出：
  JSON 记录包含字段：database, title, authors, year, venue, doi, url, abstract,
  extra（库特有字段）。诊断信息输出到 stderr，结果输出到 stdout。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime


# ---------------------------------------------------------------------------
# HTTP 工具
# ---------------------------------------------------------------------------

USER_AGENT = "scholar-skill/0.1 (research automation; mailto:research@example.com)"


def _request(url: str, timeout: int = 30, headers: dict | None = None) -> bytes:
    """GET 请求，带 3 次重试与指数退避。返回响应字节。"""
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt + 1)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last_error = exc
            time.sleep(2 ** attempt + 1)
    raise RuntimeError(f"请求失败（重试 3 次后）: {url} -> {last_error}")


def _get_json(url: str) -> dict | list:
    return json.loads(_request(url).decode("utf-8", errors="replace"))


def _get_text(url: str) -> str:
    return _request(url).decode("utf-8", errors="replace")


def _local_name(tag: str) -> str:
    """去掉 XML 命名空间前缀。"""
    return tag.rsplit("}", 1)[-1]


def _clean_text(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# 各数据库检索后端
# ---------------------------------------------------------------------------

NCBI_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
ARXIV_BASE = "https://export.arxiv.org/api/query"
EPMC_BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
OPENALEX_BASE = "https://api.openalex.org/works"
CROSSREF_BASE = "https://api.crossref.org/works"


def _ncbi_params() -> dict:
    params: dict = {}
    api_key = os.environ.get("NCBI_API_KEY")
    if api_key:
        params["api_key"] = api_key
    return params


def _parse_pubmed_abstract(article: ET.Element) -> str:
    parts = []
    for node in article.iter():
        if _local_name(node.tag) == "AbstractText":
            label = node.get("Label")
            text = _clean_text("".join(node.itertext()))
            if text:
                parts.append(f"{label}: {text}" if label else text)
    return "\n".join(parts)


def _parse_pubmed_record(article: ET.Element) -> dict:
    pmid = ""
    title = ""
    journal = ""
    year = ""
    doi = ""
    authors: list[str] = []

    for node in article.iter():
        name = _local_name(node.tag)
        if name == "PMID" and not pmid:
            pmid = (node.text or "").strip()
        elif name == "ArticleTitle" and not title:
            title = _clean_text("".join(node.itertext()))
        elif name in ("Title", "ISOAbbreviation") and not journal:
            journal = _clean_text("".join(node.itertext()))
        elif name == "Year" and not year:
            year = (node.text or "").strip()
        elif name == "MedlineDate" and not year:
            match = re.search(r"\d{4}", node.text or "")
            if match:
                year = match.group(0)
        elif name == "Author":
            last = node.findtext("LastName") or ""
            fore = node.findtext("ForeName") or node.findtext("Initials") or ""
            collective = node.findtext("CollectiveName") or ""
            name_str = f"{last} {fore}".strip() or collective
            if name_str:
                authors.append(name_str)

    # 只取文章自身的 DOI（PubmedData/ArticleIdList 中的第一枚 doi），
    # 避免把 ReferenceList 中参考文献的 DOI 误当成文章 DOI。
    article_id_list = article.find(".//PubmedData/ArticleIdList")
    if article_id_list is not None:
        for aid in article_id_list.findall("ArticleId"):
            if aid.get("IdType") == "doi":
                doi = (aid.text or "").strip()
                break
    if not doi:
        for eloc in article.iter():
            if _local_name(eloc.tag) == "ELocationID" and eloc.get("EIdType") == "doi":
                doi = _clean_text(eloc.text or "")
                break

    return {
        "database": "pubmed",
        "title": title or "(无标题)",
        "authors": authors,
        "year": year,
        "venue": journal,
        "doi": doi or "",
        "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "",
        "abstract": _parse_pubmed_abstract(article),
        "extra": {"pmid": pmid},
    }


def search_pubmed(query: str, max_results: int = 10, since: str = "") -> list[dict]:
    """PubMed（NCBI E-utilities）。支持完整 PubMed 高级语法。"""
    term = query
    if since:
        term = f"({query}) AND (\"{since}/01/01\"[dp] : \"3000/12/31\"[dp])"
    params = _ncbi_params() | {
        "db": "pubmed",
        "term": term,
        "retmax": str(max_results),
        "retmode": "json",
        "sort": "relevance",
    }
    url = f"{NCBI_BASE}/esearch.fcgi?{urllib.parse.urlencode(params)}"
    data = _get_json(url)
    try:
        pmid_list = data["esearchresult"]["idlist"]
    except (KeyError, TypeError):
        return []
    if not pmid_list:
        return []

    # 无 API key 时遵守 3 req/s 限制
    if not os.environ.get("NCBI_API_KEY"):
        time.sleep(0.36)
    fetch_params = _ncbi_params() | {
        "db": "pubmed",
        "id": ",".join(pmid_list),
        "retmode": "xml",
        "rettype": "abstract",
    }
    url = f"{NCBI_BASE}/efetch.fcgi?{urllib.parse.urlencode(fetch_params)}"
    xml_text = _get_text(url)
    root = ET.fromstring(xml_text)
    records = []
    for node in root.iter():
        if _local_name(node.tag) == "PubmedArticle":
            records.append(_parse_pubmed_record(node))
    return records


ARXIV_NS = {"atom": "http://www.w3.org/2005/Atom",
            "arxiv": "http://arxiv.org/schemas/atom"}


def _parse_arxiv_record(entry: ET.Element) -> dict:
    title = _clean_text(entry.findtext("atom:title", "", ARXIV_NS))
    summary = _clean_text(entry.findtext("atom:summary", "", ARXIV_NS))
    published = entry.findtext("atom:published", "", ARXIV_NS)
    arxiv_id = (entry.findtext("atom:id", "", ARXIV_NS) or "").split("/abs/")[-1]
    authors = [
        _clean_text(name.text or "")
        for name in entry.findall("atom:author/atom:name", ARXIV_NS)
        if _clean_text(name.text or "")
    ]
    pdf_url = ""
    for link in entry.findall("atom:link", ARXIV_NS):
        if link.get("title") == "pdf":
            pdf_url = link.get("href") or ""
    primary_category = ""
    primary_category_node = entry.find("arxiv:primary_category", ARXIV_NS)
    if primary_category_node is not None:
        primary_category = primary_category_node.get("term", "")
    doi = entry.findtext("arxiv:doi", "", ARXIV_NS)
    journal_ref = entry.findtext("arxiv:journal_ref", "", ARXIV_NS)
    return {
        "database": "arxiv",
        "title": title or "(无标题)",
        "authors": authors,
        "year": published[:4] if published else "",
        "venue": f"arXiv:{primary_category}" if primary_category else "arXiv",
        "doi": doi or "",
        "url": f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else "",
        "abstract": summary,
        "extra": {
            "arxiv_id": arxiv_id,
            "pdf_url": pdf_url,
            "journal_ref": journal_ref,
            "published": published,
        },
    }


def search_arxiv(query: str, max_results: int = 10, since: str = "") -> list[dict]:
    """arXiv Atom API。支持 ti:/au:/abs:/cat: 等字段前缀与 AND/OR/ANDNOT。"""
    params = {
        "search_query": query,
        "start": "0",
        "max_results": str(max_results),
        "sortBy": "relevance",
        "sortOrder": "descending",
    }
    url = f"{ARXIV_BASE}?{urllib.parse.urlencode(params)}"
    xml_text = _get_text(url)
    root = ET.fromstring(xml_text)
    records = []
    for entry in root.findall("atom:entry", ARXIV_NS):
        record = _parse_arxiv_record(entry)
        if since and record["year"] and record["year"] < since:
            continue
        records.append(record)
    return records


def search_europepmc(query: str, max_results: int = 10, since: str = "") -> list[dict]:
    """Europe PMC REST API。支持 TITLE:/ABSTRACT:/AUTH: 等字段前缀。"""
    params = {
        "query": query,
        "format": "json",
        "pageSize": str(max_results),
        "sort": "P_PDATE_D desc",
    }
    url = f"{EPMC_BASE}?{urllib.parse.urlencode(params)}"
    data = _get_json(url)
    results = data.get("resultList", {}).get("result", []) or []
    records = []
    for item in results:
        pub_year = str(item.get("pubYear", ""))
        if since and pub_year and pub_year < since:
            continue
        source = item.get("source", "")
        eid = item.get("id", "")
        pmid = item.get("pmid", "")
        pmcid = item.get("pmcid", "")
        records.append({
            "database": "europepmc",
            "title": item.get("title", ""),
            "authors": _split_authors(item.get("authorString", "")),
            "year": pub_year,
            "venue": item.get("journalTitle", ""),
            "doi": item.get("doi", ""),
            "url": f"https://europepmc.org/article/{source}/{eid}" if source and eid else "",
            "abstract": item.get("abstractText", ""),
            "extra": {
                "pmid": pmid,
                "pmcid": pmcid,
                "source": source,
                "is_open_access": item.get("isOpenAccess", ""),
            },
        })
    return records


def _split_authors(author_string: str) -> list[str]:
    return [a.strip() for a in author_string.split(",") if a.strip()]


def _reconstruct_abstract(inverted: dict | None) -> str:
    """把 OpenAlex 的 abstract_inverted_index 还原为正文。"""
    if not inverted:
        return ""
    positions: dict[int, str] = {}
    for word, indexes in inverted.items():
        for pos in indexes:
            positions[pos] = word
    return " ".join(positions[i] for i in sorted(positions))


def search_openalex(query: str, max_results: int = 10, since: str = "") -> list[dict]:
    """OpenAlex works API。search 参数做全字段检索。"""
    params = {"search": query, "per-page": str(max_results)}
    url = f"{OPENALEX_BASE}?{urllib.parse.urlencode(params)}"
    data = _get_json(url)
    results = data.get("results", []) or []
    records = []
    for item in results:
        pub_year = str(item.get("publication_year") or "")
        if since and pub_year and pub_year < since:
            continue
        venue = ""
        primary_location = item.get("primary_location") or {}
        source = primary_location.get("source") or {}
        if source:
            venue = source.get("display_name") or ""
        doi = item.get("doi") or ""
        if doi.startswith("https://doi.org/"):
            doi = doi[len("https://doi.org/"):]
        authors = [
            a.get("author", {}).get("display_name", "")
            for a in (item.get("authorships") or [])
            if a.get("author", {}).get("display_name")
        ]
        oa_location = item.get("best_oa_location") or {}
        records.append({
            "database": "openalex",
            "title": item.get("display_name", ""),
            "authors": authors,
            "year": pub_year,
            "venue": venue,
            "doi": doi,
            "url": item.get("id", ""),
            "abstract": _reconstruct_abstract(item.get("abstract_inverted_index")),
            "extra": {
                "cited_by_count": item.get("cited_by_count"),
                "pdf_url": oa_location.get("pdf_url") or "",
                "is_oa": bool((item.get("open_access") or {}).get("is_oa")),
                "openalex_id": item.get("id", ""),
            },
        })
    return records


def _first_date(item: dict) -> str:
    for key in ("published-print", "published-online", "issued"):
        parts = (item.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            return str(parts[0][0])
    return ""


def _strip_jats(text: str) -> str:
    return re.sub(r"<[^>]+>", " ", text or "")


def search_crossref(query: str, max_results: int = 10, since: str = "") -> list[dict]:
    """Crossref REST API。query.bibliographic 做书目检索。"""
    params = {
        "query.bibliographic": query,
        "rows": str(max_results),
        "sort": "relevance",
        "order": "desc",
    }
    mailto = os.environ.get("CROSSREF_MAILTO")
    if mailto:
        params["mailto"] = mailto
    url = f"{CROSSREF_BASE}?{urllib.parse.urlencode(params)}"
    data = _get_json(url)
    items = data.get("message", {}).get("items", []) or []
    records = []
    for item in items:
        pub_year = _first_date(item)
        if since and pub_year and pub_year < since:
            continue
        authors = []
        for author in item.get("author", []) or []:
            name = " ".join(part for part in
                            (author.get("given", ""), author.get("family", "")) if part)
            if not name:
                name = author.get("name", "")
            if name:
                authors.append(name)
        records.append({
            "database": "crossref",
            "title": (item.get("title") or [""])[0],
            "authors": authors,
            "year": pub_year,
            "venue": (item.get("container-title") or [""])[0],
            "doi": item.get("DOI", ""),
            "url": item.get("URL", ""),
            "abstract": _clean_text(_strip_jats(item.get("abstract", ""))),
            "extra": {
                "type": item.get("type", ""),
                "is_referenced_by_count": item.get("is-referenced-by-count"),
                "relevance_score": item.get("score"),
            },
        })
    return records


def search_google_scholar(query: str, max_results: int = 10, since: str = "") -> list[dict]:
    """Google Scholar：无官方 API，依赖可选安装的 scholarly 库，可能被反爬拦截。

    失败时抛出 RuntimeError，由调用方记录为错误，不阻塞其他数据库。
    """
    try:
        from scholarly import scholarly
    except ImportError:
        raise RuntimeError(
            "Google Scholar 需要 scholarly 库：pip install -r scripts/requirements.txt"
        )

    current_year = datetime.now().year
    kwargs = {"year_low": int(since)} if since else {}
    pubs = scholarly.search_pubs(query, **kwargs)
    records = []
    for pub in pubs:
        if len(records) >= max_results:
            break
        bib = pub.get("bib", {})
        year = str(bib.get("pub_year") or "")
        if since and year and year < since:
            continue
        if year and (int(year) > current_year):
            continue
        records.append({
            "database": "google_scholar",
            "title": bib.get("title", ""),
            "authors": bib.get("author", []) if isinstance(bib.get("author"), list)
            else _split_authors(bib.get("author", "")),
            "year": year,
            "venue": bib.get("venue", ""),
            "doi": bib.get("doi", ""),
            "url": pub.get("pub_url", ""),
            "abstract": bib.get("abstract", ""),
            "extra": {"cites": bib.get("cites"), "gs_id": pub.get("gs_id")},
        })
    return records


REGISTRY = {
    "pubmed": search_pubmed,
    "arxiv": search_arxiv,
    "europepmc": search_europepmc,
    "openalex": search_openalex,
    "crossref": search_crossref,
    "google_scholar": search_google_scholar,
}


# ---------------------------------------------------------------------------
# 去重与输出
# ---------------------------------------------------------------------------

def _dedupe_key(record: dict) -> str:
    if record.get("doi"):
        return "doi:" + record["doi"].lower()
    title = re.sub(r"[^a-z0-9]+", "", (record.get("title") or "").lower())
    return "title:" + title


def dedupe(records: list[dict]) -> list[dict]:
    seen: set[str] = set()
    unique: list[dict] = []
    for record in records:
        key = _dedupe_key(record)
        if key in seen:
            continue
        seen.add(key)
        unique.append(record)
    return unique


def _fmt_authors(authors: list[str], limit: int = 12) -> str:
    if not authors:
        return "(作者未收录)"
    text = ", ".join(authors[:limit])
    if len(authors) > limit:
        text += " 等"
    return text


def records_to_markdown(records: list[dict], title: str, errors: dict[str, str]) -> str:
    lines = [f"# 文献检索结果：{title}", ""]
    lines.append(f"共 {len(records)} 条结果（已跨库去重）。")
    if errors:
        lines.append("")
        lines.append("> 部分数据库检索失败：" + "；".join(f"{k}（{v}）" for k, v in errors.items()))

    by_database: dict[str, list[dict]] = {}
    for record in records:
        by_database.setdefault(record["database"], []).append(record)

    for index, (database, items) in enumerate(sorted(by_database.items()), start=1):
        lines.append("")
        lines.append(f"## {index}. {database}（{len(items)} 条）")
        for i, record in enumerate(items, start=1):
            lines.append("")
            lines.append(f"### [{i}] {record['title']}")
            lines.append(f"- 作者：{_fmt_authors(record['authors'])}")
            meta = []
            if record.get("year"):
                meta.append(f"年份：{record['year']}")
            if record.get("venue"):
                meta.append(f"期刊/来源：{record['venue']}")
            lines.append("- " + " | ".join(meta))
            if record.get("doi"):
                lines.append(f"- DOI：[{record['doi']}](https://doi.org/{record['doi']})")
            if record.get("url"):
                lines.append(f"- 链接：{record['url']}")
            if record.get("extra", {}).get("pdf_url"):
                lines.append(f"- 全文 PDF：{record['extra']['pdf_url']}")
            if record.get("extra", {}).get("cited_by_count") is not None:
                lines.append(f"- 被引次数：{record['extra']['cited_by_count']}")
            abstract = record.get("abstract") or ""
            if abstract:
                lines.append(f"- 摘要：{abstract[:1200]}{'……' if len(abstract) > 1200 else ''}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="scholar-skill 多数据库学术文献检索。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", "-c", type=str,
                        help="JSON 配置文件：{数据库名: 检索式}，数据库名与检索式逐库对应")
    parser.add_argument("--query", "-q", type=str,
                        help="检索式（用于所有 --databases 指定的库）")
    parser.add_argument("--databases", "-d", nargs="+",
                        default=["pubmed", "arxiv", "europepmc", "openalex", "crossref"],
                        help=f"要检索的数据库，可用：{', '.join(REGISTRY)}")
    parser.add_argument("--max-results", "-n", type=int, default=10,
                        help="每个数据库最多返回条数（默认 10）")
    parser.add_argument("--since", type=str, default="",
                        help="仅返回该年份及以后的文献，如 2020")
    parser.add_argument("--format", "-f", choices=["json", "markdown"], default="json",
                        help="输出格式（默认 json）")
    parser.add_argument("--output", "-o", type=str, default="",
                        help="输出文件路径；缺省输出到 stdout")
    parser.add_argument("--sort", choices=["relevance", "year"], default="relevance",
                        help="结果排序：relevance 保持各库相关度序，year 按年份倒序")
    parser.add_argument("--no-dedupe", action="store_true",
                        help="关闭跨库去重")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="输出诊断信息到 stderr")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    # Windows 控制台默认 GBK，强制 stdout 使用 UTF-8，避免含非 GBK 字符时崩溃
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

    args = parse_args(argv)

    if args.config:
        with open(args.config, encoding="utf-8") as f:
            config: dict[str, str] = json.load(f)
        databases = list(config.keys())
        query_map = config
    else:
        if not args.query:
            print("错误：必须提供 --query 或 --config。", file=sys.stderr)
            return 2
        databases = args.databases
        query_map = {db: args.query for db in databases}

    unknown = [db for db in databases if db not in REGISTRY]
    if unknown:
        print(f"错误：未知数据库 {', '.join(unknown)}。可用：{', '.join(REGISTRY)}",
              file=sys.stderr)
        return 2

    records: list[dict] = []
    errors: dict[str, str] = {}
    for db in databases:
        query = query_map[db]
        if args.verbose:
            print(f"[{db}] 检索中：{query}", file=sys.stderr)
        try:
            db_records = REGISTRY[db](query, max_results=args.max_results,
                                      since=args.since)
            records.extend(db_records)
            if args.verbose:
                print(f"[{db}] 获得 {len(db_records)} 条", file=sys.stderr)
        except Exception as exc:  # 单库失败不阻塞整体
            errors[db] = str(exc)
            if args.verbose:
                print(f"[{db}] 失败：{exc}", file=sys.stderr)

    if not args.no_dedupe:
        before = len(records)
        records = dedupe(records)
        if args.verbose:
            print(f"去重：{before} -> {len(records)}", file=sys.stderr)

    if args.sort == "year":
        records.sort(key=lambda r: r.get("year") or "", reverse=True)

    if args.format == "markdown":
        title = args.query or "多库检索"
        output = records_to_markdown(records, title, errors)
    else:
        output = json.dumps(
            {
                "query": query_map,
                "total": len(records),
                "errors": errors,
                "records": records,
            },
            ensure_ascii=False,
            indent=2,
        )

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(output)
        if args.verbose:
            print(f"已写入：{args.output}", file=sys.stderr)
    else:
        print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
