# bioRxiv / medRxiv 检索式说明

配置键：`biorxiv`（脚本内 `params.server` 可取 `biorxiv` 或 `medrxiv`）｜后端：`https://api.biorxiv.org/details/...`｜覆盖：生命科学（bioRxiv）与临床医学（medRxiv）预印本。

## 1. 接口特点：没有关键词检索

该 API **只按日期窗口 + 游标翻页**返回该时间段内的全部预印本，**不提供关键词参数**。因此：

- 关键词筛选在本地完成：`search_literature.py` 会按概念块逐条匹配标题与摘要，要求每条概念块至少命中一个词（概念块之间是 AND，块内是 OR）。
- 日期窗口必须收窄（例如近 1~3 年），否则需要翻大量页；脚本用 `--max-pages` 限制扫描量并在报告中如实说明"未扫全"。
- 只查近两年、只做初步追踪时，直接翻页即可；做大范围调研时优先用 Europe PMC 的 `SRC:PPR` 布尔检索，覆盖面更全且能精确过滤。

```text
GET https://api.biorxiv.org/details/biorxiv/2025-01-01/2026-09-16/0
GET https://api.biorxiv.org/details/medrxiv/2025-01-01/2026-09-16/0
```

## 2. 返回字段

| 字段 | 含义 |
| --- | --- |
| `doi` | 预印本 DOI（前缀 `10.1101`） |
| `title` / `abstract` | 题名与摘要 |
| `authors` | 作者串（需自行切分） |
| `date` | 发布日期 |
| `version` | 版本号（同一 DOI 会返回多个版本，取最新） |
| `category` | 学科分类 |
| `published` | 若已正式发表，给出期刊与 DOI 或 `NA` |
| `server` | `biorxiv` / `medrxiv` |

单篇查询：`https://api.biorxiv.org/details/biorxiv/{doi}`；已发表版关联：`https://api.biorxiv.org/pubs/biorxiv/{from}/{to}/{cursor}`。

## 3. 整理要点

- 同一 DOI 的多个版本要去重，只保留最高 `version`。
- `published` 非 `NA` 时说明该预印本已正式发表：整理阶段把它作为预印本记录并与正式版互指（`related.published`），主记录用正式版。
- 预印本 PDF 可从 `https://www.biorxiv.org/content/{doi}v{version}.full.pdf` 获取（部分需遵守站点条款，脚本仅在可下载时获取）。

## 4. 常见陷阱

- 一次翻页最多 100 条，且日期跨度越大页数越多；脚本用 `--max-pages` 封顶，务必在报告中标注扫描范围。
- medRxiv 与 bioRxiv 是两个独立 server，临床主题要查 medRxiv。
- 预印本未经同行评审，交付与写作时必须明确标注，不能与已发表文献混同陈述。
