# 自动研究

**入口：主导航 `自动研究`。** 这是 TDXView 内置的一套确定性因子研究流程，不需要 LLM，也不依赖任何外部服务：

- 在训练窗学习 Alpha158 候选因子的方向；
- 用训练窗生成等权 rank 组合（pair / triple）；
- 按「训练 → 验证 → 锁定留出」三段验证并逐项过闸门；
- 在留出窗做扣费 Top 多头回测，相对等权基准的超额也必须为正；
- 把全部候选、失败原因、指标与 trial 写入研究台账；
- 同一 snapshot + 参数幂等复用，不重复计 trial。

> 自动研究不会连接券商、不会下单，也不会自动把候选晋级到 `因子轮动` / `策略测试` 的候选池；`validated` 只是研究候选，仍需人工复核。

## 1. 界面怎么用

1. 点击顶部 **`自动研究`**。首次打开自动跑一轮默认研究（`rd_hfq_pit_amount_v1` 口径下本机约 170 秒，视机器负载而定；同一快照+参数后续复用台账）。
2. 左侧可调：候选因子 ID（默认 26 个跨类别 Alpha158 因子；空格 / 逗号分隔，最多 40 个）、持有周期 `horizon`、有效窗口 `window`、多头比例 `topPct`、成本 `costBps`、最多组合数、组合种子数与各项闸门阈值。
3. 点击 **`运行研究轮次`**：相同 snapshot + 参数返回已有轮次，不重复计 trial；改候选集或参数才会开启新一轮，`累计 trial` 继续增长（包含失败候选）。
4. 结果区展示：
   - 6 个摘要卡：本轮候选、通过闸门、累计 trial、组合种子、验证门槛、留出窗；
   - 时间切分：训练 / purge / 验证 / purge / 留出，标出每段起止日期与天数；
   - 候选表：类型、验证 IC / 验证 ICIR / 留出 IC / 留出扣费超额 / 闸门状态；
   - 点击候选可展开表达式与构成、分段表现、逐项闸门（value / threshold / passed）与留出回测；
   - 右侧「研究台账」列出最近轮次摘要，点击可回看历史轮次详情。
5. 再次打开会读取台账最新轮，不自动重算。`Esc` 或右上角关闭面板。

默认参数下，以 `rd_hfq_pit_amount_v1`（历史 PIT 成交额样本池 + HFQ）重跑 `2026-12-18` 静态仓库：**37 个候选、7 个通过自动闸门（5 个单因子 + 2 个组合）**。这只是内置自动闸门通过，不是人工验收，更不是可交易信号；该快照的留出窗已被这次自动轮次查看，不能再作为独立留出。所有失败项与原因仍留在台账里。

![自动研究：旧口径截图（37 个候选、0 个通过闸门）；当前自动闸门结果见正文](screenshots/auto-research.png)

![自动研究：展开候选，逐项闸门与留出窗回测](screenshots/auto-research-detail.png)

## 2. 一轮研究做了什么

### 2.1 时间切分

默认 `window=240`、`horizon=5`、`trainRatio=0.5`、`validationRatio=0.25`，`purge = horizon + 1 = 6` 个交易日：

| 段 | 当前快照下的日期 | 天数 | 用途 |
|---|---|---:|---|
| 训练 `train` | 2025-12-15 → 2026-06-16 | 120 | 决定单因子方向、训练窗筛选、组合种子 |
| purge 1 | 2026-06-17 → 2026-06-25 | 6 | 丢弃，防止训练标签窗口与验证重叠 |
| 验证 `validation` | 2026-06-26 → 2026-09-09 | 54 | 通过闸门、同批单因子相关性去冗余 |
| purge 2 | 2026-09-10 → 2026-09-17 | 6 | 丢弃，防止验证标签窗口与留出重叠 |
| 留出 `holdout` | 2026-09-18 → 2026-12-10 | 54 | 最终闸门与 Top 多头扣费回测；不参与方向 / 候选生成 |

- 日期来自当前仓库的有效标签日期，不是自然日。`valid_dates` 取最近 `window` 个有有效持有期标签的日期；日期不足时任务报错，不会偷偷缩短留出。
- 标签沿用 Alpha158 的日频口径 `close[t+2] / close[t+1] − 1`（`_hold_label`）。
- 单因子方向由**训练窗**的 RankIC 符号决定：训练均值 ≥ 0 为正向，否则反向。响应中的 `train.icMean` 是「应用方向后」的 IC。
- 研究生成只读训练窗；验证窗只参与是否晋级的 gate；留出窗只在最终 gate / 回测计算，不反馈回方向学习或组合种子选择。

