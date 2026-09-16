#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按检索计划生成各数据库的高级检索式，并可探测命中量。

用法：
    python build_queries.py --plan search_plan.json --outdir runs/my-topic
    python build_queries.py --plan search_plan.json --probe          # 探命中数
    python build_queries.py --plan search_plan.json --databases pubmed arxiv

产物：
    <outdir>/search_config.json   各库检索式（字符串，或 {"query","params"} 对象）
    <outdir>/strategy.md          检索式 + 命中数 + 命中量判断
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ASSETS_DIR, init_console, log, read_json, slugify, today, write_json, write_text
from _sources import BACKENDS, run_count

TEMPLATE_FILE = os.path.join(ASSETS_DIR, "query-templates.json")
RAW_TERM_PATTERN = re.compile(r"(\[[A-Za-z_ ]+\]$)|(^[A-Za-z_]+:)|(^\()")


def fill(template: str, **values) -> str:
    text = template
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text


def load_profiles() -> dict:
    data = read_json(TEMPLATE_FILE)
    return data.get("databases", {}) if isinstance(data, dict) else {}


def is_raw_term(term: str) -> bool:
    """已带字段标签（[tiab]）、字段前缀（abs:）或括号的写法原样透传。"""
    return bool(RAW_TERM_PATTERN.search(term.strip()))


def render_term(term: str, field_key: str, profile: dict, truncate: bool = False) -> str:
    raw = (term or "").strip()
    if not raw or raw == "none":
        return ""
    if is_raw_term(raw):
        return raw

    field_template = profile.get("field") or ""
    if field_key == "none" or not field_template:
        return fill(profile.get("phrase") or "{term}", term=raw)

    if field_key:
        field = (profile.get("field_map") or {}).get(field_key, field_key)
    else:
        field = profile.get("default_field") or ""
    if not field:
        return fill(profile.get("phrase") or "{term}", term=raw)

    if truncate and profile.get("truncate"):
        # 截词符不能落在引号内（PubMed 等），因此截词词不加引号
        truncated = fill(profile.get("truncate_template", "{term}*"), term=raw)
        return fill(field_template, phrase=truncated, field=field)

    phrase = fill(profile.get("phrase") or "{term}", term=raw)
    return fill(field_template, phrase=phrase, field=field)


def render_concept(concept: dict, profile: dict) -> str:
    field_key = concept.get("field", "")
    truncate = bool(concept.get("truncate"))
    parts: list[str] = []
    for term in concept.get("terms") or []:
        rendered = render_term(term, field_key, profile, truncate=truncate)
        if rendered:
            parts.append(rendered)
    controlled_field = profile.get("controlled_field") or ""
    for term in concept.get("controlled") or []:
        rendered = render_term(term, controlled_field or field_key, profile)
        if rendered:
            parts.append(rendered)
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    operator = profile.get("and", " AND ") if (concept.get("operator") or "OR").upper() == "AND" \
        else profile.get("or", " OR ")
    group = profile.get("group", "({inner})")
    return fill(group, inner=operator.join(parts)) if group else operator.join(parts)


def primary_terms(concepts: list[dict], profile: dict) -> str:
    chunks: list[str] = []
    for concept in concepts:
        candidate = concept.get("primary") or (concept.get("terms") or [None])[0]
        if not candidate:
            continue
        text = fill(profile.get("phrase") or "{term}", term=candidate) if profile.get("quote_text") \
            else str(candidate)
        chunks.append(text)
    return (profile.get("text_join") or " ").join(chunks)


def concept_blocks(concepts: list[dict]) -> list[list[str]]:
    blocks = []
    for concept in concepts:
        terms = [t for t in (concept.get("terms") or []) if t]
        terms += [t for t in (concept.get("controlled") or []) if t]
        if terms:
            blocks.append(terms)
    return blocks


