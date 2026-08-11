# PubMed 高级检索语法速查

用于构造 `search_papers.py` 中 `pubmed` 库的检索式（`--config` 的 `pubmed` 字段），以及编写检索策略说明。

## 1. 布尔运算符

`AND`、`OR`、`NOT` 必须大写，按从左到右的优先级执行，用括号改变优先级。

```
"gut microbiome"[tiab] AND ("machine learning"[tiab] OR "deep learning"[tiab])
```

## 2. 常用字段标签

标签加在检索词/短语后的方括号内。

| 标签 | 含义 | 示例 |
| --- | --- | --- |
| `[tiab]` | 标题或摘要 | `microbiome[tiab]` |
| `[ti]` | 仅标题 | `microbiome[ti]` |
| `[ab]` | 仅摘要 | `microbiome[ab]` |
| `[au]` | 作者 | `Smith J[au]` |
| `[ad]` | 作者单位 | `Harvard[ad]` |
| `[ta]` | 期刊名（缩写） | `Nature[ta]` |
| `[dp]` | 出版日期 | `2020:2026[dp]` |
| `[mh]` | MeSH 主题词（含下位词） | `Gastrointestinal Microbiome[mh]` |
| `[mh:noexp]` | MeSH 主题词（不扩展） | `Machine Learning[mh:noexp]` |
| `[majr]` | 主要主题词 | `Microbiota[majr]` |
| `[pt]` | 文献类型 | `review[pt]`、`meta-analysis[pt]` |
| `[la]` | 语言 | `english[la]` |
| `[tw]` | 文本词（标题/摘要/MeSH/关键词） | `microbiome[tw]` |
| `[doi]` | DOI | `10.1000/xyz[doi]` |

## 3. 短语、截词与特殊符号

- 精确短语用双引号：`"gut microbiome"[tiab]`。
- 截词用 `*`：`microb*[tiab]` 可匹配 microbiota、microbiome、microbial 等。
- 单数/复数、英美拼写差异：PubMed 会自动处理大多数拼写变体，但用 `[tiab]` 时要显式写出关键变体。
- 不支持 NEAR/邻近检索（已停用），用"引号短语 + AND"代替。

## 4. 日期范围

```
2020:2026[dp]                     # 2020-2026 年
"2020/01/01"[dp] : "2026/12/31"[dp]  # 精确起止日期
```

`search_papers.py` 的 `--since YYYY` 会自动把 `AND ("YYYY/01/01"[dp] : "3000/12/31"[dp])` 附加到检索式上。

## 5. 常用过滤组合

```
AND english[la]            # 英文文献
AND humans[mh]             # 人类研究
AND review[pt]             # 综述
AND systematic[sb]         # 系统评价子集
AND "free full text"[sb]   # 免费全文
```

## 6. 完整检索式示例

```
("gut microbiome"[tiab] OR "gut microbiota"[tiab])
AND ("machine learning"[tiab] OR "deep learning"[tiab])
AND (disease prediction[tiab] OR biomarker[tiab])
AND 2020:2026[dp] AND english[la] AND review[pt]
```

## 7. 脚本调用说明（E-utilities）

- 脚本用 esearch（`retmode=json`，按相关度排序）拿 PMID 列表，再用 efetch（XML）取标题、作者、期刊、年份、摘要、DOI。
- 无 API key 时 NCBI 限速 3 req/s，脚本已内置等待；建议注册 NCBI API key 并设置环境变量 `NCBI_API_KEY`（10 req/s）。
- 零结果时先检查检索式是否过窄：去掉小众同义词、缩短日期范围、把 `[tiab]` 放宽为不加字段标签（利用自动词汇映射）。

## 8. 注意事项

- 检索式中的括号、引号、冒号都是半角；中文文献较少，PubMed 主要覆盖英文。
- 检索式要记录在调研报告的"检索策略"部分，保证可复现。
