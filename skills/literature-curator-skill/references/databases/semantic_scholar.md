# Semantic Scholar 检索式说明

配置键：`semantic_scholar`｜后端：Graph API `https://api.semanticscholar.org/graph/v1/paper/search`｜覆盖：跨学科，含引用网络与开放获取 PDF 链接。

## 1. 检索参数

| 参数 | 含义 | 示例 |
| --- | --- | --- |
| `query` | 关键词/短语检索，多词之间为 AND 语义 | `query=gut microbiome machine learning` |
| `fields` | 必填，返回字段白名单 | `fields=title,abstract,year,venue,externalIds,authors,openAccessPdf,citationCount` |
| `year` | 年份或区间 | `year=2020-2026` |
| `publicationTypes` | 类型，逗号分隔 | `publicationTypes=JournalArticle,Review` |
| `fieldsOfStudy` | 学科 | `fieldsOfStudy=Biology,Computer Science` |
| `minCitationCount` | 被引下限 | `minCitationCount=10` |
| `limit` | 每页条数（最大 100） | `limit=50` |
| `offset` / `token` | 分页 | 首次不传 `token` |

## 2. 鉴权与限速

- 无 API key 走共享池，很容易返回 429；批量检索前设置环境变量 `S2_API_KEY`。
- 有 key 时建议不超过 1 req/s（默认限速），脚本已节流；429 时按退避重试，仍失败则跳过该库并记入 `errors`。
- `fields` 参数不能省略，否则只返回 `paperId`。

## 3. 有用的返回字段

| 字段 | 用途 |
| --- | --- |
| `externalIds` | 含 DOI / PubMed / ArXiv，是跨库去重的关键 |
| `openAccessPdf.url` | 直接可下载的 OA PDF，用于全文获取 |
| `citationCount` / `influentialCitationCount` | 影响力参考 |
| `publicationTypes` | 判断综述/期刊论文 |
| `tldr` | 一段式要点（机器生成，需自行核查，不可直接引用） |

## 4. 单篇查询

```text
GET https://api.semanticscholar.org/graph/v1/paper/DOI:10.1038/xxx?fields=title,abstract,externalIds,openAccessPdf
```

可用于按 DOI 补 `openAccessPdf` 与引用数，URL 中 DOI 需保留原始斜杠。

## 5. 常见陷阱

- 该库对同一检索的排序会随负载变化，结果不稳定，只作补充源。
- `abstract` 常被截断，不要以它作为摘要的最终版本（优先 Europe PMC/PubMed）。
- 无 key 时频繁调用会被临时封禁，务必先设置 `S2_API_KEY` 或把它放在其他库之后。