def add_clause(clauses: list[str], text: str, profile: dict) -> None:
    """追加过滤子句；模板若以 AND 开头则去掉，由统一连接符拼接。"""
    value = text or ""
    joiner = profile.get("and") or " AND "
    if joiner and joiner.strip() and value.startswith(joiner):
        value = value[len(joiner):]
    value = value.strip()
    if value:
        clauses.append(value)


def exclude_expression(plan: dict, profile: dict) -> str:
    exclude = [t for t in (plan.get("exclude") or []) if t]
    if not exclude:
        return ""
    rendered = [t if is_raw_term(t) else fill(profile.get("phrase") or "{term}", term=t)
                for t in exclude]
    if profile.get("exclude_per_term"):
        return rendered[0] if len(rendered) == 1 else ""
    return profile.get("or", " OR ").join(rendered)


def exclude_fragments(plan: dict, profile: dict) -> list[str]:
    """排除词的最终片段：逐词排除（Google Scholar）或整组排除（其余库）。"""
    exclude = [t for t in (plan.get("exclude") or []) if t]
    template = profile.get("exclude_template")
    if not exclude or not template:
        return []
    if profile.get("exclude_per_term"):
        fragments = []
        for term in exclude:
            rendered = term if is_raw_term(term) else fill(profile.get("phrase") or "{term}", term=term)
            fragments.append(fill(template, inner=rendered))
        return fragments
    inner = exclude_expression(plan, profile)
    return [fill(template, inner=inner)] if inner else []


def group_field(concepts: list[dict], profile: dict) -> str:
    """整组表达式外统一加字段前缀时，决定用哪个字段。"""
    keys = {c.get("field", "") for c in concepts if (c.get("terms") or c.get("controlled"))}
    key = keys.pop() if len(keys) == 1 else ""
    if key == "none":
        return ""
    if key:
        return (profile.get("field_map") or {}).get(key, key)
    return profile.get("default_field") or ""


