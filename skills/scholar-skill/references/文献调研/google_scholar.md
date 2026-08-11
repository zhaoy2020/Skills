# Google Scholar 检索语法速查

Google Scholar 没有官方检索 API，脚本中的 `google_scholar` 后端依赖第三方库 `scholarly` 抓取页面，可能被限流或弹出验证码。因此：

- 把 Google Scholar 当作**补充检索源**，不阻塞主流程；失败时改用 OpenAlex / Crossref 补全。
- 重要结论尽量用 PubMed / Europe PMC / 出版社网站交叉验证。

## 1. 基本语法

| 写法 | 作用 | 示例 |
| --- | --- | --- |
| `"..."` | 精确短语 | `"gut microbiome"` |
| `intitle:` | 标题中必须出现 | `intitle:microbiome` |
| `author:` | 指定作者 | `author:"Smith J"` |
| `source:` | 指定出版物 | `source:Nature` |
| `filetype:` | 限定文件类型 | `filetype:pdf` |
| `site:` | 限定站点 | `site:nih.gov` |
| `-` | 排除词 | `microbiome -animal` |
| `OR` | 或（必须大写） | `microbiome OR microbiota` |
| `2020..2025` | 数字/年份范围 | `microbiome 2020..2025` |

## 2. 示例

```
intitle:microbiome "machine learning" 2020..2025
"gut microbiome" author:"Smith J"
```

## 3. 与脚本的配合

- `--config` 中 `google_scholar` 字段写普通关键词检索式即可，如 `"gut microbiome" "machine learning"`。
- 需要先安装依赖：`pip install -r scripts/requirements.txt`。
- 脚本按年份过滤（`--since` 传给 `year_low`）。

## 4. 注意事项

- 大小写不敏感；默认词与词之间是 AND。
- 结果不含结构化摘要，适合发现"有哪些工作"而非获取摘要文本。
- 被引次数（cites）可作为影响力参考，但检索时该字段可能缺失。
- 不建议只依赖 Google Scholar 做系统综述，其收录与排序规则不透明。
