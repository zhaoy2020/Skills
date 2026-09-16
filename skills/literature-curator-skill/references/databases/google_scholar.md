# Google Scholar 检索式说明

配置键：`google_scholar`｜后端：第三方库 `scholarly`（无官方 API，抓取页面）｜覆盖：全学科，含学位论文、书籍、报告等灰色文献。

## 1. 定位

Google Scholar 在本技能中是**补充源**，不是主力：

- 收录与排序规则不透明、无结构化摘要、易触发验证码与限流。
- 失败时不要阻塞流程，改用 OpenAlex + Crossref 补全。
- 其独有价值是发现灰色文献（学位论文、技术报告）与"某个说法最早出自哪里"。

## 2. 语法

| 写法 | 作用 | 示例 |
| --- | --- | --- |
| `"..."` | 精确短语 | `"gut microbiome"` |
| `OR` | 或（必须大写） | `microbiome OR microbiota` |
| `-` | 排除词 | `microbiome -animal` |
| `intitle:` | 标题必须包含 | `intitle:microbiome` |
| `author:` | 作者 | `author:"Smith J"` |
| `source:` | 出版物 | `source:Nature` |
| `filetype:` | 文件类型 | `filetype:pdf` |
| `site:` | 限定站点 | `site:nih.gov` |
| `2020..2026` | 年份范围 | `microbiome 2020..2026` |

```text
intitle:microbiome ("machine learning" OR "deep learning") -animal 2020..2026
```

## 3. 与脚本配合

- `search_config.json` 中该键写普通检索式（引号短语 + OR + 排除词 + 年份区间），不需要字段前缀。
- 需要先安装可选依赖：`pip install -r scripts/requirements.txt`。
- 未安装依赖或触发反爬时，后端返回错误并记入 `errors`，其余数据库照常执行。

## 4. 常见陷阱

- 词间默认 AND，但同义词必须显式写 `OR`，否则会被当成必须同时出现。
- 结果里的年份偶尔会晚于当前年份（在线优先出版或抓取错误），脚本会过滤未来年份。
- 不要把 Scholar 的"引用次数"当作正式引用统计，需要精确数据时用 OpenAlex `cited_by_count` 或 Web of Science。
- 用于系统综述时必须在报告中说明它是补充源及抓取不稳定性。