def render_database(database: str, profile: dict, plan: dict) -> dict | str:
    filters = plan.get("filters") or {}
    since = str(filters.get("since") or "")[:4]
    until = str(filters.get("until") or "")[:4]
    languages = filters.get("languages") or []
    types = filters.get("types") or []
    concepts = plan.get("concepts") or []
    options = (plan.get("database_options") or {}).get(database) or {}
    mode = profile.get("mode", "boolean")
    and_joiner = profile.get("and", " AND ")

    if mode == "terms":
        params = {"server": options.get("server", "biorxiv"),
                  "concept_terms": concept_blocks(concepts),
                  "max_pages": options.get("max_pages", 10)}
        return {"query": primary_terms(concepts, profile), "params": params}

    # field_position = "group" 时字段前缀加在整组表达式外（OpenAlex 的 filter 语法）
    concept_profile = profile
    if profile.get("field_position") == "group":
        concept_profile = {**profile, "field": "", "default_field": ""}
    expressions = [expr for expr in (render_concept(c, concept_profile) for c in concepts) if expr]

    if mode == "filter":
        inner = and_joiner.join(expressions)
        exclusion = exclude_expression(plan, profile)
        if exclusion:
            inner = f"{inner} NOT ({exclusion})" if inner else f"NOT ({exclusion})"
        field = group_field(concepts, profile)
        if inner and field:
            inner = fill(profile["field"], phrase=inner, field=field)
        filters_list = []
        if inner:
            filters_list.append(inner)
        year_template = (profile.get("param_templates") or {}).get("year")
        if year_template and (since or until):
            filters_list.append(fill(year_template, since=since or "1800", until=until or "3000"))
        if filters.get("open_access_only"):
            oa_template = (profile.get("param_templates") or {}).get("open_access")
            if oa_template:
                filters_list.append(oa_template)
        type_template = (profile.get("param_templates") or {}).get("type")
        if types and type_template:
            mapped = [(profile.get("type_map") or {}).get(t) or t for t in types]
            filters_list.append(fill(type_template, value="|".join(mapped)))
        params = {"filter": ",".join(filters_list)} if filters_list else {}
        return {"query": primary_terms(concepts, profile), "params": params}

    if mode == "text":
        params: dict = {}
        templates = profile.get("param_templates") or {}
        filter_parts: list[str] = []
        if templates.get("filter") and (since or until):
            filter_parts.append(fill(templates["filter"], since=since or "1800",
                                     until=until or "3000"))
        if types and templates.get("type"):
            mapped = [(profile.get("type_map") or {}).get(t) or t for t in types]
            filter_parts.append(fill(templates["type"], value="|".join(mapped)))
        if filters.get("open_access_only") and templates.get("open_access"):
            filter_parts.append(templates["open_access"])
        if filter_parts:
            params["filter"] = ",".join(filter_parts)
        if templates.get("year") and (since or until):
            params["year"] = fill(templates["year"], since=since or "", until=until or "")
        if templates.get("publicationTypes") and types:
            mapped = [(profile.get("type_map") or {}).get(t) or t for t in types]
            params["publicationTypes"] = ",".join(mapped)
        return {"query": primary_terms(concepts, profile), "params": params}

    # 布尔检索式（pubmed / europepmc / arxiv / google_scholar）
    clauses: list[str] = []
    if expressions:
        clauses.append(and_joiner.join(expressions))
    if (since or until) and profile.get("year_clause"):
        add_clause(clauses, fill(profile["year_clause"], since=since or "1800",
                                 until=until or "3000"), profile)
    if languages and profile.get("language_clause"):
        for language in languages:
            mapped = (profile.get("language_map") or {}).get(language, language)
            add_clause(clauses, fill(profile["language_clause"], language=mapped), profile)
    if types and profile.get("type_clause"):
        for record_type in types:
            value = (profile.get("type_map") or {}).get(record_type) or record_type
            if value:
                add_clause(clauses, fill(profile["type_clause"], value=value), profile)
    query = and_joiner.join(clauses)
    fragments = exclude_fragments(plan, profile)
    if fragments:
        rendered_exclusion = and_joiner.join(fragments)
        joiner = profile.get("exclude_joiner")
        query = f"{query}{joiner}{rendered_exclusion}" if joiner is not None \
            else and_joiner.join([part for part in (query, rendered_exclusion) if part])
    return query


def make_strategy_table(rows: list[dict]) -> str:
    lines = ["| 数据库 | 命中数 | 判断 | 检索式 |", "| --- | --- | --- | --- |"]
    for row in rows:
        query = str(row["query"]).replace("|", "\\|")
        if len(query) > 240:
            query = query[:240] + " …"
        hits = "未探测" if row["hits"] is None and not row.get("probed") else (
            "无接口" if row["hits"] is None else row["hits"])
        lines.append(f"| {BACKENDS[row['database']]['label']} | {hits} | {row['verdict']} | `{query}` |")
    return "\n".join(lines)


def verdict_for(hits: int | None) -> str:
    if hits is None:
        return "无接口/本地筛选，无法预估"
    if hits == 0:
        return "零结果，必须调整检索式"
    if hits > 1000:
        return "过宽，建议收紧"
    if hits >= 50:
        return "合适（初筛）"
    if hits >= 10:
        return "偏窄，可放宽"
    return "过窄，建议放宽"


def probe_all(config: dict[str, dict], plan: dict) -> dict[str, int | None]:
    filters = plan.get("filters") or {}
    since = str(filters.get("since") or "")[:4]
    until = str(filters.get("until") or "")[:4]

    def probe(item):
        database, spec = item
        if isinstance(spec, str):
            spec = {"query": spec, "params": {}}
        try:
            return database, run_count(database, spec, since, until)
        except Exception as exc:  # 单库失败不影响整体
            return database, None, str(exc)

    with ThreadPoolExecutor(max_workers=min(4, len(config) or 1)) as pool:
        outcomes = list(pool.map(probe, config.items()))
    hits: dict[str, int | None] = {}
    for outcome in outcomes:
        database = outcome[0]
        hits[database] = outcome[1]
        if len(outcome) > 2:
            log(f"[{database}] 命中量探测失败：{outcome[2]}")
    return hits


