# OpenAlex 检索式说明

配置键：`openalex`｜后端：`https://api.openalex.org/works`｜覆盖：跨学科全局学术图谱，含中文期刊、被引关系与开放获取链接。

## 1. 两种检索方式

| 方式 | 参数 | 特点 |
| --- | --- | --- |
| 自由文本 | `search=...` | 全字段相关度检索，不接受布尔运算符 |
| 结构化过滤 | `filter=...` | 支持布尔、精确字段与数值过滤，**推荐用于正式检索** |

`search` 与 `filter` 可以同时使用：`search` 决定相关度排序，`filter` 决定范围。脚本优先使用 `filter` 形式，`filter` 失败或零结果时回退 `search`。

## 2. filter 语法

- 同一 filter 键内多个值用 `|` 表示 OR，用 `,` 表示 AND；不同键之间用 `,`（AND）。
- `.search` 结尾的 filter 支持布尔与括号：`title_and_abstract.search:("machine learning" OR "deep learning") AND microbiome`。
- 完整检索式必须整体 URL 编码后作为 `filter` 参数值传入。

```text
filter=title_and_abstract.search:("gut microbiome" OR "gut microbiota") AND ("machine learning" OR "deep learning"),publication_year:2020-2026,is_oa:true
```

## 3. 常用 filter

| filter | 含义 | 示例 |
| --- | --- | --- |
| `title_and_abstract.search` | 标题+摘要检索（支持布尔） | 见上 |
| `title.search` / `abstract.search` / `fulltext.search` | 分别限定字段 | `fulltext.search:"16S rRNA"` |
| `publication_year` | 年份或区间 | `publication_year:2020-2026` |
| `from_publication_date` / `to_publication_date` | 精确日期 | `from_publication_date:2020-01-01` |
| `is_oa` | 开放获取 | `is_oa:true` |
| `type` | 类型 | `type:review`、`type:article` |
| `authorships.author.id` | 作者 | `authorships.author.id:A5023888391` |
| `primary_location.source.issn` | 期刊 ISSN | `primary_location.source.issn:0028-0836` |
| `cited_by_count` | 被引下限 | `cited_by_count:>50` |
| `language` | 语言 | `language:en` |

## 4. 排序、分页与字段裁剪

| 参数 | 可用值 |
| --- | --- |
| `sort` | `relevance_score:desc`（默认）、`cited_by_count:desc`、`publication_date:desc` |
| `per-page` | 最大 200 |
| `cursor` | `*` 起始游标，用于深分页 |
| `select` | 只取需要的字段，如 `id,doi,title,publication_year,abstract_inverted_index,best_oa_location` |
| `mailto` | 你的邮箱，进入 polite pool，稳定性和限速都更好 |

## 5. 返回要点

- 摘要存于 `abstract_inverted_index`（倒排索引），脚本会还原为正文；**该字段为空不等于文献无摘要**，OpenAlex 未获授权时不提供。
- `best_oa_location.pdf_url` 是全文获取阶梯的第一站；`open_access.is_oa` 表示 OA 状态。
- `cited_by_count` 可作影响力参考，跨学科不可直接比较。

## 6. 常见陷阱

- 把带布尔的检索式塞进 `search` 参数是无效的：布尔只会被当成普通词。
- 布尔运算符必须大写；`AND` 优先级高于 `OR`，跨概念时要显式加括号。
- OpenAlex 的年份是 `publication_year`，预印本与正式版可能各有一条记录，去重靠 DOI 与标题。
