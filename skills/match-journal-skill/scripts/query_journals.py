#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Query the merged JCR 2025 IF + CAS (中科院) journal database and return a
ranked shortlist of candidate journals.

Database (default): assets/journals/Merged_JCR_China_2025_filtered.xlsx
  15,004 journals, one row per journal. Columns:
    journal    - full journal name
    if         - JCR impact factor 2025
    review     - review journal flag (是/否)
    oa         - open access flag (是/否)
    cat        - CAS main category, e.g. 医学, 生物学 (21 categories)
    cat_q      - CAS main-category quartile (1-4)
    cat_rank   - rank/total within main category, e.g. [77/5603]
    sub        - CAS subcategory, e.g. " ONCOLOGY 肿瘤学" (EN name + 中文名)
    sub_q      - CAS subcategory quartile (1-4)
    sub_rank   - rank/total within subcategory, e.g. [11/318]

Note: the table has no explicit JCR quartile column. An estimated JCR
quartile (jcr_q_est) is derived from the per-category rank percentile
(rank/total): Q1 <= 25%, Q2 <= 50%, Q3 <= 75%, otherwise Q4. Treat it as a
proxy and verify the latest official JCR quartile on the publisher's site.

Examples:
  python scripts/query_journals.py --info
  python scripts/query_journals.py --subcategory oncology --if-min 5 --if-max 15
  python scripts/query_journals.py --category 医学 --sub-q 2 --if-min 3 --oa yes --sort q --limit 30
  python scripts/query_journals.py --jcr-q 1 --review no --limit 20 --format json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    import pandas as pd
except ImportError:  # pragma: no cover
    sys.exit("pandas is required. Use the bundled Codex Python runtime.")

SKILL_ROOT = Path(__file__).resolve().parents[1]
DB_DEFAULT = (
    SKILL_ROOT / "assets" / "journals" / "Merged_JCR_China_2025_filtered.xlsx"
)

RANK_RE = re.compile(r"\[\s*(\d+)\s*/\s*(\d+)\s*\]")


def parse_rank(rank_str: object) -> tuple[int, int] | None:
    """Extract (rank, total) from strings like '[11/318]'."""
    if pd.isna(rank_str):
        return None
    m = RANK_RE.search(str(rank_str))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def est_jcr_q(sub_rank: object, cat_rank: object) -> int | None:
    """Estimate a JCR-style quartile from rank percentiles (25/50/75 splits)."""
    for source in (sub_rank, cat_rank):
        parsed = parse_rank(source)
        if parsed is None or parsed[1] == 0:
            continue
        pct = parsed[0] / parsed[1]
        if pct <= 0.25:
            return 1
        if pct <= 0.50:
            return 2
        if pct <= 0.75:
            return 3
        return 4
    return None


def load_db(path: Path) -> pd.DataFrame:
    df = pd.read_excel(path)
    df = df.rename(
        columns={
            "Journal.1": "journal",
            "IF(2025)": "if",
            "Review": "review",
            "Open Access": "oa",
            "大类": "cat",
            "大类分区": "cat_q",
            "大类排名": "cat_rank",
            "小类1": "sub",
            "小类1分区": "sub_q",
            "小类排名": "sub_rank",
        }
    )
    df = df.drop(columns=[c for c in df.columns if c == "Journal"], errors="ignore")
    df["if"] = pd.to_numeric(df["if"], errors="coerce")
    df["jcr_q_est"] = [
        est_jcr_q(s, c) for s, c in zip(df["sub_rank"], df["cat_rank"])
    ]
    df["rank_str"] = df["sub_rank"].fillna(df["cat_rank"])
    return df


