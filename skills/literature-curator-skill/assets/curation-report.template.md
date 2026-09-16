# 文献整理报告：<研究主题>

## 1. 检索概况

| 项目 | 内容 |
| --- | --- |
| 检索日期 | <YYYY-MM-DD> |
| 数据库 | <列表> |
| 年份范围 | <> |
| 各库检索式 | 见 `strategy.md` |

## 2. 数量统计

| 阶段 | 数量 |
| --- | --- |
| 各库命中合计（含重复） | |
| 去重后 | |
| DOI 核验通过（verified） | |
| DOI 存疑（mismatch） | |
| DOI 未解析（unresolved） | |
| 无 DOI（absent） | |
| 获得全文（downloaded / available） | |
| 仅摘要（abstract_only） | |
| 仅有题录（unavailable） | |

## 3. 数据质量问题

| 类型 | 数量 | 处理 |
| --- | --- | --- |
| 疑似重复（相似度 0.6~0.85） | | 列在下方待人工确认 |
| 标题不一致 | | 以 Crossref 题名为准 |
| 撤稿 / 勘误 | | 在库中标记 flags |
| 预印本与正式版并存 | | 互指并保留正式版为主记录 |

## 4. 全文获取情况

| 来源渠道 | 成功数 |
| --- | --- |
| OpenAlex OA | |
| Europe PMC / PMC OA | |
| arXiv / bioRxiv | |
| Unpaywall | |
| 仅有出版社链接（需机构订阅） | |

## 5. 失败与限制

- 检索失败的数据库与原因：
- 未扫描到的范围（如 bioRxiv 仅扫描前 N 页）：
- 无法核验的条目：

## 6. 产物与下一步

| 文件 | 说明 |
| --- | --- |
| `library.json` | 权威文献库，供后续阅读/总结/写作读取 |
| `library.md` | 人工浏览清单 |
| `library.bib` | 导入 EndNote / Zotero |
| `fulltext/` | 已下载 PDF |

下一步建议：<精读范围 / 需要补检索的方向 / 需要用户确认的条目>
