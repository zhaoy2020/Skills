# arXiv 检索语法速查

用于构造 `search_papers.py` 中 `arxiv` 库的检索式（`--config` 的 `arxiv` 字段）。

## 1. 检索接口

arXiv API：`https://export.arxiv.org/api/query?search_query=<检索式>&start=0&max_results=10`

脚本固定使用 `sortBy=relevance`（相关度排序）；相关度相同时可改用 `submittedDate` 获取最新。

## 2. 字段前缀

检索式由"字段前缀 + 冒号 + 检索词"组成，不加前缀时默认检索全部字段（`all`）。

| 前缀 | 含义 | 示例 |
| --- | --- | --- |
| `all` | 全部字段 | `all:"machine learning"` |
| `ti` | 标题 | `ti:microbiome` |
| `au` | 作者 | `au:"Smith J"` |
| `abs` | 摘要 | `abs:"gut microbiome"` |
| `cat` | 学科分类 | `cat:q-bio.QM` |
| `jr` | 期刊引用 | `jr:"Nature"` |
| `rn` | 报告号 | `rn:1234` |
| `co` | 评论/备注字段 | `co:"comment"` |

## 3. 布尔运算符

`AND`、`OR`、`ANDNOT`（排除），用括号控制优先级：

```
cat:q-bio.QM AND (abs:"machine learning" OR abs:"deep learning")
abs:microbiome ANDNOT au:"Smith J"
```

短语必须加引号；字段前缀与括号可自由组合。

## 4. 常用学科分类（cat）

| 分类 | 含义 |
| --- | --- |
| `cs.AI` / `cs.LG` / `cs.CL` / `cs.CV` | 人工智能 / 机器学习 / 计算语言学 / 计算机视觉 |
| `stat.ML` | 统计学习 |
| `q-bio.QM` / `q-bio.GN` / `q-bio.MN` | 定量生物学 / 基因组学 / 分子网络 |
| `math.OC` / `math.ST` | 优化与控制 / 统计理论 |
| `physics.med-ph` | 医学物理 |
| `eess.SP` | 信号处理 |

完整列表见 https://arxiv.org/category_taxonomy 。跨学科检索可写 `(cat:q-bio.* OR cat:cs.*)`，但星号匹配在 API 中支持有限，更稳妥的方式是列出具体分类或用不带 `cat:` 的全字段检索。

## 5. 完整检索式示例

```
# 肠道微生物组 × 机器学习，限定量生物学与统计学习分类
(cat:q-bio.QM OR cat:q-bio.GN OR cat:stat.ML) AND
(abs:"gut microbiome" OR abs:"gut microbiota") AND
(abs:"machine learning" OR abs:"deep learning")

# 只查标题包含关键词的最新论文
ti:"large language model" AND cat:cs.CL
```

## 6. 脚本调用说明

- 脚本解析 Atom XML，输出标题、作者、年份、摘要、arXiv ID、DOI、PDF 链接、主分类。
- 检索式中的空格在 API 中需编码为 `+` 或 `%20`（脚本自动处理，手写 URL 时注意）。
- 用 `--since YYYY` 时脚本在本地按年份过滤（arXiv API 本身无日期过滤参数）。
- arXiv 不收录同行评审状态，检索到的是预印本；引用时标注 arXiv ID，若同时有 DOI 则优先引用正式发表版本。
