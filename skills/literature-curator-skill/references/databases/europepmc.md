# Europe PMC 高级检索式说明

配置键：`europepmc`｜后端：REST `https://www.ebi.ac.uk/europepmc/webservices/rest/search`｜覆盖：生物医学全文学术聚合，含 PMC 全文与预印本（`SRC:PPR`）。

## 1. 语法要点

- 布尔运算符 `AND` / `OR` / `NOT` 必须大写，支持括号分组。
- 字段前缀用**冒号**且字段名大写：`TITLE:"gut microbiome"`。
- 短语用双引号；不加字段前缀时作全字段检索。
- 支持词尾通配符 `*`，不支持复杂邻近算符。

```text
(TITLE:"gut microbiome" OR ABSTRACT:"gut microbiota")
AND (ABSTRACT:"machine learning" OR ABSTRACT:"deep learning")
AND (FIRST_PDATE:[2020-01-01 TO 2026-12-31])
AND PUB_TYPE:"review"
```

## 2. 常用字段

| 字段 | 含义 | 示例 |
| --- | --- | --- |
| `TITLE` / `ABSTRACT` / `TITLE_ABS` | 标题 / 摘要 / 标题+摘要 | `TITLE_ABS:"microbiome"` |
| `AUTH` | 作者 | `AUTH:"Smith J"` |
| `JOURNAL` | 期刊名 | `JOURNAL:"Nature"` |
| `KW` | 关键词字段 | `KW:"machine learning"` |
| `MESH` | MeSH 主题词 | `MESH:"Machine Learning"` |
| `PUB_TYPE` | 文献类型 | `PUB_TYPE:"review"` |
| `LANG` | 语言（三字母码） | `LANG:"eng"` |
| `SRC` | 来源库 | `SRC:MED`、`SRC:PMC`、`SRC:PPR`（预印本） |
| `FIRST_PDATE` | 首次发表日期 | `FIRST_PDATE:[2020-01-01 TO 2026-12-31]` |
| `PUB_YEAR` | 出版年 | `PUB_YEAR:2024` |
| `DOI` / `PMID` / `PMCID` | 标识符 | `DOI:"10.1038/xxx"` |
| `OPEN_ACCESS` | 免费全文 | `OPEN_ACCESS:Y` |
| `HAS_PDF` | 有 PDF | `HAS_PDF:Y` |

字段与语法以 europepmc.org 高级检索页的 Syntax 提示为准；某字段报错时去掉该限定重试，并把调整记入 `strategy.md`。

## 3. 查询参数（脚本已使用）

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| `query` | 检索式 | 必填 |
| `format` | `json` | 返回格式 |
| `resultType` | `lite`（默认）/ `core` | `core` 返回摘要、`citedByCount`、`fullTextIdList`、`isOpenAccess`、`hasPDF` |
| `pageSize` | 1~1000 | 每页条数 |
| `sort` | `P_PDATE_D desc`、`CITED desc`、`relevance` | 日期 / 被引 / 相关度 |
| `cursorMark` | `*` 起始 | 深分页游标 |

响应中的 `hitCount` 用于命中量校准，`nextCursorMark` 用于翻页。

## 4. 与 PubMed 的分工

- Europe PMC 覆盖 PMC 全文、预印本与专利，**摘要与全文检索能力比 PubMed 强**。
- 需要"全文里提到某方法"时用它（不加字段前缀即全字段检索）；需要精确题录过滤时用 PubMed。
- 二者结果大量重叠，交给整理阶段按 DOI/PMID 去重，不要为了避免重复而只查一个。

## 5. 常见陷阱

- 预印本的 `PUB_YEAR` 常为空，跨年过滤优先用 `FIRST_PDATE`。
- `resultType=lite` 不含摘要，容易误判"无摘要"；需要摘要必须用 `core`。
- 预印本无 MeSH，`SRC:PPR` 与 `MESH` 组合检索会接近零结果。
