#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多数据库并行检索（支持逐库高级检索式、结果缓存与断点续跑）。

用法：
    python search_literature.py --config runs/<slug>/search_config.json \
        --plan runs/<slug>/search_plan.json --outdir runs/<slug> --parallel 4
    python search_literature.py --config config.json --databases pubmed arxiv --since 2020
    python search_literature.py --config config.json --refresh        # 忽略缓存重跑

产物：
    <outdir>/raw/<database>.json    每库原始结果（含检索式与时间戳）
    <outdir>/all_records.json       全部记录的汇总（未去重，含来源线索）
    <outdir>/retrieval_log.md       执行日志（各库条数、耗时、失败原因）
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import (init_console, load_query_config, log, now_iso, read_json,
                     write_json, write_text)
from _sources import BACKENDS, run_search


def cache_key(spec: dict, max_results: int, since: str, until: str) -> str:
    payload = json.dumps({"spec": spec, "max_results": max_results, "since": since,
                          "until": until}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:10]


def cache_path(cache_dir: str, database: str, key: str) -> str:
    return os.path.join(cache_dir, f"{database}_{key}.json")


def retrieve(database: str, spec: dict, max_results: int, since: str, until: str,
             cache_dir: str, refresh: bool, verbose: bool) -> dict:
    key = cache_key(spec, max_results, since, until)
    path = cache_path(cache_dir, database, key)
    if not refresh and os.path.exists(path):
        cached = read_json(path)
        cached["from_cache"] = True
        if verbose:
            log(f"[{database}] 缓存命中：{len(cached.get('records', []))} 条")
        return cached

    started = time.monotonic()
    payload = {
        "database": database,
        "query": spec.get("query", ""),
        "params": spec.get("params", {}),
        "since": since,
        "until": until,
        "max_results": max_results,
        "retrieved_at": now_iso(),
        "records": [],
        "error": "",
    }
    try:
        payload["records"] = run_search(database, spec, max_results, since, until)
    except Exception as exc:  # 单库失败不阻塞整体
        payload["error"] = f"{type(exc).__name__}: {exc}"
    payload["elapsed_seconds"] = round(time.monotonic() - started, 2)
    payload["from_cache"] = False
    if not payload["error"]:
        write_json(path, payload)
    log(f"[{database}] {len(payload['records'])} 条"
        + (f"，失败：{payload['error']}" if payload["error"] else f"，耗时 {payload['elapsed_seconds']}s"))
    return payload


def to_records(payload: dict, spec: dict) -> list[dict]:
    database = payload["database"]
    source = {
        "database": database,
        "query": payload.get("query") or json.dumps(spec.get("params", {}), ensure_ascii=False),
        "retrieved_at": payload.get("retrieved_at", now_iso()),
        "url": "",
    }
    records = []
    for record in payload.get("records", []):
        item = dict(record)
        item["sources"] = [{**source, "url": record.get("url", "")}]
        records.append(item)
    return records


def main(argv: list[str] | None = None) -> int:
    init_console()
    parser = argparse.ArgumentParser(description="多数据库并行文献检索")
    parser.add_argument("--config", "-c", required=True, help="检索配置 JSON（build_queries.py 产出）")
    parser.add_argument("--plan", "-p", default="", help="检索计划 JSON（提供 since/until/条数）")
    parser.add_argument("--outdir", "-o", default="", help="输出目录；默认取配置文件所在目录")
    parser.add_argument("--databases", "-d", nargs="+", default=[], help="只检索指定数据库")
    parser.add_argument("--max-results", "-n", type=int, default=0, help="每库条数上限")
    parser.add_argument("--since", default="", help="起始年份（覆盖检索计划）")
    parser.add_argument("--until", default="", help="截止年份（覆盖检索计划）")
    parser.add_argument("--parallel", type=int, default=4, help="并发库数")
    parser.add_argument("--refresh", action="store_true", help="忽略缓存重新检索")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)

    config = load_query_config(args.config)
    plan: dict = {}
    if args.plan and os.path.exists(args.plan):
        loaded = read_json(args.plan)
        if isinstance(loaded, dict):
            plan = loaded
    filters = plan.get("filters") or {}
    since = str(args.since or filters.get("since") or "")[:4]
    until = str(args.until or filters.get("until") or "")[:4]
    max_results = args.max_results or int(plan.get("max_results_per_database") or 50)

    databases = args.databases or list(config)
    unknown = [db for db in databases if db not in BACKENDS]
    if unknown:
        print(f"错误：未知数据库 {', '.join(unknown)}（可用：{', '.join(BACKENDS)}）",
              file=sys.stderr)
        return 2
    missing = [db for db in databases if db not in config]
    if missing:
        print(f"错误：检索配置缺少 {', '.join(missing)}", file=sys.stderr)
        return 2

    outdir = args.outdir or os.path.dirname(os.path.abspath(args.config))
    cache_dir = os.path.join(outdir, "cache")
    raw_dir = os.path.join(outdir, "raw")
    os.makedirs(cache_dir, exist_ok=True)
    os.makedirs(raw_dir, exist_ok=True)

    log(f"检索 {len(databases)} 个数据库，每库上限 {max_results} 条"
        + (f"，年份 {since}-{until}" if since or until else ""))
    with ThreadPoolExecutor(max_workers=max(1, min(args.parallel, len(databases)))) as pool:
        futures = {db: pool.submit(retrieve, db, config[db], max_results, since, until,
                                   cache_dir, args.refresh, args.verbose) for db in databases}
        payloads = {db: future.result() for db, future in futures.items()}

    all_records: list[dict] = []
    errors: dict[str, str] = {}
    for db in databases:
        payload = payloads[db]
        write_json(os.path.join(raw_dir, f"{db}.json"), payload)
        all_records.extend(to_records(payload, config[db]))
        if payload.get("error"):
            errors[db] = payload["error"]

    bundle = {
        "generated_at": now_iso(),
        "since": since,
        "until": until,
        "max_results_per_database": max_results,
        "query_map": config,
        "counts": {db: len(payloads[db].get("records", [])) for db in databases},
        "errors": errors,
        "total": len(all_records),
        "records": all_records,
    }
    write_json(os.path.join(outdir, "all_records.json"), bundle)

    lines = [
        "# 检索执行日志",
        "",
        f"- 执行时间：{bundle['generated_at']}",
        f"- 年份范围：{since or '不限'} - {until or '不限'}",
        f"- 每库上限：{max_results} 条",
        "",
        "| 数据库 | 返回条数 | 耗时(s) | 数据来源 | 错误 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for db in databases:
        payload = payloads[db]
        origin = "缓存" if payload.get("from_cache") else "网络"
        lines.append(f"| {BACKENDS[db]['label']} | {len(payload.get('records', []))} | "
                     f"{payload.get('elapsed_seconds', '')} | {origin} | {payload.get('error', '')} |")
    lines += ["", f"合计（未去重）：{len(all_records)} 条。下一步执行 `curate_library.py` 去重、核验 DOI 并获取全文线索。", ""]
    write_text(os.path.join(outdir, "retrieval_log.md"), "\n".join(lines))

    print(json.dumps({"counts": bundle["counts"], "total": bundle["total"],
                      "errors": errors}, ensure_ascii=False, indent=2))
    print(f"\n原始结果：{raw_dir}\n汇总：{os.path.join(outdir, 'all_records.json')}\n"
          f"日志：{os.path.join(outdir, 'retrieval_log.md')}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
