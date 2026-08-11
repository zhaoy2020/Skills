# Crossref 检索语法速查

用于构造 `search_papers.py` 中 `crossref` 库的检索式（`--config` 的 `crossref` 字段），以及手工构造 API URL。

## 1. 接口

works 端点：`https://api.crossref.org/works`

脚本把检索式传入 `query.bibliographic`（书名/标题+作者混合检索）。

## 2. 查询参数

| 参数 | 含义 |
| --- | --- |
| `query.bibliographic` | 标题+作者混合检索（最常用） |
| `query.title` | 仅标题 |
| `query.author` | 仅作者 |
| `query.container-title` | 仅期刊/丛书名 |
| `rows` | 返回条数（默认 20，最大 1000） |
| `sort` | `relevance` / `published` / `is-referenced-by-count` |
| `order` | `asc` / `desc` |
| `filter` | 结构化过滤，见下 |

## 3. 常用 filter

```
from-pub-date:2020-01-01
until-pub-date:2026-12-31
type:journal-article
has-full-text:true
has-references:true
is-referenced-by-count:>10
license.url:https://creativecommons.org/licenses/by/4.0/
```

多个 filter 用逗号连接（AND）。

## 4. 完整示例

```
https://api.crossref.org/works?query.bibliographic=gut microbiome machine learning&filter=from-pub-date:2020-01-01,until-pub-date:2026-12-31,type:journal-article&rows=10&sort=relevance&order=desc
```

## 5. 脚本调用说明

- 脚本返回标题、作者、年份、期刊、DOI、类型、被引次数、摘要（JATS XML 已去标签）。
- 很多文献在 Crossref 无摘要，属正常现象；需要摘要时回到 PubMed / Europe PMC / OpenAlex。
- 建议设置环境变量 `CROSSREF_MAILTO` 为你的邮箱，进入 polite pool 提升限速额度。
- Crossref 收录的是注册了 DOI 的正式出版物，不含预印本，适合与 arXiv 互补。
