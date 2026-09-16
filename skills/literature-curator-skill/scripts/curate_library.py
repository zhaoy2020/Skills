#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把检索结果整理成可复用文献库：跨库合并去重、DOI 核验、元数据补全、全文线索。

用法：
    python curate_library.py --indir runs/<slug>
    python curate_library.py --input runs/<slug>/all_records.json --outdir runs/<slug>
    python curate_library.py --indir runs/<slug> --no-network          # 离线整理
    python curate_library.py --indir runs/<slug> --merge-existing runs/old/library.json

产物：merged.json / library.json / library.md / library.bib / curation_report.md
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import (clean_text, contact_email, extract_surname, first_title_word, get_json,
                     get_text, init_console, log, norm_title, normalize_doi, now_iso,
                     read_json, title_similarity, unpaywall_email, write_json, write_text)

CROSSREF_WORKS = "https://api.crossref.org/works"
OPENALEX_WORKS = "https://api.openalex.org/works"
UNPAYWALL = "https://api.unpaywall.org/v2"
PMC_OA = "https://www.ncbi.nlm.nih.gov/pmc/utils/oa/oa.fcgi"
EPMC_FULLTEXT = "https://www.ebi.ac.uk/europepmc/webservices/rest"

VERIFIED = 0.85
MISMATCH = 0.40
TITLE_MATCH_MIN = 0.90
SUSPICIOUS = 0.60


# ---------------------------------------------------------------------------
# 记录结构
# ---------------------------------------------------------------------------

def blank_record() -> dict:
    return {
        "id": "", "title": "", "authors": [], "year": "", "venue": "", "type": "",
        "doi": "", "pmid": "", "pmcid": "", "arxiv_id": "", "url": "", "pdf_url": "",
        "abstract": "", "keywords": [], "open_access": False, "cited_by_count": None,
        "sources": [],
        "verification": {"doi_status": "absent", "checked_at": "", "crossref_title": "",
                         "doi_source": "", "flags": [], "sources_used": [], "notes": ""},
        "fulltext": {"status": "", "path": "", "source": "", "url": "", "kind": ""},
        "related": {"preprint": "", "published": "", "duplicates": []},
        "tags": [], "notes": "", "user_status": "unread",
    }


def normalize_record(raw: dict) -> dict:
    record = blank_record()
    for key in record:
        if key in raw and raw[key] is not None:
            record[key] = raw[key]
    if not record["verification"].get("doi_status"):
        record["verification"]["doi_status"] = "absent"
    record["title"] = clean_text(record.get("title", ""))
    if record["title"] in ("(无标题)", "(Untitled)"):
        record["title"] = ""
    record["authors"] = [a for a in (record.get("authors") or []) if a]
    record["keywords"] = [k for k in (record.get("keywords") or []) if k]
    record["doi"] = normalize_doi(record.get("doi", ""))
    record["pmid"] = str(record.get("pmid") or "").strip()
    record["pmcid"] = str(record.get("pmcid") or "").strip()
    record["arxiv_id"] = str(record.get("arxiv_id") or "").strip()
    record["year"] = str(record.get("year") or "")[:4]
    record["type"] = record.get("type") or ""
    # 保留上游带过来的额外信息（不做丢弃）
    for key, value in raw.items():
        if key not in record:
            record[key] = value
    if not record["doi"] and record["verification"]["doi_status"] not in ("absent",):
        record["verification"]["doi_status"] = "absent"
    elif record["doi"] and record["verification"]["doi_status"] == "absent":
        record["verification"]["doi_status"] = "not_checked"
    return record


def is_preprint(record: dict) -> bool:
    if record.get("type") == "preprint":
        return True
    marker = f"{record.get('venue', '')} {record.get('url', '')} " \
             f"{(record.get('extra') or {}).get('server', '')}".lower()
    return any(word in marker for word in ("arxiv", "biorxiv", "medrxiv", "preprint", "ssrn"))


