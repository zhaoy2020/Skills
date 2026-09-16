#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""各数据库检索后端与命中量探针。

每个后端统一签名：
    search_xxx(query, params, max_results, since, until) -> list[record]
返回记录字段：title, authors, year, venue, doi, pmid, pmcid, arxiv_id, url,
pdf_url, abstract, type, open_access, cited_by_count, keywords, extra。
"""

from __future__ import annotations

import json
import re
import urllib.parse
import xml.etree.ElementTree as ET

from _common import (
    clean_text,
    contact_email,
    get_json,
    get_text,
    ncbi_api_key,
    semanticscholar_api_key,
    split_authors,
    strip_jats,
)

NCBI_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
ARXIV_BASE = "https://export.arxiv.org/api/query"
EPMC_BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
OPENALEX_BASE = "https://api.openalex.org/works"
CROSSREF_BASE = "https://api.crossref.org/works"
S2_BASE = "https://api.semanticscholar.org/graph/v1/paper/search"
BIORXIV_BASE = "https://api.biorxiv.org/details"

ARXIV_NS = {"atom": "http://www.w3.org/2005/Atom",
            "arxiv": "http://arxiv.org/schemas/atom",
            "opensearch": "http://a9.com/-/spec/opensearch/1.1/"}


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _new_record(**kwargs) -> dict:
    record = {
        "title": "", "authors": [], "year": "", "venue": "", "doi": "",
        "pmid": "", "pmcid": "", "arxiv_id": "", "url": "", "pdf_url": "",
        "abstract": "", "type": "", "open_access": False,
        "cited_by_count": None, "keywords": [], "extra": {},
    }
    record.update(kwargs)
    return record


# ---------------------------------------------------------------------------
# PubMed
# ---------------------------------------------------------------------------

def _pubmed_date_clause(since: str, until: str) -> str:
    if not since and not until:
        return ""
    start = f"{since}/01/01" if since else "1800/01/01"
    end = f"{until}/12/31" if until else "3000/12/31"
    return f' AND ("{start}"[dp] : "{end}"[dp])'


def _parse_pubmed_article(article: ET.Element) -> dict:
    pmid = title = journal = year = doi = pmcid = ""
    authors: list[str] = []
    pub_types: list[str] = []
    keywords: list[str] = []
    abstract_parts: list[str] = []

    for node in article.iter():
        name = _local_name(node.tag)
        if name == "PMID" and not pmid:
            pmid = (node.text or "").strip()
        elif name == "ArticleTitle" and not title:
            title = clean_text("".join(node.itertext()))
        elif name in ("Title", "ISOAbbreviation") and not journal:
            journal = clean_text("".join(node.itertext()))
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
            author = f"{last} {fore}".strip() or collective
            if author:
                authors.append(author)
        elif name == "AbstractText":
            label = node.get("Label")
            text = clean_text("".join(node.itertext()))
            if text:
                abstract_parts.append(f"{label}: {text}" if label else text)
        elif name == "PublicationType":
            value = clean_text("".join(node.itertext()))
            if value:
                pub_types.append(value)
        elif name == "Keyword":
            value = clean_text("".join(node.itertext()))
            if value:
                keywords.append(value)

    # 只取本文的 DOI：优先 PubmedData 的 ArticleIdList，避免误取参考文献 DOI
    id_list = article.find(".//PubmedData/ArticleIdList")
    if id_list is not None:
        for aid in id_list.findall("ArticleId"):
            id_type = (aid.get("IdType") or "").lower()
            if id_type == "doi" and not doi:
                doi = (aid.text or "").strip()
            elif id_type == "pmc" and not pmcid:
                pmcid = (aid.text or "").strip()
    if not doi:
        for node in article.iter():
            if _local_name(node.tag) == "ELocationID" and node.get("EIdType") == "doi":
                doi = clean_text(node.text or "")
                break

    lowered = " ".join(pub_types).lower()
    record_type = "journal-article"
    for needle, value in (("meta-analysis", "meta-analysis"), ("systematic review", "systematic-review"),
                          ("review", "review"), ("clinical trial", "clinical-trial"),
                          ("retracted publication", "retracted")):
        if needle in lowered:
            record_type = value
            break

    return _new_record(
        title=title or "(无标题)",
        authors=authors,
        year=year,
        venue=journal,
        doi=doi,
        pmid=pmid,
        pmcid=pmcid,
        url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "",
        abstract="\n".join(abstract_parts),
        type=record_type,
        open_access=bool(pmcid),
        keywords=keywords,
        extra={"publication_types": pub_types},
    )


def _pubmed_params(extra: dict | None = None) -> dict:
    params: dict = {}
    key = ncbi_api_key()
    if key:
        params["api_key"] = key
    if extra:
        params.update(extra)
    return params


def search_pubmed(query: str, params: dict, max_results: int, since: str, until: str) -> list[dict]:
    term = query + _pubmed_date_clause(since, until)
    search_url = f"{NCBI_BASE}/esearch.fcgi?" + urllib.parse.urlencode(
        _pubmed_params({"db": "pubmed", "term": term, "retmax": str(max_results),
                        "retmode": "json", "sort": "relevance"}))
    data = get_json(search_url)
    try:
        id_list = data["esearchresult"]["idlist"]
    except (KeyError, TypeError):
        return []
    if not id_list:
        return []
    fetch_url = f"{NCBI_BASE}/efetch.fcgi?" + urllib.parse.urlencode(
        _pubmed_params({"db": "pubmed", "id": ",".join(id_list),
                        "retmode": "xml", "rettype": "abstract"}))
    root = ET.fromstring(get_text(fetch_url))
    return [_parse_pubmed_article(node) for node in root.iter()
            if _local_name(node.tag) == "PubmedArticle"]


def count_pubmed(query: str, params: dict, since: str, until: str) -> int | None:
    term = query + _pubmed_date_clause(since, until)
    url = f"{NCBI_BASE}/esearch.fcgi?" + urllib.parse.urlencode(
        _pubmed_params({"db": "pubmed", "term": term, "retmode": "json", "retmax": "0"}))
    data = get_json(url)
    try:
        return int(data["esearchresult"]["count"])
    except (KeyError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Europe PMC
# ---------------------------------------------------------------------------

def search_europepmc(query: str, params: dict, max_results: int, since: str,
                     until: str) -> list[dict]:
    query_params = {
        "query": query,
        "format": "json",
        "resultType": "core",
        "pageSize": str(min(max_results, 1000)),
        "sort": params.get("sort", "P_PDATE_D desc"),
    }
    if since or until:
        start = since or "1800"
        end = until or "3000"
        query_params["query"] = f"({query}) AND (FIRST_PDATE:[{start}-01-01 TO {end}-12-31])"
    email = contact_email()
    if email:
        query_params["email"] = email
    data = get_json(f"{EPMC_BASE}?" + urllib.parse.urlencode(query_params))
    results = (data.get("resultList", {}) or {}).get("result", []) or []
    records = []
    for item in results:
        pmcid = item.get("pmcid", "") or ""
        is_oa = (item.get("isOpenAccess") or "").upper() == "Y"
        pdf_url = (f"https://europepmc.org/articles/{pmcid}?pdf=render"
                   if pmcid and (is_oa or (item.get("hasPDF") or "").upper() == "Y") else "")
        source = item.get("source", "")
        eid = item.get("id", "")
        records.append(_new_record(
            title=clean_text(item.get("title", "")),
            authors=split_authors(item.get("authorString", "")),
            year=str(item.get("pubYear", "") or ""),
            venue=clean_text(item.get("journalInfo", {}).get("journal", {}).get("title", "")
                             or item.get("journalTitle", "")),
            doi=item.get("doi", "") or "",
            pmid=item.get("pmid", "") or "",
            pmcid=pmcid,
            url=f"https://europepmc.org/article/{source}/{eid}" if source and eid else "",
            pdf_url=pdf_url,
            abstract=clean_text(item.get("abstractText", "")),
            type=((item.get("pubTypeList", {}) or {}).get("pubType") or [""])[0].lower(),
            open_access=is_oa,
            cited_by_count=item.get("citedByCount"),
            keywords=item.get("keywordList", {}).get("keyword", []) or [],
            extra={"source": source, "is_preprint": source == "PPR"},
        ))
    return records


def count_europepmc(query: str, params: dict, since: str, until: str) -> int | None:
    if since or until:
        query = f"({query}) AND (FIRST_PDATE:[{since or '1800'}-01-01 TO {until or '3000'}-12-31])"
    url = f"{EPMC_BASE}?" + urllib.parse.urlencode({"query": query, "format": "json",
                                                    "pageSize": "1", "resultType": "idlist"})
    data = get_json(url)
    value = data.get("hitCount")
    return int(value) if value is not None else None


# ---------------------------------------------------------------------------
# arXiv
# ---------------------------------------------------------------------------

def _parse_arxiv_entry(entry: ET.Element) -> dict:
    title = clean_text(entry.findtext("atom:title", "", ARXIV_NS))
    summary = clean_text(entry.findtext("atom:summary", "", ARXIV_NS))
    published = entry.findtext("atom:published", "", ARXIV_NS) or ""
    arxiv_id = (entry.findtext("atom:id", "", ARXIV_NS) or "").split("/abs/")[-1]
    authors = [clean_text(node.text or "")
               for node in entry.findall("atom:author/atom:name", ARXIV_NS)]
    pdf_url = ""
    for link in entry.findall("atom:link", ARXIV_NS):
        if link.get("title") == "pdf":
            pdf_url = link.get("href") or ""
    category_node = entry.find("arxiv:primary_category", ARXIV_NS)
    category = category_node.get("term", "") if category_node is not None else ""
    doi = entry.findtext("arxiv:doi", "", ARXIV_NS) or ""
    journal_ref = entry.findtext("arxiv:journal_ref", "", ARXIV_NS) or ""
    return _new_record(
        title=title or "(无标题)",
        authors=[a for a in authors if a],
        year=published[:4],
        venue=f"arXiv:{category}" if category else "arXiv",
        doi=doi,
        arxiv_id=arxiv_id,
        url=f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else "",
        pdf_url=pdf_url or (f"https://arxiv.org/pdf/{arxiv_id}" if arxiv_id else ""),
        abstract=summary,
        type="preprint",
        open_access=True,
        extra={"primary_category": category, "journal_ref": journal_ref,
               "published": published},
    )


def _arxiv_date_clause(since: str, until: str) -> str:
    if not since and not until:
        return ""
    start = f"{since or '1800'}01010000"
    end = f"{until or '3000'}12312359"
    return f" AND submittedDate:[{start} TO {end}]"


def search_arxiv(query: str, params: dict, max_results: int, since: str, until: str) -> list[dict]:
    search_query = query + _arxiv_date_clause(since, until)
    url = f"{ARXIV_BASE}?" + urllib.parse.urlencode({
        "search_query": search_query,
        "start": "0",
        "max_results": str(min(max_results, 2000)),
        "sortBy": params.get("sortBy", "relevance"),
        "sortOrder": "descending",
    })
    root = ET.fromstring(get_text(url))
    return [_parse_arxiv_entry(entry) for entry in root.findall("atom:entry", ARXIV_NS)]


def count_arxiv(query: str, params: dict, since: str, until: str) -> int | None:
    search_query = query + _arxiv_date_clause(since, until)
    url = f"{ARXIV_BASE}?" + urllib.parse.urlencode({
        "search_query": search_query, "start": "0", "max_results": "1"})
    root = ET.fromstring(get_text(url))
    value = root.findtext("opensearch:totalResults", "", ARXIV_NS)
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# OpenAlex
# ---------------------------------------------------------------------------

def _openalex_record(item: dict) -> dict:
    doi = item.get("doi") or ""
    primary = item.get("primary_location") or {}
    source = primary.get("source") or {}
    best_oa = item.get("best_oa_location") or {}
    ids = item.get("ids") or {}
    pmid = (ids.get("pmid") or "").rsplit("/", 1)[-1]
    return _new_record(
        title=clean_text(item.get("display_name") or item.get("title") or ""),
        authors=[a.get("author", {}).get("display_name", "")
                 for a in (item.get("authorships") or [])
                 if a.get("author", {}).get("display_name")],
        year=str(item.get("publication_year") or ""),
        venue=clean_text(source.get("display_name") or ""),
        doi=doi,
        pmid=pmid if pmid.isdigit() else "",
        pmcid=(ids.get("pmcid") or "").rsplit("/", 1)[-1],
        url=item.get("id", ""),
        pdf_url=best_oa.get("pdf_url") or "",
        abstract=_openalex_abstract(item.get("abstract_inverted_index")),
        type=item.get("type", ""),
        open_access=bool((item.get("open_access") or {}).get("is_oa")),
        cited_by_count=item.get("cited_by_count"),
        keywords=[k.get("display_name", "") for k in (item.get("keywords") or [])],
        extra={"openalex_id": item.get("id", ""),
               "oa_status": (item.get("open_access") or {}).get("oa_status", "")},
    )


def _openalex_abstract(inverted: dict | None) -> str:
    if not inverted:
        return ""
    positions: dict[int, str] = {}
    for word, indexes in inverted.items():
        for pos in indexes:
            positions[pos] = word
    return " ".join(positions[i] for i in sorted(positions))


def search_openalex(query: str, params: dict, max_results: int, since: str,
                    until: str) -> list[dict]:
    records: list[dict] = []
    cursor = "*"
    base_params = {"per-page": str(min(max_results, 200)), "mailto": contact_email() or None}
    if params.get("filter"):
        base_params["filter"] = params["filter"]
    elif query:
        base_params["search"] = query
    if params.get("sort"):
        base_params["sort"] = params["sort"]
    while len(records) < max_results:
        page_params = dict(base_params)
        page_params["cursor"] = cursor
        url = f"{OPENALEX_BASE}?" + urllib.parse.urlencode(
            {k: v for k, v in page_params.items() if v})
        try:
            data = get_json(url)
        except RuntimeError:
            if base_params.get("filter") and base_params.get("search") is None and query:
                # filter 语法失败时回退自由文本检索
                base_params.pop("filter", None)
                base_params["search"] = query
                continue
            raise
        results = data.get("results", []) or []
        records.extend(_openalex_record(item) for item in results)
        cursor = (data.get("meta") or {}).get("next_cursor")
        if not results or not cursor or len(results) < int(base_params["per-page"]):
            break
    return records[:max_results]


def count_openalex(query: str, params: dict, since: str, until: str) -> int | None:
    query_params = {"per-page": "1", "mailto": contact_email() or None}
    if params.get("filter"):
        query_params["filter"] = params["filter"]
    elif query:
        query_params["search"] = query
    url = f"{OPENALEX_BASE}?" + urllib.parse.urlencode(
        {k: v for k, v in query_params.items() if v})
    data = get_json(url)
    value = (data.get("meta") or {}).get("count")
    return int(value) if value is not None else None


# ---------------------------------------------------------------------------
# Crossref
# ---------------------------------------------------------------------------

def _crossref_year(item: dict) -> str:
    for key in ("published-print", "published-online", "issued", "published"):
        parts = (item.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            return str(parts[0][0])
    return ""


def _crossref_record(item: dict) -> dict:
    authors = []
    for author in item.get("author", []) or []:
        name = " ".join(part for part in (author.get("given", ""), author.get("family", ""))
                        if part) or author.get("name", "")
        if name:
            authors.append(name)
    links = item.get("link") or []
    pdf_url = ""
    for link in links:
        if "pdf" in (link.get("content-type") or "").lower():
            pdf_url = link.get("URL", "")
            break
    return _new_record(
        title=clean_text((item.get("title") or [""])[0]),
        authors=authors,
        year=_crossref_year(item),
        venue=clean_text((item.get("container-title") or [""])[0]),
        doi=item.get("DOI", ""),
        url=item.get("URL", ""),
        pdf_url=pdf_url,
        abstract=strip_jats(item.get("abstract", "")),
        type=item.get("type", ""),
        open_access=bool(pdf_url),
        cited_by_count=item.get("is-referenced-by-count"),
        keywords=item.get("subject", []) or [],
        extra={"publisher": item.get("publisher", ""),
               "update_to": [u.get("DOI", "") for u in (item.get("update-to") or [])]},
    )


def search_crossref(query: str, params: dict, max_results: int, since: str,
                    until: str) -> list[dict]:
    query_params = {
        "query.bibliographic": query,
        "rows": str(min(max_results, 1000)),
        "sort": params.get("sort", "relevance"),
        "order": "desc",
    }
    filters = [params["filter"]] if params.get("filter") else []
    if since:
        filters.append(f"from-pub-date:{since}-01-01")
    if until:
        filters.append(f"until-pub-date:{until}-12-31")
    if filters:
        query_params["filter"] = ",".join(filters)
    email = contact_email()
    if email:
        query_params["mailto"] = email
    data = get_json(f"{CROSSREF_BASE}?" + urllib.parse.urlencode(query_params))
    items = (data.get("message", {}) or {}).get("items", []) or []
    return [_crossref_record(item) for item in items]


def count_crossref(query: str, params: dict, since: str, until: str) -> int | None:
    query_params = {"query.bibliographic": query, "rows": "0"}
    filters = [params["filter"]] if params.get("filter") else []
    if since:
        filters.append(f"from-pub-date:{since}-01-01")
    if until:
        filters.append(f"until-pub-date:{until}-12-31")
    if filters:
        query_params["filter"] = ",".join(filters)
    data = get_json(f"{CROSSREF_BASE}?" + urllib.parse.urlencode(query_params))
    value = (data.get("message", {}) or {}).get("total-results")
    return int(value) if value is not None else None


# ---------------------------------------------------------------------------
# Semantic Scholar
# ---------------------------------------------------------------------------

S2_FIELDS = ("title,abstract,year,venue,externalIds,authors,openAccessPdf,"
             "citationCount,publicationTypes,fieldsOfStudy,publicationDate")


def _s2_headers() -> dict:
    key = semanticscholar_api_key()
    return {"x-api-key": key} if key else {}


def search_semantic_scholar(query: str, params: dict, max_results: int, since: str,
                            until: str) -> list[dict]:
    query_params = {"query": query, "fields": S2_FIELDS,
                    "limit": str(min(max_results, 100))}
    year = params.get("year") or (f"{since or ''}-{until or ''}".strip("-") if (since or until) else "")
    if year:
        query_params["year"] = year
    if params.get("publicationTypes"):
        query_params["publicationTypes"] = params["publicationTypes"]
    data = get_json(f"{S2_BASE}?" + urllib.parse.urlencode(query_params),
                    headers=_s2_headers())
    records = []
    for item in data.get("data", []) or []:
        ids = item.get("externalIds") or {}
        oa = item.get("openAccessPdf") or {}
        records.append(_new_record(
            title=clean_text(item.get("title", "")),
            authors=[a.get("name", "") for a in (item.get("authors") or []) if a.get("name")],
            year=str(item.get("year") or ""),
            venue=clean_text(item.get("venue", "") or ""),
            doi=ids.get("DOI", "") or "",
            pmid=str(ids.get("PubMed", "") or ""),
            pmcid=str(ids.get("PubMedCentral", "") or ""),
            arxiv_id=str(ids.get("ArXiv", "") or ""),
            url=f"https://www.semanticscholar.org/paper/{item.get('paperId', '')}",
            pdf_url=oa.get("url", "") or "",
            abstract=clean_text(item.get("abstract", "") or ""),
            type="/".join(item.get("publicationTypes") or []),
            open_access=bool(oa.get("url")),
            cited_by_count=item.get("citationCount"),
            keywords=item.get("fieldsOfStudy") or [],
            extra={"paper_id": item.get("paperId", "")},
        ))
    return records


def count_semantic_scholar(query: str, params: dict, since: str, until: str) -> int | None:
    query_params = {"query": query, "fields": "title", "limit": "1"}
    year = params.get("year") or (f"{since or ''}-{until or ''}".strip("-") if (since or until) else "")
    if year:
        query_params["year"] = year
    data = get_json(f"{S2_BASE}?" + urllib.parse.urlencode(query_params),
                    headers=_s2_headers())
    value = data.get("total")
    return int(value) if value is not None else None


# ---------------------------------------------------------------------------
# bioRxiv / medRxiv（按日期窗口抓取 + 本地关键词过滤）
# ---------------------------------------------------------------------------

def _biorxiv_pages(server: str, since: str, until: str, max_pages: int):
    cursor = 0
    for _ in range(max_pages):
        url = f"{BIORXIV_BASE}/{server}/{since}/{until}/{cursor}"
        data = get_json(url)
        collection = data.get("collection") or []
        if not collection:
            return
        yield collection
        if len(collection) < 100:
            return
        cursor += 100


def matches_concepts(text: str, concept_terms: list[list[str]]) -> bool:
    """概念块之间 AND，块内 OR；空块忽略。"""
    haystack = (text or "").lower()
    for group in concept_terms or []:
        terms = [t.strip().lower() for t in group if t and t.strip()]
        if terms and not any(term in haystack for term in terms):
            return False
    return True


def search_biorxiv(query: str, params: dict, max_results: int, since: str,
                   until: str) -> list[dict]:
    server = params.get("server", "biorxiv")
    start = since or "2020"
    end = until or "2100"
    window_start = start if "-" in start else f"{start}-01-01"
    window_end = end if "-" in end else f"{end}-12-31"
    concept_terms = params.get("concept_terms") or []
    max_pages = int(params.get("max_pages", 10))
    latest: dict[str, dict] = {}
    scanned = 0
    for page in _biorxiv_pages(server, window_start, window_end, max_pages):
        for item in page:
            scanned += 1
            doi = item.get("doi", "")
            try:
                version = int(item.get("version") or 0)
            except (TypeError, ValueError):
                version = 0
            current = latest.get(doi)
            if current is None or version > current["_version"]:
                latest[doi] = {**item, "_version": version}
    records = []
    for item in sorted(latest.values(), key=lambda x: x.get("date", ""), reverse=True):
        if not matches_concepts(f"{item.get('title', '')} {item.get('abstract', '')}", concept_terms):
            continue
        published = (item.get("published") or "").strip()
        doi = item.get("doi", "")
        version = item.get("_version", 1)
        records.append(_new_record(
            title=clean_text(item.get("title", "")),
            authors=split_authors(item.get("authors", "")),
            year=(item.get("date", "") or "")[:4],
            venue=f"{server} (preprint)",
            doi=doi,
            url=f"https://www.{server}.org/content/{doi}v{version}",
            pdf_url=f"https://www.{server}.org/content/{doi}v{version}.full.pdf",
            abstract=clean_text(item.get("abstract", "")),
            type="preprint",
            open_access=True,
            keywords=[item.get("category", "")] if item.get("category") else [],
            extra={"server": server, "version": version, "scanned": scanned,
                   "published_ref": "" if published in ("", "NA") else published},
        ))
        if len(records) >= max_results:
            break
    return records


def count_biorxiv(query: str, params: dict, since: str, until: str) -> int | None:
    return None


# ---------------------------------------------------------------------------
# Google Scholar（可选依赖 scholarly）
# ---------------------------------------------------------------------------

def search_google_scholar(query: str, params: dict, max_results: int, since: str,
                          until: str) -> list[dict]:
    try:
        from scholarly import scholarly
    except ImportError as exc:  # pragma: no cover - 取决于环境
        raise RuntimeError(
            "未安装可选依赖 scholarly，无法检索 Google Scholar："
            "pip install -r scripts/requirements.txt"
        ) from exc
    kwargs = {}
    if since:
        kwargs["year_low"] = int(since)
    if until:
        kwargs["year_high"] = int(until)
    records = []
    for pub in scholarly.search_pubs(query, **kwargs):
        if len(records) >= max_results:
            break
        bib = pub.get("bib", {}) or {}
        year = str(bib.get("pub_year") or "")
        authors = bib.get("author", [])
        records.append(_new_record(
            title=clean_text(bib.get("title", "")),
            authors=authors if isinstance(authors, list) else split_authors(authors),
            year=year,
            venue=clean_text(bib.get("venue", "")),
            doi="",
            url=pub.get("pub_url", ""),
            abstract=clean_text(bib.get("abstract", "")),
            type="",
            cited_by_count=bib.get("cites"),
            extra={"gs_id": pub.get("gs_id"), "eprint_url": pub.get("eprint_url", "")},
        ))
    return records


def count_google_scholar(query: str, params: dict, since: str, until: str) -> int | None:
    return None


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------

BACKENDS: dict[str, dict] = {
    "pubmed": {"label": "PubMed", "search": search_pubmed, "count": count_pubmed},
    "europepmc": {"label": "Europe PMC", "search": search_europepmc, "count": count_europepmc},
    "arxiv": {"label": "arXiv", "search": search_arxiv, "count": count_arxiv},
    "openalex": {"label": "OpenAlex", "search": search_openalex, "count": count_openalex},
    "crossref": {"label": "Crossref", "search": search_crossref, "count": count_crossref},
    "semantic_scholar": {"label": "Semantic Scholar", "search": search_semantic_scholar,
                         "count": count_semantic_scholar},
    "biorxiv": {"label": "bioRxiv/medRxiv", "search": search_biorxiv, "count": count_biorxiv},
    "google_scholar": {"label": "Google Scholar", "search": search_google_scholar,
                       "count": count_google_scholar},
}


def run_search(database: str, spec: dict, max_results: int, since: str = "",
               until: str = "") -> list[dict]:
    backend = BACKENDS.get(database)
    if backend is None:
        raise ValueError(f"未知数据库：{database}（可用：{', '.join(BACKENDS)}）")
    if isinstance(spec, str):  # 配置值可直接写成检索式字符串
        spec = {"query": spec, "params": {}}
    query = spec.get("query", "")
    params = spec.get("params", {}) or {}
    if database == "biorxiv" and not params.get("concept_terms"):
        # 未提供概念块时退化为整串关键词 OR 匹配
        params = {**params, "concept_terms": [[query]] if query else []}
    return backend["search"](query, params, max_results, since, until)


def run_count(database: str, spec: dict, since: str = "", until: str = "") -> int | None:
    backend = BACKENDS.get(database)
    if backend is None:
        raise ValueError(f"未知数据库：{database}")
    if isinstance(spec, str):
        spec = {"query": spec, "params": {}}
    return backend["count"](spec.get("query", ""), spec.get("params", {}) or {}, since, until)


if __name__ == "__main__":  # 手动冒烟：python _sources.py
    print(json.dumps({k: v["label"] for k, v in BACKENDS.items()}, ensure_ascii=False, indent=2))
