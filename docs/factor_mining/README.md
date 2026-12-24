# 自研因子挖掘：手册、模板与首批假设

这是 [TDXView 自研因子挖掘指导手册](../FACTOR_MINING_MANUAL.md) 的配套目录。它不包含“已验证因子”，只提供可以照着执行的研究工件。

| 文件 | 用途 |
|---|---|
| [因子挖掘指导手册](../FACTOR_MINING_MANUAL.md) | 方法论、项目能力边界、SOP、G0–G5 闸门、信号契约、红线 |
| [因子卡模板](FACTOR_CARD_TEMPLATE.md) | 一个假设在跑数据之前必须先写清楚的字段 |
| [实验记录模板](EXPERIMENT_RECORD_TEMPLATE.md) | 批次预注册、结果、多重检验、留出窗与人工决定的留痕 |
| [信号卡模板](SIGNAL_CARD_TEMPLATE.md) | 研究信号对外展示时必须带的字段与警告 |
| [首批候选假设](FIRST_BATCH_HYPOTHESES.md) | 5 条待验证的量价假设；状态全部是 `idea`，**没有任何有效性结论** |
| [M1 验收记录](M1_ACCEPTANCE.md) | 数据口径、自研因子接入、测试结果、残余缺口与烟测污染事件 |
| [P2 严格研究批次（第一切片）](P2_STRICT_RESEARCH.md) | screen → freeze → reveal、快照级一次性留出、append-only 证据链；UI/统计检验待续 |

## 怎么开始

1. 先读手册第 0、2、3 节，确认当前快照和数据边界。
2. 复制 [因子卡模板](FACTOR_CARD_TEMPLATE.md) 到自己的工作区，**不要直接改写模板**。
3. 为一条假设新建 `FACTOR-...` 卡；开跑前，在 [实验记录模板](EXPERIMENT_RECORD_TEMPLATE.md) 里写预注册。
4. 只做 G0a（实现验收）和训练/验证预筛；不要在同一个快照上反复查看留出窗。
5. 所有试验（包括失败和撤回）计入实验记录；状态变更按手册第 5 节。

模板中的 `<...>` 是待填字段，不应原样进入结果记录。
