# Crossref 检索式说明

配置键：`crossref`｜后端：`https://api.crossref.org/works`｜覆盖：DOI 注册元数据（几乎所有正式出版物），是**DOI 核验的权威来源**。

## 1. 检索参数

| 参数 | 含义 | 示例 |
| --- | --- | --- |
| `query.bibliographic` | 书目检索（题名、作者、期刊、年混合） | `query.bibliographic=gut microbiome machine learning` |
| `query.title` | 标题检索 | `query.title=microbiome` |
| `query.author` | 作者检索 | `query.author=Smith` |
| `filter` | 结构化过滤，多条件用逗号 | `from-pub-date:2020-01-01,type:journal-article` |
| `rows` | 每页条数（最大 1000） | `rows=50` |
| `sort` / `order` | `relevance` / `published` / `is-referenced-by-count` | `sort=relevance&order=desc` |
| `select` | 裁剪返回字段 | `select=DOI,title,author,container-title,issued` |
| `mailto` | polite pool 邮箱，建议设置 `CROSSREF_MAILTO` | `mailto=you@example.com` |

## 2. 常用 filter

```text
from-pub-date:2020-01-01           起始出版日期
until-pub-date:2026-12-31          截止出版日期
type:journal-article               文献类型（另有 proceedings-article、posted-content 等）
has-abstract:true                  有摘要
has-full-text:true                 有全文链接
issn:0028-0836                     期刊 ISSN
prefix:10.1038                     出版社 DOI 前缀
```

短语匹配可加引号（`query.bibliographic="gut microbiome"`），但 Crossref 不做严格布尔检索：**它的定位是补全与核验，不是主要检索源**。

## 3. DOI 核验（核心用途）

```text
GET https://api.crossref.org/works/{doi}
```

- 返回 `message.title`、`message.container-title`、`message.author`、`message.issued`、`message.type`、`message.is-referenced-by-count`。
- `message.update-to` / `update-to` 字段表示该 DOI 有撤稿或勘误更新，必须写入 `verification.flags`。
- DOI 不存在时返回 404，即判为 `unresolved`，不要猜测正确 DOI。

## 4. 标题反查 DOI

用 `query.bibliographic=<标题> + <第一作者>` 检索，取返回中题名与年份同时匹配的条目。
接受条件：标题相似度不低于 0.90 且年份差不超过 1，并标记 `doi_source = title_match`。

## 5. 常见陷阱

- Crossref 的摘要字段（`abstract`）经常缺失或为 JATS XML 片段，需清理标签后再使用。
- 返回的 `score` 是相关度分数，不同查询之间不可比，不要用它做"是否同一文献"的判据。
- 预印本在 Crossref 中类型为 `posted-content`，与正式发表版是两个 DOI，去重时按标题与年份合并。
