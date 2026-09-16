# PubMed 高级检索式说明

配置键：`pubmed`｜后端：NCBI E-utilities（esearch + efetch）｜覆盖：生物医学、生命科学、部分护理与公卫。

## 1. 布尔与分组

`AND` / `OR` / `NOT` 必须大写，默认从左到右计算，**必须用括号显式分组**。PubMed 不支持 `NEAR/x` 邻近算符，需要短语邻近时用引号短语加 `AND` 代替。

```text
("gut microbiome"[tiab] OR "gut microbiota"[tiab])
AND ("machine learning"[tiab] OR "deep learning"[tiab])
AND 2020:2026[dp]
```

## 2. 常用字段标签

| 标签 | 含义 | 示例 |
| --- | --- | --- |
| `[tiab]` | 标题或摘要（最常用） | `microbiome[tiab]` |
| `[ti]` / `[ab]` | 仅标题 / 仅摘要 | `biomarker[ti]` |
| `[tw]` | 标题、摘要、MeSH、关键词 | `microbiome[tw]` |
| `[mh]` | MeSH 主题词（自动含下位词） | `Gastrointestinal Microbiome[mh]` |
| `[mh:noexp]` | MeSH 主题词（不含下位词） | `Machine Learning[mh:noexp]` |
| `[majr]` | 主要主题词 | `Microbiota[majr]` |
| `[au]` / `[ad]` | 作者 / 单位 | `Smith J[au]` |
| `[ta]` | 期刊名（缩写或全称） | `Nature[ta]` |
| `[pt]` | 文献类型 | `review[pt]`、`meta-analysis[pt]` |
| `[la]` | 语言 | `english[la]` |
| `[dp]` | 出版日期 | `2020:2026[dp]` |
| `[sb]` | 子集 | `systematic[sb]`、`"free full text"[sb]` |
| `[doi]` | DOI 精确匹配 | `10.1038/xxx[doi]` |

## 3. 短语、截词与自动映射

- 精确短语用半角双引号：`"gut microbiome"[tiab]`。
- 截词 `*` **不能写在引号内**：写 `microb*[tiab]`，不要写 `"microb*"[tiab]`。
- 不加字段标签时 PubMed 会做自动词汇映射（Automatic Term Mapping），召回高于 `[tiab]`，用于"结果太少"时放宽。
- 停用词与超高频词（如 of、in）会被忽略，检索词不要以它们开头。

## 4. 日期与过滤

```text
2020:2026[dp]                             年份区间
"2020/01/01"[dp] : "2026/12/31"[dp]       精确起止（两侧空格不能省）
AND english[la]                           英文
AND humans[mh]                            人类研究
AND review[pt]                            综述
AND "free full text"[sb]                  有免费全文
```

脚本的 `--since YYYY` 会自动追加 `AND ("YYYY/01/01"[dp] : "3000/12/31"[dp])`。

## 5. 返回与限速

- esearch 取 PMID 列表（`retmode=json`，`sort=relevance`），再 efetch XML 取题录、摘要、DOI、作者、期刊。
- 无 API key 限速 3 req/s，有 key（环境变量 `NCBI_API_KEY`）10 req/s；脚本已按此节流。
- 命中数为 0 时先检查字段限定是否过窄、同义词是否过少，不要直接放弃该库。

## 6. PMID 与 PMCID 互转

```text
https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/?ids=36xxxxxx&format=json
```

一次可传多个 `ids`（逗号分隔），用于把 PMID 补成 PMCID 以便走 PMC OA 全文通道。

## 7. 常见陷阱

- `[dp]` 是出版日期，`[pdat]` 是 PubMed 录入日期，两者含义不同。
- 过于依赖 MeSH 会漏掉尚未标引的新文献（近 1 年记录多数无 MeSH），因此**受控词与自由词必须同块 OR**。
- `[ta]` 用规范缩写更稳，如 `Proc Natl Acad Sci U S A`。