def show_info(df: pd.DataFrame, path: Path) -> None:
    n = len(df)
    n_no_cas = int(df["cat"].isna().sum())
    ifs = df["if"].dropna()
    print(f"数据库: {path}")
    print(f"期刊总数: {n}")
    print(f"IF(2025) 范围: {ifs.min():.1f} - {ifs.max():.1f} (中位数 {ifs.median():.1f})")
    print(f"无中科院分区(仅有IF): {n_no_cas}")
    print()
    print("大类 (期刊数):")
    for cat, cnt in df["cat"].value_counts(dropna=False).items():
        label = cat if pd.notna(cat) else "(无)"
        print(f"  {label}: {cnt}")
    print()
    print("Review 期刊: 是={} 否={}".format(int((df['review']=='是').sum()), int((df['review']=='否').sum())))
    print("Open Access 期刊: 是={} 否={}".format(int((df['oa']=='是').sum()), int((df['oa']=='否').sum())))
    print()
    print("示例小类 (前 12):")
    for sub in df["sub"].dropna().unique()[:12]:
        print(f"  {str(sub).strip()}")
    print()
    print("提示: 该表无独立 JCR 分区列; jcr_q_est 为按学科排名百分位估算值。")


def apply_filters(df: pd.DataFrame, args: argparse.Namespace) -> pd.DataFrame:
    def has(x: object) -> bool:
        return pd.notna(x)

    if args.category:
        key = args.category.strip().lower().replace(" ", "")
        df = df[df["cat"].apply(lambda x: has(x) and key in str(x).lower())]
    if args.subcategory:
        key = args.subcategory.strip().lower().replace(" ", "")
        df = df[df["sub"].apply(lambda x: has(x) and key in str(x).lower())]
    if args.cat_q:
        df = df[df["cat_q"] == float(args.cat_q)]
    if args.sub_q:
        df = df[df["sub_q"] == float(args.sub_q)]
    if args.jcr_q:
        df = df[df["jcr_q_est"] == int(args.jcr_q)]
    if args.if_min is not None:
        df = df[df["if"] >= args.if_min]
    if args.if_max is not None:
        df = df[df["if"] <= args.if_max]
    if args.review is not None:
        df = df[df["review"] == ("是" if args.review == "yes" else "否")]
    if args.oa is not None:
        df = df[df["oa"] == ("是" if args.oa == "yes" else "否")]
    if args.keyword:
        key = args.keyword.strip().lower()
        df = df[df["journal"].apply(lambda x: has(x) and key in str(x).lower())]
    return df


def sort_df(df: pd.DataFrame, sort: str) -> pd.DataFrame:
    if sort == "if":
        return df.sort_values("if", ascending=False)
    if sort == "if-asc":
        return df.sort_values("if", ascending=True)
    if sort == "q":
        return df.sort_values(
            ["jcr_q_est", "if"], ascending=[True, False], na_position="last"
        )
    return df.sort_values("journal", key=lambda s: s.str.lower())


def trunc(s: object, width: int) -> str:
    t = str(s).strip() if pd.notna(s) else "-"
    return t if len(t) <= width else t[: width - 1] + "…"


def emit_table(df: pd.DataFrame) -> None:
    cols = [
        ("#", 3),
        ("Journal", 36),
        ("IF", 6),
        ("大类", 8),
        ("分区", 4),
        ("小类", 36),
        ("小类分区", 7),
        ("JCR_Q估", 7),
        ("排名", 11),
        ("Review", 7),
        ("OA", 4),
    ]
    header = "  ".join(name.ljust(w) for name, w in cols)
    print(header)
    print("-" * len(header))
    for i, (_, row) in enumerate(df.iterrows(), 1):
        cells = [
            str(i).ljust(3),
            trunc(row["journal"], 36).ljust(36),
            f"{row['if']:.1f}".ljust(6),
            trunc(row["cat"], 8).ljust(8),
            (str(int(row["cat_q"])) if pd.notna(row["cat_q"]) else "-").ljust(4),
            trunc(row["sub"], 36).ljust(36),
            (str(int(row["sub_q"])) if pd.notna(row["sub_q"]) else "-").ljust(7),
            (str(row["jcr_q_est"]) if pd.notna(row["jcr_q_est"]) else "-").ljust(7),
            trunc(row["rank_str"], 11).ljust(11),
            trunc(row["review"], 7).ljust(7),
            trunc(row["oa"], 4),
        ]
        print("  ".join(cells))