def identifier_keys(record: dict) -> list[str]:
    keys = []
    if record.get("doi"):
        keys.append("doi:" + normalize_doi(record["doi"]))
    if record.get("pmid"):
        keys.append("pmid:" + record["pmid"])
    if record.get("pmcid"):
        keys.append("pmcid:" + record["pmcid"].upper())
    if record.get("arxiv_id"):
        keys.append("arxiv:" + record["arxiv_id"].lower())
    if record.get("title"):
        keys.append("title:" + norm_title(record["title"]) + "|" + record.get("year", ""))
    return keys


def bucket_key(record: dict) -> str:
    tokens = norm_title(record.get("title", "")).split()
    return tokens[0][:6] if tokens else "__empty__"


def merge_into(target: dict, source: dict) -> None:
    """把 source 合并进 target，遵守 references/curation-pipeline.md 的取值规则。"""
    # 正式发表版优先作为主记录的题录来源
    target_is_preprint = is_preprint(target)
    source_is_preprint = is_preprint(source)
    if target_is_preprint and not source_is_preprint:
        for key in ("venue", "type"):
            if source.get(key):
                target[key] = source[key]
        if source.get("year"):
            target["year"] = source["year"]
        if source.get("url"):
            target["url"] = source["url"]
        target["related"]["preprint"] = target["related"].get("preprint") or target.get("url", "")

    if len(source.get("title") or "") > len(target.get("title") or ""):
        target["title"] = source["title"]
    if len(source.get("abstract") or "") > len(target.get("abstract") or ""):
        target["abstract"] = source["abstract"]
    if len(source.get("authors") or []) > len(target.get("authors") or []):
        target["authors"] = source["authors"]
    if len(source.get("keywords") or []) > len(target.get("keywords") or []):
        target["keywords"] = source["keywords"]

    source_doi = normalize_doi(source.get("doi", ""))
    if source_doi and not target.get("doi"):
        target["doi"] = source_doi
    elif source_doi and target.get("doi") and source_doi != target["doi"]:
        flags = target["verification"]["flags"]
        note = f"doi_conflict:{source_doi}"
        if note not in flags:
            flags.append(note)

    for key in ("pmid", "pmcid", "arxiv_id", "pdf_url", "url"):
        if not target.get(key) and source.get(key):
            target[key] = source[key]
    if not target.get("year") and source.get("year"):
        target["year"] = source["year"]
    elif source.get("year") and target.get("year") and source["year"] != target["year"]:
        note = f"year_differs:{source['year']}"
        notes = target["verification"].get("notes", "")
        if note not in notes:
            target["verification"]["notes"] = (notes + ";" + note).strip(";")
    if not target.get("venue") and source.get("venue"):
        target["venue"] = source["venue"]
    if source.get("type") and (not target.get("type") or target["type"] == "preprint"):
        target["type"] = source["type"]
    target["open_access"] = bool(target.get("open_access") or source.get("open_access"))
    if source.get("cited_by_count") is not None:
        current = target.get("cited_by_count")
        target["cited_by_count"] = max(current or 0, source["cited_by_count"])

    if source_is_preprint and not target["related"].get("preprint"):
        target["related"]["preprint"] = source.get("url", "")
    elif not source_is_preprint and not target["related"].get("published"):
        target["related"]["published"] = source.get("url", "")

    existing = {json.dumps(s, ensure_ascii=False, sort_keys=True) for s in target.get("sources", [])}
    for item in source.get("sources", []):
        token = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if token not in existing:
            target.setdefault("sources", []).append(item)
            existing.add(token)
    for key, value in (source.get("extra") or {}).items():
        target.setdefault("extra", {}).setdefault(key, value)


def merge_records(records: list[dict], threshold: float = VERIFIED) -> tuple[list[dict], dict]:
    merged: list[dict] = []
    keys: dict[str, int] = {}
    buckets: dict[str, list[int]] = {}
    suspicious: list[dict] = []
    duplicates_removed = 0

    # 稳定排序：正式发表版先入表，保证主记录来自出版社而非预印本
    ordered = sorted((normalize_record(r) for r in records), key=lambda r: is_preprint(r))

    for record in ordered:
        if not record["title"] and not record["doi"]:
            continue
        index = None
        for key in identifier_keys(record):
            if key in keys:
                index = keys[key]
                break
        if index is None:
            bkey = bucket_key(record)
            for candidate in buckets.get(bkey, []):
                similarity = title_similarity(record["title"], merged[candidate]["title"])
                if similarity >= threshold:
                    index = candidate
                    break
                if similarity >= SUSPICIOUS:
                    suspicious.append({"a": merged[candidate]["title"],
                                       "b": record["title"],
                                       "similarity": round(similarity, 2)})
        if index is None:
            merged.append(record)
            index = len(merged) - 1
            buckets.setdefault(bucket_key(record), []).append(index)
        else:
            merge_into(merged[index], record)
            duplicates_removed += 1
        for key in identifier_keys(merged[index]):
            keys[key] = index

    stats = {"duplicates_removed": duplicates_removed, "suspicious_pairs": suspicious}
    return merged, stats


