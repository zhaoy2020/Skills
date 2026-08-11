# OpenAlex 检索语法速查

用于构造 `search_papers.py` 中 `openalex` 库的检索式（`--config` 的 `openalex` 字段），以及手工构造 API URL。

## 1. 接口

works 端点：`https://api.openalex.org/works`

脚本把检索式传入 `search` 参数（全字段相关度检索）。需要结构化过滤时手工构造 URL：

```
https://api.openalex.org/works?search=gut microbiome&filter=publication_year:2020-2026,is_oa:true&per-page=10
```

## 2. 常用 filter

| filter | 含义 | 示例 |
| --- | --- | --- |
| `title.search` | 标题检索 | `title.search:microbiome` |
| `abstract.search` | 摘要检索 | `abstract.search:"machine learning"` |
| `fulltext.search` | 全文检索 | `fulltext.search:microbiome` |
| `publication_year` | 年份范围 | `publication_year:2020-2026` |
| `is_oa` | 是否开放获取 | `is_oa:true` |
| `authorships.author.id` | 作者 ID | `authorships.author.id:A5023888391` |
| `primary_location.source.id` | 期刊 ID | `primary_location.source.id:S12345` |
| `type` | 文献类型 | `type:review`、`type:article` |
| `cited_by_count` | 被引次数下限 | `cited_by_count:>50` |

同一 filter 内多个条件用逗号（AND），不同值用竖线（OR）。

## 3. 排序与分页

- `sort=relevance_score:desc`（默认）、`cited_by_count:desc`、`publication_year:desc`。
- `per-page` 最大 200；大数据量分页用 `cursor=*` 游标。

## 4. 完整示例

```
# 标题/摘要层面的跨学科检索，限近 6 年开放获取
https://api.openalex.org/works?search=gut microbiome machine learning&filter=publication_year:2020-2026,is_oa:true&per-page=10
```

## 5. 脚本调用说明

- 脚本返回标题、作者、年份、期刊、DOI、OpenAlex ID、被引次数、开放获取 PDF 链接。
- 摘要以 `abstract_inverted_index`（倒排索引）存储，脚本已还原为正文；无摘要字段的文献 `abstract` 为空，不要误判为"无摘要"。
- OpenAlex 覆盖面广（含中文期刊），适合跨学科快速补全与被引影响分析。