def emit_json(df: pd.DataFrame) -> None:
    records = []
    for _, row in df.iterrows():
        records.append(
            {
                "journal": row["journal"],
                "if": None if pd.isna(row["if"]) else float(row["if"]),
                "review": row["review"] if pd.notna(row["review"]) else None,
                "oa": row["oa"] if pd.notna(row["oa"]) else None,
                "cat": row["cat"] if pd.notna(row["cat"]) else None,
                "cat_q": int(row["cat_q"]) if pd.notna(row["cat_q"]) else None,
                "cat_rank": str(row["cat_rank"]).strip() if pd.notna(row["cat_rank"]) else None,
                "sub": str(row["sub"]).strip() if pd.notna(row["sub"]) else None,
                "sub_q": int(row["sub_q"]) if pd.notna(row["sub_q"]) else None,
                "sub_rank": str(row["sub_rank"]).strip() if pd.notna(row["sub_rank"]) else None,
                "jcr_q_est": row["jcr_q_est"] if pd.notna(row["jcr_q_est"]) else None,
                "rank_str": str(row["rank_str"]).strip() if pd.notna(row["rank_str"]) else None,
            }
        )
    print(json.dumps(records, ensure_ascii=False, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Query the merged JCR/CAS 2025 journal database and rank candidate journals."
    )
    parser.add_argument("--db", default=str(DB_DEFAULT), help="Path to the merged xlsx database")
    parser.add_argument("--info", action="store_true", help="Print database overview and exit")
    parser.add_argument("--category", help="Filter by CAS main category substring, e.g. 医学 / 生物 / 综合")
    parser.add_argument("--subcategory", help="Filter by CAS subcategory substring (EN or CN), e.g. oncology / 肿瘤 / microbiology")
    parser.add_argument("--cat-q", type=int, choices=[1, 2, 3, 4], help="CAS main-category quartile (1-4)")
    parser.add_argument("--sub-q", type=int, choices=[1, 2, 3, 4], help="CAS subcategory quartile (1-4)")
    parser.add_argument("--jcr-q", type=int, choices=[1, 2, 3, 4], help="Estimated JCR quartile (1-4)")
    parser.add_argument("--if-min", type=float, help="Minimum impact factor")
    parser.add_argument("--if-max", type=float, help="Maximum impact factor")
    parser.add_argument("--review", choices=["yes", "no"], help="Review journal flag")
    parser.add_argument("--oa", choices=["yes", "no"], help="Open access flag")
    parser.add_argument("--keyword", help="Substring match on journal name")
    parser.add_argument("--sort", choices=["if", "if-asc", "q", "name"], default="if",
                        help="Sort order (default: if, descending)")
    parser.add_argument("--limit", type=int, default=20, help="Max rows to output (default: 20)")
    parser.add_argument("--format", choices=["table", "json", "csv"], default="table")
    args = parser.parse_args()

    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"数据库文件不存在: {db_path}", file=sys.stderr)
        return 1

    df = load_db(db_path)
    if args.info:
        show_info(df, db_path)
        return 0

    result = apply_filters(df, args)
    result = sort_df(result, args.sort)
    if args.limit > 0:
        result = result.head(args.limit)

    print(f"匹配期刊数: {len(result)}  (筛选: category={args.category}, subcategory={args.subcategory}, "
          f"cat_q={args.cat_q}, sub_q={args.sub_q}, jcr_q={args.jcr_q}, "
          f"IF={args.if_min}-{args.if_max}, review={args.review}, oa={args.oa}, keyword={args.keyword})")
    if result.empty:
        print("无匹配结果。建议: 放宽分区/IF 限制, 或改用更宽泛的学科关键词后重试。")
        return 0

    if args.format == "json":
        emit_json(result)
    elif args.format == "csv":
        cols = ["journal", "if", "review", "oa", "cat", "cat_q", "cat_rank",
                "sub", "sub_q", "sub_rank", "jcr_q_est", "rank_str"]
        result[cols].to_csv(sys.stdout, index=False, encoding="utf-8-sig")
    else:
        emit_table(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
