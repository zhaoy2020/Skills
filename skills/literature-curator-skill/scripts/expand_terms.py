#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把种子词扩展成候选检索词：MeSH 受控词/入口词 + 本地词形变体。

用法：
    python expand_terms.py --terms "gut microbiome, machine learning"
    python expand_terms.py --mesh "machine learning" --mesh "colorectal neoplasms"
    python expand_terms.py --terms "16S rRNA" --offline --out keyword_candidates.json

产物（默认输出到 stdout，可指定 --out）：
    JSON：每个概念的 MeSH 信息、同义词、词形变体、建议检索词、截词建议
    Markdown 片段：可直接粘贴到 assets/keyword-matrix.template.md
最终词表必须由你确认后再填入 search_plan.json。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
from difflib import SequenceMatcher

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import get_json, get_text, init_console, log, now_iso, ncbi_api_key, write_json

NCBI_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

SPELLING = {
    "behaviour": "behavior", "behavioural": "behavioral", "tumour": "tumor",
    "colour": "color", "labelled": "labeled", "analyse": "analyze",
    "modelling": "modeling", "catalogue": "catalog", "oesophageal": "esophageal",
    "haematology": "hematology", "paediatric": "pediatric", "defence": "defense",
}

SUFFIXES = ("ing", "tion", "sion", "ies", "ical", "ic", "es", "s")


def _ncbi_params(extra: dict) -> dict:
    params = dict(extra)
    key = ncbi_api_key()
    if key:
        params["api_key"] = key
    return params


MESH_SECTION_HEADS = (
    "Subheadings:", "Previous Indexing:", "See Also:", "Entry Combination:",
    "Pharmacologic Action:", "All MeSH Categories", "Year introduced:",
    "Related Numbers:", "Registry Number", "Tree Number(s):",
)


def _parse_mesh_text(text: str, uid_list: list[str]) -> list[dict]:
    """解析 efetch db=mesh 返回的记录文本。

    该端点即使带 retmode=xml 也返回这种分段文本，格式为：
        N: <主题词名>
        ... 描述 ...
        Year introduced: ...
        Tree Number(s): A, B
        Entry Terms:
            <入口词>
    """
    records: list[dict] = []
    current: dict | None = None
    collecting = False
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        head = re.match(r"^\s*(\d+):\s+(.+?)\s*$", line)
        if head:
            current = {"descriptor": head.group(2), "tree_numbers": [], "entry_terms": []}
            records.append(current)
            collecting = False
            continue
        if current is None:
            continue
        stripped = line.strip()
        if not stripped:
            collecting = False
            continue
        if stripped.startswith("Tree Number(s):"):
            current["tree_numbers"] = [t.strip() for t in
                                       stripped.split(":", 1)[1].split(",") if t.strip()]
            collecting = False
            continue
        if stripped.startswith("Entry Terms:"):
            collecting = True
            continue
        if stripped.startswith(MESH_SECTION_HEADS):
            collecting = False
            continue
        if collecting and raw_line.startswith("    ") and not raw_line.startswith("        "):
            current["entry_terms"].append(stripped)
    for index, record in enumerate(records):
        record["ui"] = uid_list[index] if index < len(uid_list) else ""
        record["entry_terms"] = sorted(set(record["entry_terms"]))
    return records


def mesh_lookup(term: str, retmax: int = 5) -> list[dict]:
    """返回该词对应的 MeSH 主题词及其入口词（同义词）。"""
    search_url = f"{NCBI_BASE}/esearch.fcgi?" + urllib.parse.urlencode(
        _ncbi_params({"db": "mesh", "term": term, "retmax": str(retmax), "retmode": "json"}))
    data = get_json(search_url)
    uid_list = ((data or {}).get("esearchresult") or {}).get("idlist") or []
    if not uid_list:
        return []
    fetch_url = f"{NCBI_BASE}/efetch.fcgi?" + urllib.parse.urlencode(
        _ncbi_params({"db": "mesh", "id": ",".join(uid_list), "retmode": "xml"}))
    return [record for record in _parse_mesh_text(get_text(fetch_url), uid_list)
            if record["descriptor"]]


def local_variants(term: str) -> dict:
    """本地词形变体：单复数、连字符、英美拼写、截词建议。"""
    raw = term.strip()
    variants = {raw}
    words = raw.split()
    if "-" in raw:
        variants.add(raw.replace("-", " "))
    elif 1 < len(words) <= 3:
        variants.add(raw.replace(" ", "-"))
    last = words[-1]
    # 只对英文单词做单复数变体：多词短语加 s 会造出无意义词（machine learnings），
    # 中文词加 s 更是无意义（肠道菌群s）
    if len(words) == 1 and re.fullmatch(r"[A-Za-z][A-Za-z-]*", last) \
            and not last.endswith(("ing", "ics", "sis")):
        if last.endswith("s") and not last.endswith("ss"):
            variants.add(last[:-1])
        else:
            variants.add(last + "s")
    lowered = {w.lower(): w for w in words}
    for variant, replacement in SPELLING.items():
        if variant in lowered:
            variants.add(raw.replace(lowered[variant], replacement))
        if replacement in lowered:
            variants.add(raw.replace(lowered[replacement], variant))

    truncation = ""
    if len(last) >= 6:
        root = last
        for suffix in SUFFIXES:
            if root.endswith(suffix) and len(root) - len(suffix) >= 5:
                root = root[: -len(suffix)]
                break
        if root != last:
            truncation = " ".join(words[:-1] + [root + "*"])
    return {"variants": sorted(v for v in variants if v and v != raw),
            "truncation_suggestion": truncation}