### 2.2 候选因子与组合生成

- 默认候选集是 26 个跨类别 Alpha158 因子：`KMID, KLEN, KUP, KLOW, ROC5, ROC20, ROC60, RANK20, RSV20, SUMP20, MA20, MA60, BETA20, RSQR20, CORR20, RESI20, STD5, STD20, STD60, VSTD20, WVMA20, CORD20, CNTP20, VMA20, VSUMP20, VWAP0`。
- 也可以传自己的 `factors` 列表（最多 40 个）：Alpha158 用裸 ID，自研因子用完整 `OF_...@version`（需先在自研因子注册表登记）。
- **单因子候选**：每个候选因子一个候选，带训练窗学得的方向（`direction=±1`）。
- **组合**：
  1. 从单因子候选中只取训练窗预筛通过（`minTrainIc`、`minTrainIcir`）的因子；
  2. 按训练窗 ICIR 降序选种子，遇到与已选种子训练窗截面相关性 ≥ `maxCorrelation` 的因子则跳过；最多 `comboSeedCount`（默认 5）个种子；
  3. 种子两两组合（训练窗相关 < `maxCorrelation`），并额外生成前三名的 triple；总组合数上限 `maxCombinations`（默认 12）；
  4. 组合分数 = 每个成员按方向调整的截面百分位 rank 的等权平均；
  5. 组合还要通过 `beatsMembers`：验证窗 RankIC 必须高于该组合中最佳成员的验证窗 RankIC。
- 一个试验 = 一个 single 或一个 combination；`nTrials` / `totalTrials` 统计本轮全部 evaluated 候选（含失败），跨轮累计。

### 2.3 硬闸门

每个候选的 `gate.checks` 都带 `value`、`threshold`、`op`、`passed`；全部为真才算 `status="validated"`。默认阈值：

| key | 默认 | 说明 |
|---|---:|---|
| `trainIc` | ≥ 0.01 | 训练窗方向调整后 RankIC 均值 |
| `trainIcir` | ≥ 0.05 | 训练窗 ICIR（mean / std，ddof=1，未年化） |
| `validationIc` | ≥ 0.01 | 验证窗 RankIC |
| `validationIcir` | ≥ 0.05 | 验证窗 ICIR |
| `holdoutIc` | ≥ 0.005 | 留出窗 RankIC |
| `coverage` | ≥ 0.5 | 验证窗有效因子值比例 |
| `redundancy` | < 0.8 | 与已通过单因子的验证窗最大截面相关绝对值；重复则记 `related` |
| `beatsMembers` | > 0 | 仅组合：验证窗 RankIC 要高于最佳成员 |
| `holdoutBacktestExcess` | > 0 | 留出窗逐 horizon 调仓、扣费 Top 多头组合相对等权基准的累计超额 |

### 2.4 留出回测

- 从留出窗第一天开始，每 `horizon` 个有效交易日调仓（`periods = dates[::horizon]`）；
- 每个调仓日选组合分数最高的 `topPct`（如 Top 20%）股票，等权；
- 用该日 `_hold_label` 作为该期收益，减去一次 `costBps` 成本；
- 同一日其余股票等权平均收益作为 benchmark（不扣成本）；
- 输出 `totalReturn`、`benchmarkTotalReturn`、`excessTotalReturn`、`maxDrawdown`、`sharpe`、`winRate`、`informationRatio`、`averageTurnover`、`equityCurve`；
- 留出窗样本较短（默认 54 个有效日 / 约 11 期），回测只作为闸门证据，不单独当作最终可信收益。

### 2.5 主要参数与返回字段

