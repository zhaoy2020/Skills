# Europe PMC 检索语法速查

用于构造 `search_papers.py` 中 `europepmc` 库的检索式（`--config` 的 `europepmc` 字段）。

## 1. 接口

Europe PMC REST：`https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=<检索式>&format=json&pageSize=25`

脚本默认按出版日期倒序排序，覆盖 PubMed 文献 + 预印本（bioRxiv/medRxiv 等）+ 开放获取全文，适合生物医学方向补充检索。

## 2. 字段前缀

字段前缀大写，与检索词之间用冒号：

| 前缀 | 含义 | 示例 |
| --- | --- | --- |
| `TITLE` | 标题 | `TITLE:"gut microbiome"` |
| `ABSTRACT` | 摘要 | `ABSTRACT:"machine learning"` |
| `AUTH` | 作者 | `AUTH:"Smith J"` |
| `JOURNAL` | 期刊名 | `JOURNAL:"Nature Microbiology"` |
| `AFF` | 作者单位 | `AFF:"Harvard"` |
| `SRC` | 数据来源 | `SRC:PMC`（开放获取全文）、`SRC:MED`（PubMed） |
| `DOI` | DOI | `DOI:10.1000/xyz` |
| `PMID` / `PMCID` | 标识号 | `PMID:12345678` |
| `PUB_YEAR` | 出版年 | `PUB_YEAR:2022` |

## 3. 布尔与短语

`AND` / `OR` / `NOT`，括号分组，短语加引号：

```
TITLE:"gut microbiome" AND (ABSTRACT:"machine learning" OR ABSTRACT:"deep learning")
```

## 4. 日期范围

```
PUB_YEAR:[2020 TO 2026]
FIRST_PDATE:[2020-01-01 TO 2026-12-31]
```

## 5. 完整检索式示例

```
TITLE:"gut microbiome" AND ABSTRACT:"machine learning" AND PUB_YEAR:[2020 TO 2026] AND (SRC:MED OR SRC:PMC)
```

## 6. 脚本调用说明

- 脚本返回标题、作者字符串、期刊、年份、摘要、DOI、PMID/PMCID、开放获取标记与文章链接。
- 检索式中 `:` 后不要留空格；空结果先检查字段前缀是否大写、冒号是否紧贴检索词。
- 与 PubMed 结果会有大量重叠，脚本默认跨库去重（按 DOI 或规范化标题）。