def build_concept(term: str, use_network: bool, notes: list[str]) -> dict:
    mesh_records: list[dict] = []
    if use_network:
        try:
            mesh_records = mesh_lookup(term)
        except Exception as exc:
            notes.append(f"MeSH 查询失败：{term} -> {exc}")

    # 只把与种子词最接近的主题词作为受控词，其余作为相关主题词列出（避免混入过窄概念）
    primary = None
    if mesh_records:
        primary = max(mesh_records,
                      key=lambda item: SequenceMatcher(None, term.lower(),
                                                       item["descriptor"].lower()).ratio())
    entry_terms = list(primary["entry_terms"]) if primary else []
    related = [item for item in mesh_records if item is not primary]
    local = local_variants(term)

    suggested = [term] + [t for t in entry_terms if t.lower() not in {term.lower()}]
    return {
        "seed": term,
        "mesh": mesh_records,
        "primary_descriptor": primary,
        "related_descriptors": related,
        "descriptors": [item["descriptor"] for item in mesh_records],
        "entry_terms": sorted(set(entry_terms)),
        "variants": local["variants"],
        "truncation_suggestion": local["truncation_suggestion"],
        "suggested_terms": sorted(set(suggested + local["variants"]), key=lambda x: (len(x), x)),
    }


def markdown_section(concepts: list[dict]) -> str:
    lines = ["## 关键词候选（expand_terms.py 生成，需人工确认）", ""]
    for concept in concepts:
        lines += [f"### 种子词：{concept['seed']}", "",
                  "| 类型 | 词 | 来源 |", "| --- | --- | --- |"]
        primary = concept.get("primary_descriptor")
        if primary:
            lines.append(f"| 受控词 | {primary['descriptor']} | MeSH 主题词（DUI {primary['ui']}，"
                         f"树号 {', '.join(primary['tree_numbers']) or '无'}） |")
        for term in concept["entry_terms"]:
            lines.append(f"| 同义词 | {term} | MeSH 入口词 |")
        for variant in concept["variants"]:
            lines.append(f"| 词形变体 | {variant} | 本地规则 |")
        if concept["truncation_suggestion"]:
            lines.append(f"| 截词建议 | {concept['truncation_suggestion']} | 本地规则 |")
        for item in concept.get("related_descriptors") or []:
            lines.append(f"| 相关主题词（未纳入检索式） | {item['descriptor']} | MeSH 检索命中 |")
        lines.append("")
    return "\n".join(lines)


def plan_snippet(concepts: list[dict]) -> list[dict]:
    snippet = []
    for concept in concepts:
        primary = concept.get("primary_descriptor") or {}
        descriptor = primary.get("descriptor", "")
        seed = concept["seed"]
        terms = [seed] + [t for t in concept["suggested_terms"]
                          if t.lower() not in {descriptor.lower(), seed.lower()}]
        terms = terms[:8]
        # 自由文本检索的代表词：中文种子词时退回英文主题词
        representative = seed
        if re.search(r"[\u4e00-\u9fff]", representative):
            representative = descriptor or next(
                (t for t in terms if not re.search(r"[\u4e00-\u9fff]", t)), seed)
        snippet.append({
            "label": seed,
            "operator": "OR",
            "field": "tiab",
            "primary": representative,
            "terms": terms,
            "controlled": [descriptor] if descriptor else [],
            "truncate": False,
            "note": "由 expand_terms.py 生成，需核对同义词是否过宽",
        })
    return snippet


def main(argv: list[str] | None = None) -> int:
    init_console()
    parser = argparse.ArgumentParser(description="关键词扩展（MeSH + 词形变体）")
    parser.add_argument("--terms", default="", help="种子词，逗号分隔")
    parser.add_argument("--mesh", nargs="+", default=[], help="要查询 MeSH 的种子词（可多个）")
    parser.add_argument("--offline", action="store_true", help="不联网，只做本地词形变体")
    parser.add_argument("--out", default="", help="JSON 输出路径")
    parser.add_argument("--md", default="", help="Markdown 输出路径")
    args = parser.parse_args(argv)

    seeds: list[str] = []
    if args.terms:
        seeds += [t.strip() for t in args.terms.split(",") if t.strip()]
    seeds += [t.strip() for t in args.mesh if t.strip()]
    seeds = list(dict.fromkeys(seeds))
    if not seeds:
        print("错误：请用 --terms 或 --mesh 提供至少一个种子词。", file=sys.stderr)
        return 2

    use_network = not args.offline
    notes: list[str] = []
    if args.terms and use_network:
        notes.append("--terms 的词也尝试了 MeSH 映射；若返回主题词过宽，请以自由词为主。")
    concepts = [build_concept(seed, use_network, notes) for seed in seeds]
    payload = {"generated_at": now_iso(), "offline": args.offline, "notes": notes,
               "concepts": concepts, "search_plan_concepts": plan_snippet(concepts)}

    if args.out:
        write_json(args.out, payload)
        log(f"已写入：{args.out}")
    markdown = markdown_section(concepts)
    if args.md:
        with open(args.md, "w", encoding="utf-8") as handle:
            handle.write(markdown + "\n")
        log(f"已写入：{args.md}")

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print()
    print(markdown)
    if notes:
        print("注意事项：", file=sys.stderr)
        for note in notes:
            print(f"- {note}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