def main(argv: list[str] | None = None) -> int:
    init_console()
    parser = argparse.ArgumentParser(description="按检索计划生成各数据库高级检索式")
    parser.add_argument("--plan", "-p", required=True, help="检索计划 JSON（见 assets/search_plan.template.json）")
    parser.add_argument("--outdir", "-o", default="", help="输出目录；默认 runs/<slug>-<date>")
    parser.add_argument("--databases", "-d", nargs="+", default=[],
                        help="只生成指定数据库的检索式（默认取 plan.databases）")
    parser.add_argument("--probe", action="store_true", help="探测各库命中数（会发起网络请求）")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)

    plan = read_json(args.plan)
    if not isinstance(plan, dict):
        print("错误：检索计划必须是 JSON 对象。", file=sys.stderr)
        return 2

    profiles = load_profiles()
    databases = args.databases or plan.get("databases") or [
        "pubmed", "europepmc", "arxiv", "openalex", "crossref"]
    unknown = [db for db in databases if db not in profiles]
    if unknown:
        print(f"错误：模板中缺少数据库 {', '.join(unknown)}（可用：{', '.join(profiles)}）",
              file=sys.stderr)
        return 2

    config: dict[str, dict | str] = {}
    for database in databases:
        config[database] = render_database(database, profiles[database], plan)

    outdir = args.outdir or os.path.join(
        "runs", f"{plan.get('topic_slug') or slugify(plan.get('topic', 'search'))}-{today()}")
    config_path = os.path.join(outdir, "search_config.json")
    write_json(config_path, config)
    if args.verbose:
        log(f"已写入检索式：{config_path}")

    hits: dict[str, int | None] = {db: None for db in databases}
    if args.probe:
        if args.verbose:
            log(f"探测命中数：{', '.join(databases)}")
        hits = probe_all(config, plan)

    rows = [{"database": db, "query": config[db]["query"] if isinstance(config[db], dict) else config[db],
             "hits": hits.get(db), "verdict": verdict_for(hits.get(db)), "probed": args.probe}
            for db in databases]
    filters = plan.get("filters") or {}
    lines = [
        f"# 检索策略：{plan.get('topic', '(未命名主题)')}",
        "",
        f"- 生成时间：{today()}",
        f"- 年份范围：{filters.get('since') or '不限'} - {filters.get('until') or '不限'}",
        f"- 语言：{'、'.join(filters.get('languages') or []) or '不限'}",
        f"- 文献类型：{'、'.join(filters.get('types') or []) or '不限'}",
        f"- 数据库：{'、'.join(BACKENDS[db]['label'] for db in databases)}",
        "",
        "## 各库检索式与命中量",
        "",
        make_strategy_table(rows),
        "",
    ]
    if args.probe:
        lines += ["命中量判断标准：大于 1000 过宽；50 至 1000 合适；10 至 50 偏窄；小于 10 过窄。", ""]
    else:
        lines += ["尚未探测命中量。执行 `--probe` 可补齐该列，再决定是否调整检索式。", ""]
    lines += ["## 完整检索式", ""]
    for db in databases:
        value = config[db]
        lines += [f"### {BACKENDS[db]['label']}（配置键 `{db}`）", "", "```text",
                  json.dumps(value, ensure_ascii=False, indent=2) if not isinstance(value, str)
                  else value, "```", ""]
    strategy_path = os.path.join(outdir, "strategy.md")
    write_text(strategy_path, "\n".join(lines))
    if args.verbose:
        log(f"已写入检索策略：{strategy_path}")

    print(json.dumps(config, ensure_ascii=False, indent=2))
    print(f"\n检索式：{config_path}\n检索策略：{strategy_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