| 参数 | 默认 | 范围 / 说明 |
|---|---:|---|
| `factors` | 上述 26 个 | ≤ 40 个合法 Alpha158 ID 或自研 `OF_...@version`；空则用默认 |
| `horizon` | 5 | 1 / 5 / 10 / 20 / 40 个交易日 |
| `window` | 240 | 120–500 个有效交易日 |
| `trainRatio` | 0.5 | 0.30–0.65 |
| `validationRatio` | 0.25 | 0.15–0.35；train + validation ≤ 0.85 |
| `universeSize` | 300 | 30–1000，每日成交额前 N（历史 PIT 动态样本池） |
| `costBps` | 20 | 0–200，每次调仓的双边成本假设 |
| `topPct` | 0.2 | 0.1 / 0.2 / 0.3 / 0.5 |
| `maxCombinations` | 12 | 0–20 |
| `comboSeedCount` | 5 | 2–8 |
| `minTrainIc` / `minTrainIcir` | 0.01 / 0.05 | 单因子训练窗门槛 |
| `minValidationIc` / `minValidationIcir` | 0.01 / 0.05 | 验证窗门槛 |
| `minHoldoutIc` | 0.005 | 留出 IC 门槛 |
| `minCoverage` | 0.5 | 因子覆盖率 |
| `maxCorrelation` | 0.8 | 种子与验证窗相关性去冗余上限 |

每个 `candidates[]` 包含 `id`、`kind`（`single` | `combination`）、`name`、`expression`、`direction`、`members[]`、`train` / `validation` / `holdout` 的分段统计、`coverage`、`gate`、`status`、`holdoutBacktest` 等。整轮 `FactorResearchRound` 还包含 `id`、`roundKey`、`createdAt`、`asOf`、`snapshot`、`params`、`split`、`counts`、`decision`、`stopReason`、`leader`、`thresholds`、`method`、`durationMs`、`reused`。

## 3. 台账与幂等

存储位置：`userData/factor-research/`（与 `factor-cache` 同级，不随缓存清理）。

- `ledger.json`：保存 `roundCount`、`totalTrials` 与最近 16 轮的完整 round（含全部候选、失败记录与回测）。读取失败时不会覆盖原文件，而是报错「研究台账无法读取」。
- `events.jsonl`：append-only 的轮次完成事件（roundId、roundKey、createdAt、dataAsOf、counts、decision、stopReason）。
- `roundKey = sha1(snapshot + sorted(factors) + params)[:20]`；`snapshot` 包含 `asOf`、日线数量、最后日期与 Qlib 版本。
- 相同 `roundKey` 的再次调用直接返回旧 round 并置 `reused: true`，不增加 trial。换参数 / 因子集或等新 snapshot 才会产生新一轮——同一份数据不重复试验。
- 界面左侧「研究台账」列出最近 8 轮摘要，可点进历史轮次或「回到最新」；旧轮次最多保留 16 轮完整存档。

## 4. Worker 接口

| 方法 | 作用 |
|---|---|
| `factor_research_state {limit?}` | 台账摘要 + `latest` + `defaults` |
| `factor_research_round { ...params }` | 执行 / 复用一轮自动研究 |
| `factor_research_round_detail {roundId}` | 读取历史轮次详情 |

实现位于 `app/worker/research_service.py`：纯确定性、无 LLM、无网络调用，也不读取 `live_*` 实时 overlay；只读 `asOf` 本地快照并写研究台账。`factor_research_round` 超时为 600 秒。顶部「实时行情」开关不会改变自动研究的输入或 `asOf`。

## 5. 方法与限制

- 默认候选池是 26 个跨类别因子，不是全量 158 个扫描；用户可指定最多 40 个。当前不包含 GP / 模板表达式挖掘、LLM 假设生成、跨轮冠军的边际 IC 比较，也未实现 DSR / Newey-West / 多重检验校正显著性、PBO / CPCV。
- `nTrials` 只是诚实累计（本轮全部候选 + 跨轮累计），没有把 trial 次数折算进 IC 显著性。
- 没有自动调度、新数据触发、自动多轮循环、自动晋级 / 退役；`validated` 不会自动进入轮动或策略池。
- 因子研究已改用每日成交额前 N 的交易历史 PIT 动态样本池与后复权 HFQ 价格；但仓库仅含当前上市标的（退市缺失），仍未建模停牌 / 涨跌停 / ST、行业/市值控制、固定 bp 成本、样本区间有限，候选与参数由人选。`snapshot` 现在带 `dataVersion=rd_hfq_pit_amount_v1`，旧未复权/固定池缓存与台账轮次不会复用。
- 默认快照的自动闸门通过项与全部失败项都留在台账里；`validated` 不等于人工验收，也不构成投资建议。