# ---------------------------------------------------------------------------
# DOI 核验与元数据补全
# ---------------------------------------------------------------------------

def crossref_doi(doi: str) -> dict | None:
    url = f"{CROSSREF_WORKS}/{urllib.parse.quote(doi, safe='')}"
    email = contact_email()
    if email:
        url += "?" + urllib.parse.urlencode({"mailto": email})
    try:
        data = get_json(url)
    except Exception:
        return None
    return (data or {}).get("message") or None


def crossref_meta(message: dict) -> dict:
    authors = []
    for author in message.get("author", []) or []:
        name = " ".join(part for part in (author.get("given", ""), author.get("family", ""))
                        if part) or author.get("name", "")
        if name:
            authors.append(name)
    year = ""
    for key in ("published-print", "published-online", "issued", "published"):
        parts = (message.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            year = str(parts[0][0])
            break
    return {
        "title": clean_text((message.get("title") or [""])[0]),
        "venue": clean_text((message.get("container-title") or [""])[0]),
        "year": year,
        "authors": authors,
        "type": message.get("type", ""),
        "cited_by_count": message.get("is-referenced-by-count"),
        "updates": [u.get("type", "") for u in (message.get("update-to") or [])],
    }


def verify_record(record: dict, lookup_title: bool, notes: list[str]) -> None:
    verification = record["verification"]
    verification["checked_at"] = now_iso()
    doi = record.get("doi", "")
    if not doi:
        verification["doi_status"] = "absent"
        if lookup_title:
            found = find_doi_by_title(record, notes)
            if found:
                record["doi"] = found
                verification["doi_source"] = "title_match"
                verification["doi_status"] = "verified"
        return

    message = crossref_doi(doi)
    if message is None:
        verification["doi_status"] = "unresolved"
        if lookup_title:
            found = find_doi_by_title(record, notes)
            if found and found != doi:
                verification["notes"] = (verification["notes"] + f";title_match_suggests:{found}").strip(";")
        return

    meta = crossref_meta(message)
    similarity = title_similarity(record.get("title", ""), meta["title"])
    verification["crossref_title"] = meta["title"]
    if similarity >= VERIFIED:
        verification["doi_status"] = "verified"
    elif similarity >= MISMATCH:
        verification["doi_status"] = "mismatch"
        verification["flags"].append("title_mismatch")
    else:
        verification["doi_status"] = "unresolved"
        verification["flags"].append("title_mismatch")

    if "crossref" not in verification["sources_used"]:
        verification["sources_used"].append("crossref")
    for kind in meta["updates"]:
        if kind in ("retraction", "erratum", "correction"):
            verification["flags"].append(f"crossref_update:{kind}")
    if not record.get("venue") and meta["venue"]:
        record["venue"] = meta["venue"]
    if not record.get("year") and meta["year"]:
        record["year"] = meta["year"]
    if not record.get("authors") and meta["authors"]:
        record["authors"] = meta["authors"]
    if not record.get("type") and meta["type"]:
        record["type"] = meta["type"]


def find_doi_by_title(record: dict, notes: list[str]) -> str:
    title = record.get("title", "")
    if not title:
        return ""
    query: dict = {"query.bibliographic": title, "rows": "5"}
    if record.get("authors"):
        query["query.author"] = record["authors"][0].split()[-1]
    email = contact_email()
    if email:
        query["mailto"] = email
    try:
        data = get_json(f"{CROSSREF_WORKS}?" + urllib.parse.urlencode(query))
    except Exception as exc:
        notes.append(f"标题反查失败：{title[:40]} -> {exc}")
        return ""
    for item in ((data or {}).get("message", {}) or {}).get("items", []) or []:
        candidate = clean_text((item.get("title") or [""])[0])
        similarity = title_similarity(title, candidate)
        if similarity < TITLE_MATCH_MIN:
            continue
        meta_year = crossref_meta(item)["year"]
        record_year = record.get("year", "")
        if record_year and meta_year and abs(int(record_year) - int(meta_year)) > 1:
            continue
        return normalize_doi(item.get("DOI", ""))
    return ""


def enrich_openalex(record: dict) -> None:
    doi = record.get("doi")
    if not doi:
        return
    url = f"{OPENALEX_WORKS}/doi:{urllib.parse.quote(doi, safe='')}"
    email = contact_email()
    if email:
        url += "?" + urllib.parse.urlencode({"mailto": email})
    try:
        item = get_json(url)
    except Exception:
        return
    if not isinstance(item, dict):
        return
    if record.get("cited_by_count") is None and item.get("cited_by_count") is not None:
        record["cited_by_count"] = item["cited_by_count"]
    record["open_access"] = bool(record.get("open_access")
                                 or (item.get("open_access") or {}).get("is_oa"))
    best = item.get("best_oa_location") or {}
    if best.get("pdf_url") and not record.get("pdf_url"):
        record["pdf_url"] = best["pdf_url"]
        record.setdefault("extra", {})["oa_source"] = "openalex"
    ids = item.get("ids") or {}
    if not record.get("pmid") and ids.get("pmid"):
        record["pmid"] = str(ids["pmid"]).rsplit("/", 1)[-1]
    if not record.get("pmcid") and ids.get("pmcid"):
        record["pmcid"] = str(ids["pmcid"]).rsplit("/", 1)[-1]
    if "openalex" not in record["verification"]["sources_used"]:
        record["verification"]["sources_used"].append("openalex")


def unpaywall_pdf(doi: str) -> str:
    email = unpaywall_email()
    if not doi or not email:
        return ""
    url = f"{UNPAYWALL}/{urllib.parse.quote(doi, safe='')}?" + urllib.parse.urlencode({"email": email})
    try:
        data = get_json(url)
    except Exception:
        return ""
    best = (data or {}).get("best_oa_location") or {}
    return best.get("url_for_pdf") or ""


def pmc_fulltext_urls(pmcid: str) -> list[tuple[str, str]]:
    """PMC 全文候选：优先 OA 服务给出的 PDF，否则退回 Europe PMC 全文 XML。"""
    candidates: list[tuple[str, str]] = []
    if not pmcid:
        return candidates
    try:
        text = get_text(f"{PMC_OA}?" + urllib.parse.urlencode({"id": pmcid}))
        for link in re.findall(r'href="([^"]+)"', text):
            if link.lower().endswith(".pdf"):
                candidates.append((link.replace("ftp://", "https://"), "pdf"))
    except Exception:
        pass
    candidates.append((f"{EPMC_FULLTEXT}/{pmcid}/fullTextXML", "xml"))
    return candidates


def resolve_fulltext(record: dict, use_network: bool) -> dict:
    """按全文获取阶梯给出线索；不下载、不绕过付费墙。

    返回 dict 含 status / url / source / kind（pdf 或 xml）。
    """
    pmcid = record.get("pmcid", "")
    if pmcid:
        if use_network:
            for url, kind in pmc_fulltext_urls(pmcid):
                return {"status": "available", "url": url,
                        "source": "pmc-oa" if kind == "pdf" else "europepmc-fulltext",
                        "kind": kind, "path": ""}
        return {"status": "available", "url": f"{EPMC_FULLTEXT}/{pmcid}/fullTextXML",
                "source": "europepmc-fulltext", "kind": "xml", "path": ""}
    if record.get("arxiv_id"):
        return {"status": "available",
                "url": f"https://arxiv.org/pdf/{record['arxiv_id']}",
                "source": "arxiv", "kind": "pdf", "path": ""}
    if record.get("pdf_url"):
        return {"status": "available", "url": record["pdf_url"],
                "source": (record.get("extra") or {}).get("oa_source", "metadata"),
                "kind": "pdf", "path": ""}
    if use_network and record.get("doi"):
        pdf = unpaywall_pdf(record["doi"])
        if pdf:
            return {"status": "available", "url": pdf, "source": "unpaywall",
                    "kind": "pdf", "path": ""}
    landing = f"https://doi.org/{record['doi']}" if record.get("doi") else record.get("url") or ""
    if record.get("abstract"):
        return {"status": "abstract_only", "url": landing, "source": "publisher",
                "kind": "", "path": ""}
    return {"status": "unavailable", "url": landing, "source": "", "kind": "", "path": ""}


# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------

def assign_ids(records: list[dict], existing_ids: set[str]) -> None:
    numbers = [int(m.group(1)) for r in records
               for m in [re.match(r"rec-(\d+)$", r.get("id", "") or "")] if m]
    next_number = max([int(x[4:]) for x in existing_ids if x.startswith("rec-")] + numbers + [0]) + 1
    for record in records:
        if not record.get("id"):
            record["id"] = f"rec-{next_number:04d}"
            next_number += 1


def sort_records(records: list[dict]) -> list[dict]:
    return sorted(records, key=lambda r: (r.get("year") or "", r.get("title") or ""), reverse=True)


def bibtex_key(record: dict) -> str:
    surname = "anon"
    if record.get("authors"):
        surname = extract_surname(record["authors"][0])
    word = first_title_word(record.get("title", ""))
    return f"{surname.lower()}{record.get('year', '')}{word.lower()}"


def bibtex_entries(records: list[dict]) -> str:
    lines = []
    for record in records:
        kind = "article" if record.get("type") not in ("preprint", "proceedings-article") else (
            "misc" if record.get("type") == "preprint" else "inproceedings")
        fields = [
            ("title", record.get("title", "")),
            ("author", " and ".join(record.get("authors", [])[:30])),
            ("journal", record.get("venue", "")),
            ("year", record.get("year", "")),
            ("doi", record.get("doi", "")),
            ("url", record.get("url", "")),
            ("keywords", ", ".join(record.get("keywords", [])[:10])),
        ]
        if record.get("cited_by_count") is not None:
            fields.append(("note", f"cited_by_count: {record['cited_by_count']}"))
        body = ",\n".join(f"  {name} = {{{value}}}" for name, value in fields if value)
        lines.append(f"@{kind}{{{bibtex_key(record)},\n{body}\n}}")
    return "\n\n".join(lines) + "\n"


def library_markdown(topic: str, records: list[dict]) -> str:
    lines = [f"# 文献库：{topic}", "",
             f"共 {len(records)} 条；生成时间 {now_iso()}。", ""]
    current_year = None
    for index, record in enumerate(records, start=1):
        year = record.get("year") or "年份未知"
        if year != current_year:
            current_year = year
            lines += ["", f"## {year}", ""]
        doi = record.get("doi", "")
        title = record.get("title") or "(无标题)"
        lines.append(f"{index}. **{title}**")
        meta_bits = []
        if record.get("authors"):
            authors = record["authors"]
            meta_bits.append(", ".join(authors[:6]) + (" 等" if len(authors) > 6 else ""))
        if record.get("venue"):
            meta_bits.append(record["venue"])
        if doi:
            meta_bits.append(f"[{doi}](https://doi.org/{doi})")
        lines.append("   - " + " | ".join(meta_bits) if meta_bits else "   - （缺题录信息）")
        sources = "、".join(sorted({s.get("database", "") for s in record.get("sources", []) if s}))
        status_bits = [f"来源库：{sources or '未知'}",
                       f"DOI：{record['verification'].get('doi_status', '')}",
                       f"全文：{record.get('fulltext', {}).get('status', '')}"]
        if record.get("cited_by_count") is not None:
            status_bits.append(f"被引：{record['cited_by_count']}")
        lines.append("   - " + " | ".join(status_bits))
        flags = [f for f in record["verification"].get("flags", []) if f]
        if flags:
            lines.append(f"   - ⚠ 标记：{'、'.join(flags)}")
    return "\n".join(lines) + "\n"


def curation_report(topic: str, records: list[dict], stats: dict, notes: list[str],
                    source_counts: dict, input_total: int, merge_stats: dict | None) -> str:
    status_counts: dict[str, int] = {}
    fulltext_counts: dict[str, int] = {}
    source_usages: dict[str, int] = {}
    flags: dict[str, int] = {}
    for record in records:
        status = record["verification"].get("doi_status", "")
        status_counts[status] = status_counts.get(status, 0) + 1
        state = record.get("fulltext", {}).get("status", "")
        fulltext_counts[state] = fulltext_counts.get(state, 0) + 1
        src = record.get("fulltext", {}).get("source", "")
        if src:
            source_usages[src] = source_usages.get(src, 0) + 1
        for flag in record["verification"].get("flags", []):
            flags[flag] = flags.get(flag, 0) + 1

    counts = ["| 阶段 | 数量 |", "| --- | --- |",
              f"| 各库命中合计（含重复） | {input_total} |",
              f"| 去重后 | {len(records)} |",
              f"| 去重淘汰 | {stats.get('duplicates_removed', 0)} |"]
    for name, label in (("verified", "DOI 核验通过"), ("mismatch", "DOI 存疑"),
                        ("unresolved", "DOI 未解析"), ("not_checked", "DOI 未核验"),
                        ("absent", "无 DOI")):
        counts.append(f"| {label} | {status_counts.get(name, 0)} |")
    for name, label in (("available", "有全文链接"), ("downloaded", "全文已下载"),
                        ("abstract_only", "仅摘要"), ("unavailable", "仅题录")):
        counts.append(f"| {label} | {fulltext_counts.get(name, 0)} |")

    contributions = ["| 数据库 | 命中 |", "| --- | --- |"]
    for database, count in sorted(source_counts.items(), key=lambda x: -x[1]):
        contributions.append(f"| {database} | {count} |")

    channels = ["| 来源 | 条数 |", "| --- | --- |"]
    if source_usages:
        for source, count in sorted(source_usages.items(), key=lambda x: -x[1]):
            channels.append(f"| {source} | {count} |")
    else:
        channels.append("| （无） | 0 |")

    quality = ["| 标记 | 条数 |", "| --- | --- |"]
    if flags:
        for flag, count in sorted(flags.items(), key=lambda x: -x[1]):
            quality.append(f"| {flag} | {count} |")
    else:
        quality.append("| （无） | 0 |")

    suspicious = stats.get("suspicious_pairs") or []
    pending = []
    if suspicious:
        pending = ["| 相似度 | 题名 A | 题名 B |", "| --- | --- | --- |"]
        for pair in suspicious[:40]:
            pending.append(f"| {pair['similarity']} | {pair['a'][:70]} | {pair['b'][:70]} |")
    else:
        pending = ["无。"]

    artifacts = ["| 文件 | 说明 |", "| --- | --- |",
                 "| library.json | 权威文献库，供后续阅读/总结/写作读取 |",
                 "| library.md | 人工浏览清单 |",
                 "| library.bib | 导入 EndNote / Zotero |",
                 "| fulltext/ | 已下载 PDF（如执行了下载） |"]

    sections: list[tuple[str, list[str]]] = [
        ("数量统计", counts),
        ("各库贡献", contributions),
        ("全文来源分布", channels),
        ("质量标记", quality),
        ("疑似重复（未合并，待人工确认）", pending),
    ]
    if merge_stats:
        sections.append(("与既有文献库的合并", [
            f"- 新增 {merge_stats.get('new', 0)} 条，更新 {merge_stats.get('updated', 0)} 条。"]))
    if notes:
        sections.append(("失败与限制", [f"- {note}" for note in notes[:40]]))
    sections.append(("产物", artifacts))

    lines = [f"# 文献整理报告：{topic}", "", f"生成时间：{now_iso()}", ""]
    for index, (title, body) in enumerate(sections, start=1):
        lines += [f"## {index}. {title}", ""] + body + [""]
    return "\n".join(lines)


def load_input(indir: str, input_path: str) -> tuple[list[dict], dict, list[str]]:
    notes: list[str] = []
    records: list[dict] = []
    source_counts: dict[str, int] = {}
    if input_path:
        data = read_json(input_path)
        items = data.get("records", []) if isinstance(data, dict) else data
        records = list(items or [])
        for record in records:
            for source in record.get("sources", []) or []:
                database = source.get("database", "unknown")
                source_counts[database] = source_counts.get(database, 0) + 1
        return records, source_counts, notes
    if not indir:
        raise ValueError("必须提供 --indir 或 --input")
    for path in sorted(glob.glob(os.path.join(indir, "raw", "*.json"))):
        payload = read_json(path)
        database = payload.get("database") or os.path.splitext(os.path.basename(path))[0]
        count = len(payload.get("records", []) or [])
        source_counts[database] = source_counts.get(database, 0) + count
        if payload.get("error"):
            notes.append(f"{database} 检索失败：{payload['error']}")
        retrieved_at = payload.get("retrieved_at", now_iso())
        query = payload.get("query") or json.dumps(payload.get("params", {}), ensure_ascii=False)
        for record in payload.get("records", []) or []:
            item = dict(record)
            item["sources"] = [{"database": database, "query": query,
                                "retrieved_at": retrieved_at, "url": record.get("url", "")}]
            records.append(item)
    if not records:
        notes.append(f"未在 {os.path.join(indir, 'raw')} 找到任何检索结果。")
    return records, source_counts, notes


def load_existing(path: str) -> tuple[list[dict], dict]:
    """读取既有文献库，返回（记录列表, 原始 library 元信息）。"""
    if not path or not os.path.exists(path):
        return [], {}
    data = read_json(path)
    items = data.get("records", []) if isinstance(data, dict) else data
    meta = data if isinstance(data, dict) else {}
    return [normalize_record(item) for item in (items or [])], meta


def apply_existing(records: list[dict], existing: list[dict]) -> tuple[list[dict], dict]:
    """把既有文献库并入当前结果，保留 id/tags/notes/fulltext。"""
    if not existing:
        return records, {"new": len(records), "updated": 0, "kept": 0}
    index: dict[str, int] = {}
    for position, record in enumerate(records):
        for key in identifier_keys(record):
            index.setdefault(key, position)
    result: list[dict] = []
    new = updated = 0
    for record in existing:
        target = None
        for key in identifier_keys(record):
            if key in index:
                target = records[index[key]]
                break
        if target is None:
            result.append(record)
            continue
        updated += 1
        tags = target.get("tags") or []
        notes_text = target.get("notes") or ""
        status = target.get("user_status") or "unread"
        merge_into(record, target)
        record["tags"] = list(dict.fromkeys(list(record.get("tags") or []) + list(tags)))
        record["notes"] = record.get("notes") or notes_text
        record["user_status"] = status
        if target["fulltext"].get("status") == "downloaded":
            record["fulltext"] = target["fulltext"]
        result.append(record)
    seen = {record["id"] or json.dumps(identifier_keys(record), ensure_ascii=False) for record in result}
    for record in records:
        token = record["id"] or json.dumps(identifier_keys(record), ensure_ascii=False)
        if token not in seen:
            result.append(record)
            new += 1
            seen.add(token)
    return result, {"new": new, "updated": updated, "kept": 0}


def main(argv: list[str] | None = None) -> int:
    init_console()
    parser = argparse.ArgumentParser(description="整理检索结果为文献库")
    parser.add_argument("--indir", "-i", default="", help="检索产物目录（含 raw/）")
    parser.add_argument("--input", default="", help="直接指定 all_records.json")
    parser.add_argument("--outdir", "-o", default="", help="输出目录；默认与 --indir 相同")
    parser.add_argument("--topic", default="", help="主题名（写入报告与 library.json）")
    parser.add_argument("--merge-existing", default="", help="并入既有 library.json")
    parser.add_argument("--no-network", action="store_true", help="跳过 DOI 核验与元数据补全")
    parser.add_argument("--skip-enrich", action="store_true", help="跳过 OpenAlex 补全与全文线索")
    parser.add_argument("--no-title-lookup", action="store_true", help="不做标题反查 DOI")
    parser.add_argument("--max-verify", type=int, default=300, help="最多核验多少条 DOI")
    parser.add_argument("--parallel", type=int, default=4, help="并发核验数")
    parser.add_argument("--download", action="store_true", help="尝试下载可获取的全文 PDF")
    parser.add_argument("--fulltext-dir", default="", help="PDF 保存目录；默认 <outdir>/fulltext")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)

    records, source_counts, notes = load_input(args.indir, args.input)
    if not records:
        print("错误：没有可整理的记录，请先运行 search_literature.py。", file=sys.stderr)
        return 2
    input_total = len(records)
    outdir = args.outdir or args.indir or os.path.dirname(os.path.abspath(args.input))
    topic = args.topic or os.path.basename(os.path.abspath(outdir))

    merged, stats = merge_records(records)
    log(f"合并去重：{input_total} -> {len(merged)}（淘汰 {stats['duplicates_removed']} 条重复）")
    write_json(os.path.join(outdir, "merged.json"),
               {"generated_at": now_iso(), "topic": topic, "from_existing": bool(args.merge_existing),
                "counts": {"input_total": input_total, "merged": len(merged)},
                "duplicates_removed": stats["duplicates_removed"],
                "suspicious_pairs": stats["suspicious_pairs"], "records": merged})

    if args.no_network:
        notes.append("已跳过 DOI 核验、OpenAlex 补全与全文线索解析（--no-network），"
                     "相关记录的 doi_status 保持 not_checked。")
    else:
        targets = merged[: max(0, args.max_verify)]
        if len(merged) > len(targets):
            notes.append(f"仅核验前 {len(targets)} 条 DOI，其余未核验（--max-verify）。")
        with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
            list(pool.map(lambda r: verify_record(r, not args.no_title_lookup, notes), targets))
        counts: dict[str, int] = {}
        for record in targets:
            status = record["verification"]["doi_status"]
            counts[status] = counts.get(status, 0) + 1
        log("DOI 核验：" + "，".join(f"{k} {v}" for k, v in sorted(counts.items())))

    if not args.skip_enrich and not args.no_network:
        with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
            list(pool.map(enrich_openalex, merged))

    for record in merged:
        record["fulltext"] = {**blank_record()["fulltext"], **resolve_fulltext(
            record, use_network=not args.no_network)}

    if args.download:
        from fetch_fulltext import download_record  # 复用下载实现
        target_dir = args.fulltext_dir or os.path.join(outdir, "fulltext")
        for record in merged:
            if record["fulltext"].get("url") and record["fulltext"]["status"] == "available":
                path, message = download_record(record, target_dir)
                if path:
                    record["fulltext"].update({"status": "downloaded", "path": path})
                elif message:
                    notes.append(f"{record['id']} 下载失败：{message}")

    existing, existing_meta = load_existing(args.merge_existing)
    merge_stats = None
    if existing:
        merged, merge_stats = apply_existing(merged, existing)
        log(f"并入既有文献库：新增 {merge_stats['new']}，更新 {merge_stats['updated']}")

    merged = sort_records(merged)
    assign_ids(merged, {r.get("id", "") for r in existing})

    library = {
        "schema_version": "1.0",
        "topic": topic,
        "created_at": existing_meta.get("created_at") or now_iso(),
        "updated_at": now_iso(),
        "counts": {
            "total": len(merged),
            "by_database": source_counts,
            "doi_verified": sum(1 for r in merged if r["verification"].get("doi_status") == "verified"),
            "fulltext_available": sum(1 for r in merged
                                      if r["fulltext"].get("status") in ("available", "downloaded")),
        },
        "sources": {"input_total": input_total, "duplicates_removed": stats["duplicates_removed"]},
        "records": merged,
    }
    write_json(os.path.join(outdir, "library.json"), library)
    write_text(os.path.join(outdir, "library.md"), library_markdown(topic, merged))
    write_text(os.path.join(outdir, "library.bib"), bibtex_entries(merged))
    write_text(os.path.join(outdir, "curation_report.md"),
               curation_report(topic, merged, stats, notes, source_counts, input_total, merge_stats))

    print(json.dumps({"total": len(merged), "input_total": input_total,
                      "duplicates_removed": stats["duplicates_removed"],
                      "counts": library["counts"]}, ensure_ascii=False, indent=2))
    print(f"\n文献库：{os.path.join(outdir, 'library.json')}\n"
          f"报告：{os.path.join(outdir, 'curation_report.md')}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
