# arXiv 高级检索式说明

配置键：`arxiv`｜后端：Atom API `https://export.arxiv.org/api/query`｜覆盖：物理、数学、计算机、定量生物、统计、经济等预印本。

## 1. 语法要点

- 字段前缀加冒号，值用双引号：`abs:"machine learning"`。
- 布尔运算符为 `AND` / `OR` / `ANDNOT`（不是 `NOT`），必须大写，支持括号。
- 字段前缀写在引号外；多词短语必须加引号，否则按单词拆开。

```text
(abs:"gut microbiome" OR abs:"gut microbiota")
AND (abs:"machine learning" OR abs:"deep learning")
AND cat:q-bio.QM
ANDNOT abs:"animal model"
```

## 2. 常用字段前缀

| 前缀 | 含义 |
| --- | --- |
| `all:` | 全部元数据（宽松，用于放宽） |
| `ti:` | 标题 |
| `abs:` | 摘要（最常用） |
| `au:` | 作者（`au:"Hinton G"`） |
| `co:` | 评论或合作者 |
| `jr:` | 期刊引用（`jr:"Nature"`） |
| `cat:` | 分类（`cat:cs.LG`、`cat:q-bio.QM`、`cat:stat.ML`） |
| `rn:` | 报告号 |

## 3. 日期与排序

```text
submittedDate:[202001010000 TO 202612312359]
```

- 时间格式为 `YYYYMMDDHHMM`（UTC），区间两端必须有空格。
- `sortBy` 取 `relevance` / `submittedDate` / `lastUpdatedDate`；`sortOrder` 取 `ascending` / `descending`。
- 分页用 `start` 与 `max_results`，官方建议单次不超过 2000 条。

## 4. 返回字段与全文

- 返回 Atom XML：标题、作者、摘要、`published`、`primary_category`、`arxiv:doi`、`journal_ref` 与 PDF 链接。
- 全文 PDF 走 `https://arxiv.org/pdf/<id>`；脚本会先解析 `https://arxiv.org/abs/<id>` 的 `citation_pdf_url` 以取最新版本，避免下到旧版。
- 出现 `journal_ref` 或 `arxiv:doi` 表示该预印本已正式发表，整理阶段应与正式版合并为主记录。

## 5. 限速与礼貌请求

- 官方要求**每 3 秒最多 1 个请求**，脚本按此节流，不要并发轰炸。
- 大批量检索拆成多次串行请求并落盘（`raw/arxiv.json`），便于复现与续跑。

## 6. 常见陷阱

- arXiv 摘要检索的相关度排序较弱：命中即用，不要过度依赖排序；配合 `cat:` 限定学科能显著降噪。
- 分类代码要写对：`cs.LG` 是机器学习，`cs.AI` 偏通用人工智能，`q-bio.QM` 是定量方法。
- 预印本无同行评审信息，交付时必须标注版本与提交日期，不能当作已发表证据。
