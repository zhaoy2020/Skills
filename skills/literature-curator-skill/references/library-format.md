# 文献库目录与数据格式约定

检索与整理的产物必须落到固定结构，后续阅读、总结、写作任务才能直接复用。

## 1. 运行目录

每次检索任务一个目录 `runs/<slug>/`，`slug` = 主题英文短名 + 日期，如 `gut-microbiome-ml-20260916`。

```text
runs/<slug>/
  search_plan.json     关键词、概念块与过滤条件（输入）
  keyword_matrix.md    关键词矩阵（人类可读）
  search_config.json   各数据库检索式（build_queries.py 产出）
  strategy.md          检索式、各库命中数、命中量判断
  raw/<database>.json  每个库的原始返回（含 query、retrieved_at、errors）
  merged.json          跨库合并去重后的记录
  library.json         权威文献库（下游唯一入口）
  library.md           人类可读清单（按年份分组）
  library.bib          BibTeX，可直接导入 EndNote / Zotero / LaTeX
  curation_report.md   整理报告（去重、核验、全文、失败与下一步）
  fulltext/            下载到的 PDF
```

## 2. library.json 结构

```json
{
  "schema_version": "1.0",
  "topic": "机器学习预测肠道微生物组与结直肠癌风险",
  "created_at": "2026-09-16T10:00:00Z",
  "updated_at": "2026-09-16T10:20:00Z",
  "counts": {"total": 128, "by_database": {"pubmed": 60, "arxiv": 12}},
  "records": [
    {
      "id": "rec-0001",
      "title": "...",
      "authors": ["Last First"],
      "year": "2023",
      "venue": "Nature Medicine",
      "type": "journal-article",
      "doi": "10.1038/s41591-023-00000-0",
      "pmid": "", "pmcid": "", "arxiv_id": "",
      "url": "https://doi.org/10.1038/...",
      "pdf_url": "",
      "abstract": "...",
      "keywords": [],
      "open_access": true,
      "cited_by_count": 42,
      "sources": [
        {"database": "pubmed", "query": "\"...\"[tiab] AND ...", "retrieved_at": "2026-09-16T10:05:00Z", "url": "https://pubmed.ncbi.nlm.nih.gov/36xxxxxx/"}
      ],
      "verification": {
        "doi_status": "verified",
        "checked_at": "2026-09-16T10:15:00Z",
        "crossref_title": "",
        "doi_source": "crossref",
        "flags": [],
        "sources_used": ["crossref", "openalex"],
        "notes": ""
      },
      "fulltext": {"status": "available", "path": "", "source": "unpaywall", "url": "https://...pdf", "kind": "pdf"},
      "related": {"preprint": "", "published": "", "duplicates": []},
      "tags": [],
      "notes": "",
      "user_status": "unread"
    }
  ]
}
```

字段约定重点：

- `id` 稳定不变（`rec-####`）。增量更新以 `id` / `doi` 为键合并，**不重排已有记录**。
- `sources` 是审计线索：保留每个库的原始检索式与链接，任何结论都能回溯到检索动作。
- `verification` 与 `fulltext` 由脚本维护；`tags`、`notes`、`user_status` 留给用户与下游技能写入，脚本不得覆盖。
- 空值统一用 `""` / `[]` / `false`，不要与 `null` 混用。

## 3. 其他产物的约定

- `library.md`：按年份倒序，每条含题录、DOI 链接、来源库、被引次数、全文状态，便于人工浏览与勾选。
- `library.bib`：BibTeX key = 第一作者姓氏 + 年份 + 标题首词（小写）；写入 `doi`、`url`、`abstract` 字段。
- `fulltext/<firstAuthor><year>_<标题首词>_<id>.pdf|.xml`：文件名只含 `[A-Za-z0-9_.-]`；PDF 校验 `%PDF` 头部与文件大小，全文 XML 校验以 `<` 开头且含正文节点。`fulltext.kind` 记录实际类型（`pdf` 或 `xml`）。

## 4. 下游消费

后续任务（精读、翻译、综述、写作、投稿匹配）直接读取 `library.json`：

1. 按 `tags` / `keywords` / 年份筛选候选文献；
2. 用 `fulltext.path` 定位 PDF，缺失时回退 `fulltext.url`，再回退 `abstract`；
3. 引用信息一律取自 `doi` / `venue` / `year` / `authors`，不要在写作阶段重新拼 DOI；
4. 精读结论写回 `notes` 与 `tags`，让同一份库持续增值。

## 5. 增量更新

再次检索同一主题时：

1. 新建 `runs/<slug>-2/`，绝不复用旧目录的 `raw/`；
2. 合并阶段同时读取旧 `library.json` 与新结果，按 DOI 与标题去重；
3. 已存在记录只补空字段、累加 `sources`，保留原有 `tags` / `notes` / `fulltext`；
4. 在 `curation_report.md` 中给出"新增 N 条、更新 M 条、无变化 K 条"。
