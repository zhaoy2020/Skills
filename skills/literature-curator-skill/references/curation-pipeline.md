# 整理、去重、DOI 核验与全文获取

本文件规定"检索结果到可复用文献库"的整理规则。执行由 `scripts/curate_library.py` 完成，判定阈值以此处为准。

## 1. 流程总览

```text
raw/*.json 逐库原始结果
  -> merged.json    跨库合并去重（保留全部来源）
  -> library.json   元数据补全 + DOI 核验 + 全文线索 + 质量标记
  -> library.md / library.bib / curation_report.md
```

## 2. 去重与合并判定

按优先级依次比较，命中即判为同一文献：

| 优先级 | 依据 | 说明 |
| --- | --- | --- |
| 1 | 规范化 DOI | 统一小写、去掉 `https://doi.org/` 前缀 |
| 2 | PMID / PMCID / arXiv ID | 同一文献在不同库的稳定标识 |
| 3 | 归一化标题 + 年份 | 标题去掉标点、连接词、大小写后完全一致且年份相同 |
| 4 | 标题相似度不低于 0.85 | 词元集合相似度（Jaccard，长标题带副标题时用包含度补充），仅作兜底 |

阈值定在 0.85 是为了避免把同一系列的不同论文（Part I / Part II、会议版与期刊版）错误合并。相似度落在 0.6~0.85 之间时**不合并**，但在 curation report 中列为"疑似重复，待人工确认"。

比对前先做标题清洗：解码 HTML 实体（`&lt;i&gt;` 等）并去掉常见标记，否则同一篇文献会因转义符号被判为不同文献。

合并字段的取值规则：

- `title`：取最长且非占位符的一条（`(无标题)` 之类必须被替换）。
- `abstract`：取最长的一条（不同库的摘要完整度不同）。
- `authors`：取作者数最多的一条，不要拼接来自不同库的列表。
- `doi`：优先非空，Crossref 来源优先（其为出版方注册记录）。
- `year`：多数来源一致时取该年；不一致时取正式出版年，并在 `verification.notes` 记录差异。
- `sources`：**始终累加**，每条保留 `database / query / retrieved_at / url`。

## 3. DOI 核验（必做）

对有 DOI 的记录请求 `https://api.crossref.org/works/{doi}`，按标题判定：

| 标题相似度 | doi_status | 处理 |
| --- | --- | --- |
| 不低于 0.85 | verified | 用 Crossref 补全期刊、卷期页、作者、年份 |
| 0.40 至 0.85 | mismatch | 保留原 DOI，但记录 crossref_title，交付时提示人工确认 |
| 低于 0.40 或返回 404 | unresolved | 可能是预印本、刚上线或 DOI 抄录错误，改用标题反查 |
| 无 DOI | absent | 尝试标题反查补 DOI |

标题反查 DOI：用 `query.bibliographic` 检索 Crossref，**仅在标题相似度不低于 0.90 且年份差不超过 1** 时接受，并标记 `doi_source = title_match`。

硬性约束：

- **绝不臆造 DOI**。核验不通过就留空并标记，交由用户或出版社页面确认。
- 预印本（arXiv / bioRxiv / medRxiv）与正式发表版是两条可选记录：两版都在结果里时以正式版为主记录，预印本用 `related.preprint` 与之互指。
- 若 Crossref 记录带 `update-to` 撤稿/勘误信息，或 PubMed 文献类型含 `Retracted Publication`，写入 `verification.flags`。

## 4. 元数据补全

顺序：Crossref（权威书目）-> OpenAlex（被引次数、OA 状态、best_oa_location、领域标签）-> Europe PMC（PMID/PMCID 互转）。
只补空字段，不覆盖已有值；每个补全动作记入 `verification.sources_used`。

## 5. 全文获取阶梯

按顺序尝试，命中即停止，把来源写入 `fulltext.source`：

1. PMC 全文：有 `PMCID` 时先查 `https://www.ncbi.nlm.nih.gov/pmc/utils/oa/oa.fcgi?id=PMCxxxx` 的 OA PDF；没有则退回 Europe PMC 全文 XML `https://www.ebi.ac.uk/europepmc/webservices/rest/{PMCID}/fullTextXML`（JATS XML，可直接解析为全文文本，`fulltext.kind = "xml"`）。
2. arXiv / bioRxiv / medRxiv 预印本 PDF（有 `arxiv_id`，或无正式版时）。
3. OpenAlex `best_oa_location.pdf_url`、Crossref `link` 中标注为 PDF 的地址。
4. Unpaywall：`https://api.unpaywall.org/v2/{doi}?email=...`，取 `best_oa_location.url_for_pdf`，需设置环境变量 `UNPAYWALL_EMAIL`。
5. 出版社 landing page：**只记录链接**（优先 `https://doi.org/{doi}`），供用户在机构订阅下自行打开。

注意：Europe PMC 的 `https://europepmc.org/articles/PMCxxxx?pdf=render` 对脚本请求返回 403，不要把它当作可用全文链接；能用的是 OA 服务和全文 XML 接口。

禁止事项：不绕过付费墙、不使用文献海盗站镜像、不伪造"已获取全文"。无法获取时 `fulltext.status = "abstract_only"`，保留摘要与链接。

`fulltext.status` 取值：

| 取值 | 含义 |
| --- | --- |
| downloaded | 本地文件（PDF 或全文 XML）已落盘并通过校验 |
| available | 有可下载链接但尚未下载 |
| abstract_only | 仅有摘要 |
| unavailable | 连摘要也没有，只剩题录 |

## 6. 质量标记

每条记录在 `verification` 中保留 `doi_status`、`checked_at`、`flags`（撤稿、勘误、重复、标题不一致）、`sources_used`。
报告层面统计：各库命中数、去重淘汰数、DOI 核验通过率、OA 可得率、全文下载成功率、仅摘要条数。

## 7. 失败与限流处理

- 单库失败不阻塞整体流程：记入 `errors`，其余库照常整理。
- 命中 429/5xx 时按指数退避重试（脚本内置，最多 3 次），仍失败则跳过并如实报告。
- 无 `NCBI_API_KEY` 时 NCBI 限速 3 req/s，有 key 时 10 req/s；DOI 批量核验建议设置 `CROSSREF_MAILTO` 走 polite pool。
- 任何未完成环节都必须在交付说明中列出，不得省略。
