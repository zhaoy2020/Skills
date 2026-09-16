# 关键词分析与概念块构建

本文件解决"拿到研究方向/研究内容/零散检索词之后，如何得到每个数据库都能用的关键词集合"。
关键词不是把研究方向整段丢给数据库，而是拆成**概念块（concept block）**，再逐块扩词。

## 1. 从研究描述中抽取要素

| 学科类型 | 要素划分 | 示例（"机器学习预测肠道微生物组与结直肠癌关系"） |
| --- | --- | --- |
| 生物医学 | PICO / PEO：人群-干预（暴露）-对照-结局 | P 结直肠癌人群；E 肠道微生物组；O 风险预测 |
| 计算机 / 工程 | 任务-方法-数据-评价 | 任务 疾病预测；方法 机器学习；数据 16S rRNA 测序数据 |
| 化学 / 材料 | 物质-性质-方法-应用 | 物质 MOF；性质 吸附容量；方法 DFT 计算 |
| 社科 / 管理 | 现象-机制-情境-方法 | 现象 数字化转型；情境 中小企业 |

抽取时区分**必须出现的核心概念**和**可选修饰**。可选修饰不要放进检索式，它会带来零结果。

## 2. 概念块到检索式的逻辑结构

- 一个概念块 = 一个必须被满足的概念，块内同义词之间是 **OR**。
- 概念块之间是 **AND**。
- 块数量控制在 **2~4 个**：每增加一个 AND 块，命中数通常下降一个数量级。
- 排除词（NOT）尽量少，只排除**确知污染结果**的词（如 animal model、in vitro），排除会同时误伤相关文献。

```text
(块1 同义词 OR 同义词 ...)
AND (块2 同义词 OR 同义词 ...)
AND (块3 同义词 OR 同义词 ...)
NOT (确知无关词 OR ...)
```

## 3. 单个概念块的扩词顺序

按以下顺序扩，逐层增加召回，每层都要问"这个词会让结果变脏吗"：

1. **受控词**（MeSH / EMTREE / 期刊主题词）：`Machine Learning[mh]` 能自动包含下位词，适合提高召回。
2. **自由词**：作者在标题/摘要里最常写的那一种写法（machine learning 而不是 statistical learning）。
3. **全称与缩写**：`16S rRNA` 与 `16S ribosomal RNA`；`ML` 单独检索噪声大，一般与全称同块保留但优先级低。
4. **拼写与词形变体**：behaviour/behavior、tumour/tumor、metagenome/metagenomic（用截词 `metagenom*` 覆盖）。
5. **上下位词**：只在需要高召回时加入（deep learning、random forest、XGBoost 均属机器学习方法）。下位词超过 6~8 个时，改用"宽概念 + 后续人工筛选"。
6. **译法差异**（中译英）："肠道菌群"可译 gut microbiota / gut flora / intestinal microbiota，至少列 2~3 种。

## 4. 受控词获取

```bash
# MeSH 主题词、入口词（同义词）、树号
python scripts/expand_terms.py --mesh "machine learning"
python scripts/expand_terms.py --mesh "gastrointestinal microbiome" --mesh "colorectal neoplasms"

# 只做本地词形变体扩展（离线）
python scripts/expand_terms.py --terms "gut microbiome, 16S rRNA" --offline
```

`expand_terms.py` 输出候选词表（JSON / Markdown），**最终词表由你确认**：脚本给出的 MeSH 入口词可能包含过宽或过窄的术语。

## 5. 命中量校准

检索式写完不要直接开跑，先探命中数：

```bash
python scripts/build_queries.py --plan search_plan.json --probe
```

| 每库命中数 | 判断 | 调整动作 |
| --- | --- | --- |
| 大于 1000 | 过宽 | 加概念块、加字段限定（`[tiab]` / `TITLE_ABS`）、给短语加引号、限年份或文献类型、去掉上位词 |
| 50 至 500 | 合适（初筛） | 直接执行 |
| 10 至 50 | 偏窄 | 去引号、去掉字段限定（让数据库做自动词汇映射）、减少概念块 |
| 小于 10 | 过窄 | 删掉最弱的概念块、加入宽概念、去掉年份限制 |

专题精读（不是系统综述）可以把目标降到每库 20~200 条。

## 6. 输出物

1. **关键词矩阵**：按 `assets/keyword-matrix.template.md` 填写，含中英对照、受控词、排除词、来源与理由。
2. **检索计划**：按 `assets/search_plan.template.json` 填写，`concepts` 字段即概念块列表，直接作为 `build_queries.py` 的输入。
3. **可复现记录**：检索日期、数据库、检索式、各库命中数写入 `strategy.md`（脚本自动生成），后续报告直接引用。
