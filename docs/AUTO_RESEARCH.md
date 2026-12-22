# 自动研究（P0/P1 首版）

**入口：主导航 `自动研究`。** 这是 `AUTO_FACTOR_RESEARCH.md` 方案的第一个可运行切片：

- 确定性自动筛选（Alpha158 候选因子 × 训练窗方向）
- 训练窗生成等权 rank 组合（pair / triple）
- 训练 → 验证 → 锁定留出三段验证与硬闸门
- 留出窗 **Top 多头** 扣费回测；相对等权基准的超额也必须 > 0
- `userData/factor-research/` 持久化研究台账与全量失败记录
- 同一 snapshot + 参数幂等复用（不重复计 trial）
- 无 LLM；LLM 不是这条链路的必要条件

> 它不会自动接券商、不会自动下单，也不会自动把候选晋级到 `因子轮动` / `策略测试` 的候选池。`validated` 只是研究候选，仍需人工复核。

---

## 1. 界面怎么用

1. 点击顶部 **`自动研究`**。第一次打开自动运行默认一轮（约 20 秒；视机器负载而定）。
2. 左侧可调：
   - 候选因子 ID（默认 26 个跨类别 Alpha158 因子；空格/逗号分隔，最多 40 个）
   - 持有周期 `horizon`（1/5/10/20/40）
   - 有效窗口 `window`（120–500 日；默认 240）
   - 多头比例 `topPct`、每次调仓成本 `costBps`
   - 最多组合数、组合种子数
   - 验证 IC 下限、验证 ICIR 下限、留出 IC 下限、截面相关上限
3. 点击 `运行研究轮次`：
   - 相同 snapshot + 参数 → 返回已有轮次，不重复计 trial；
   - 改候选集/参数 → 新轮次；`累计 trial` 继续增长（包含失败候选）。
4. 结果区：
   - 6 个摘要卡：本轮候选、通过闸门、累计 trial、组合种子、验证门槛、留出窗；
   - **时间切分**：训练 / purge / 验证 / purge / 留出，标出每段起止日期和天数；
   - **候选表**：每行显示类型、验证 IC / 验证 ICIR / 留出 IC / 留出扣费超额 / 闸门状态；
   - 点击一行展开：表达式/构成、分段表现、逐项闸门（value/threshold/passed）、留出回测指标；
   - 右侧“研究台账”保存最近 16 轮（界面列出最近 8 个摘要），点击可看历史轮次详情；
   - 底部“口径、防前视与限制”把方法字段原样展示。
5. Esc 或右上角关闭；再次打开会读取台账最新轮，不会自动重算。
6. 若参数改坏了（例如 `trainRatio` 等固定参数不合法，仅能通过 worker/API 传），界面显示工作进程的错误，不覆盖已有台账。

当前默认参数下，这一版对 2026-12-18 的静态仓库给出 **37 个候选、0 个通过闸门**。这不是故障：例如 `CORD20` 通过了统计 IC 闸门，但在留出窗的扣费 Top-20% 多头回测中相对等权基准为 -3.74%，所以被最后一项闸门拒绝。系统如实保留失败原因，而不是为了“选出因子”而降低门槛。

![自动研究：默认一轮，37 个候选、0 个通过闸门](screenshots/auto-research.png)

![自动研究：展开候选，逐项闸门与留出窗回测](screenshots/auto-research-detail.png)

---

## 2. 一轮到底做了什么

### 2.1 时间切分（默认）

默认 `window=240`，`horizon=5`，`trainRatio=0.5`，`validationRatio=0.25`，因此 `purge = horizon + 1 = 6` 个交易日：

| 段 | 日期（当前仓库） | 天数 | 用途 |
|---|---|---:|---|
| 训练 `train` | 2025-12-15 → 2026-06-16 | 120 | 决定单因子方向、训练窗筛选、组合种子 |
| purge 1 | 2026-06-17 → 2026-06-25 | 6 | 丢弃，防止训练标签窗口与验证重叠 |
| 验证 `validation` | 2026-06-26 → 2026-09-09 | 54 | 通过闸门、同批单因子相关性去冗余 |
| purge 2 | 2026-09-10 → 2026-09-17 | 6 | 丢弃，防止验证标签窗口与留出重叠 |
| 留出 `holdout` | 2026-09-18 → 2026-12-10 | 54 | 最终闸门与 Top 多头扣费回测；不参与方向/候选生成 |

- 日期来自当前仓库的有效标签日期（并非自然日）。
- `valid_dates` 取最近 `window` 个有有效持有期标签的日期；日期不足时任务报错，不偷偷缩短留出。
- 标签仍沿用 Alpha158 的 `close[t+2]/close[t+1]−1` 口径（`_hold_label`），没有改成 `close[t+h]/close[t]−1`。
- 单因子方向由**训练窗**的 RankIC 符号决定：训练均值 ≥ 0 用正向，否则反向。因此响应的 `train.icMean` 是“应用方向后的 IC”，不会出现负的 `train.icMean`（除缺失）。
- 研究生成只读训练窗；验证窗参与“是否晋级”的 gate；留出窗仅在最后 gate/回测计算，不反馈回方向学习或组合种子选择。**同一个候选下次在新 snapshot 上再评估时，会按新 snapshot 重新做全部切分。**

### 2.2 候选因子与组合生成

- 默认候选集是 26 个跨类别 Alpha158 因子：
  `KMID, KLEN, KUP, KLOW, ROC5, ROC20, ROC60, RANK20, RSV20, SUMP20, MA20, MA60, BETA20, RSQR20, CORR20, RESI20, STD5, STD20, STD60, VSTD20, WVMA20, CORD20, CNTP20, VMA20, VSUMP20, VWAP0`。
- 用户可以传自己的 `factors` 列表（最多 40 个）；首版默认不是全 158 个扫描，原因是一次 158 因子计算在 300 只样本上约 2 分钟，且 `_factor_vector` 仅保留最近 10 个向量的 LRU。扩大到全目录/分批探索属于后续工作（P2）。
- **单因子候选**：每个候选因子一个候选，带训练窗学得的方向（`direction=±1`）、输入因子、方向、指标。
- **组合**：
  1. 从单因子候选中，只取训练窗预筛通过（`minTrainIc`、`minTrainIcir`）的因子；
  2. 按训练窗 ICIR 降序，遇到与已选种子训练窗截面相关 ≥ `maxCorrelation` 的因子则跳过；最多 `comboSeedCount`（默认 5）个种子；
  3. 种子两两组合（训练窗相关 < `maxCorrelation`），并额外生成一个前三名的 triple；总组合数上限 `maxCombinations`（默认 12）；
  4. 组合分数 = 每个成员按方向调整的截面百分位 rank 的等权平均；单因子方向已经由训练窗决定；
  5. 组合还要通过 `beatsMembers` 检查：验证窗 RankIC 必须 > 该组合中最佳成员的验证窗 RankIC。
- 本轮一个试验 = 一个 single 或一个 combination；`nTrials`/`totalTrials` 统计本轮 **evaluated 的全部候选数（含所有失败）**，跨轮累计。这里还没有 DSR / 多重检验校正后的显著性判定，只有诚实累计 trial。

### 2.3 硬闸门（默认阈值，可改）

每个候选的 `gate.checks` 都带 `value`、`threshold`、`op`、`passed`；全部为真才算 `status="validated"`。

| key | 默认 | 说明 |
|---|---:|---|
| `trainIc` | ≥ 0.01 | 训练窗方向调整后 RankIC 均值 |
| `trainIcir` | ≥ 0.05 | 训练窗 ICIR（mean/std ddof=1，未年化） |
| `validationIc` | ≥ 0.01 | 验证窗 RankIC |
| `validationIcir` | ≥ 0.05 | 验证窗 ICIR |
| `holdoutIc` | ≥ 0.005 | 留出窗 RankIC |
| `coverage` | ≥ 0.5 | 验证窗有效因子值比例（按窗口内全部行） |
| `redundancy` | < 0.8 | 只对通过前面的单因子追加：与已通过单因子的验证窗最大 |截面相关| 必须小于阈值；若与已通过因子重复则记 `related` |
| `beatsMembers` | > 0 | 仅组合：验证窗 RankIC 要高于最佳成员 |
| `holdoutBacktestExcess` | > 0 | 留出窗逐 `horizon` 日调仓、扣 `costBps` 的 Top `topPct` 多头组合，相对同窗同池等权基准的累计超额 |

**留出回测口径**：

- 从留出窗第一天开始，每 `horizon` 个有效交易日调仓（`periods = dates[::horizon]`）；
- 每个调仓日选组合分数最高的 `topPct`（如 Top 20%）股票，等权；
- 用该日 `_hold_label`（实际为下一收盘到持有期末的收益）作为该期收益，减去一次 `costBps` 成本；
- 同一日的其余股票等权平均收益作 benchmark（不扣成本）；
- 输出 `totalReturn`、`benchmarkTotalReturn`、`excessTotalReturn`、`maxDrawdown`、`sharpe`、`winRate`、`informationRatio`、`averageTurnover`、`equityCurve`；
- 留出窗样本较短（默认 54 日 / 约 11 期），所以回测只作闸门证据，不单独当作最终可信收益。

**为什么会有“闸门通过 0 个”**：当前快照的多数因子从训练窗到验证窗出现明显风格反转，且即便有正 IC，Top 多头未能跑赢等权基准。系统停在“无通过候选”并记录拒绝原因，符合“不将就、不自动晋级”。下一步可以调参数/换候选集/换 window，或在有新数据快照后再试；不能为了让结果好看而降低门槛。

### 2.4 单因子/组合返回的主要字段

每个 `candidates[]`：

- `id`, `kind` (`single` | `combination`), `name`, `displayName`, `family`, `source`, `expression`, `direction`, `members[]`
- `train`, `validation`, `holdout`: `{days, icMean, icStd, icir, icWinRate, tStat}`
- `coverage`: `{train, validation, holdout}`（0–1）
- `incrementalValidationIc`, `bestMemberValidationIc`（仅组合）
- `gate`: `{passed, checks[], failed[], failedLabels[], passedChecks, totalChecks}`
- `status`: `validated` | `rejected`
- `holdoutBacktest`: 留出窗 Top 多头回测指标与 `equityCurve`（每次调仓）
- `holdoutBacktest` 中 `sharpe`/`annualizedReturn` 随 `horizon` 年化；样本少，仅供参考。

整轮 `FactorResearchRound` 还包含 `id`, `roundKey`, `createdAt`, `asOf`, `snapshot`, `params`, `split`, `counts`, `decision`, `stopReason`, `leader`, `thresholds`, `method`, `durationMs`, `reused`。

### 2.5 参数清单

| 参数 | 默认 | 范围/说明 |
|---|---:|---|
| `factors` | 上述 26 个 | ≤40 个合法 Alpha158 ID；空则用默认 |
| `horizon` | 5 | 1/5/10/20/40 |
| `window` | 240 | 120–500 个有效交易日 |
| `trainRatio` | 0.5 | 0.30–0.65 |
| `validationRatio` | 0.25 | 0.15–0.35；train+validation ≤0.85 |
| `universeSize` | 300 | 30–1000，固定最新成交额前 N |
| `costBps` | 20 | 0–200，每次调仓的双边成本假设 |
| `topPct` | 0.2 | 0.1/0.2/0.3/0.5 |
| `maxCombinations` | 12 | 0–20 |
| `comboSeedCount` | 5 | 2–8 |
| `minTrainIc` / `minTrainIcir` | 0.01 / 0.05 | 单因子训练窗门槛 |
| `minValidationIc` / `minValidationIcir` | 0.01 / 0.05 | 验证窗门槛 |
| `minHoldoutIc` | 0.005 | 留出 IC 门槛 |
| `minCoverage` | 0.5 | 因子覆盖率（不满足则 fail） |
| `maxCorrelation` | 0.8 | 种子与验证窗相关性去冗余上限 |

`purge = horizon + 1` 是固定推导；界面未单独放 `trainRatio` 等字段，但会从当前 defaults 带进请求。

---

## 3. 台账与幂等

存储位置：`userData/factor-research/`（在 main 的 `factor-cache` 同级的 `factor-research`；不随缓存清理）。

- `ledger.json`：`version: 1`，保存 `roundCount`、`totalTrials`、最近 16 轮的完整 round（含全部候选/失败/回测）。读取失败不会覆盖原文件，而是报“研究台账无法读取”。
- `events.jsonl`：append-only 轮次完成事件（roundId、roundKey、createdAt、dataAsOf、counts、decision、stopReason）。
- `roundKey = sha1(snapshot + sorted(factors) + params)[:20]`；`snapshot` 包含 `asOf`、日线数量、最后日期、QLib 版本。
- 相同 `roundKey` 的再次调用直接返回旧 round 并置 `reused: true`，不增加 trial。要产生新一轮必须换参数/因子集，或等新 snapshot——这是“同一份数据不重复试验”的幂等；当前仓库是 2026-12-18 静态快照，所以没有新数据时不会每天自动生成新证据。
- 界面左侧“研究台账”列出最近 8 轮摘要；可点进历史轮次，也可 `回到最新`。旧轮次仍在 ledger 中（最多 16 轮完整存档）。

---

## 4. Worker / IPC

- worker 方法（`app/worker/tdxview_worker.py`）：
  - `factor_research_state {limit?}` → 台账摘要 + `latest` + `defaults`；
  - `factor_research_round { ...params }` → 执行/复用一轮；
  - `factor_research_round_detail {roundId}` → 历史轮详情。
- 实现文件：`app/worker/research_service.py`（纯确定性，无 LLM、无网络调用，也不读取 `live_*` 实时 overlay；只读 `asOf` 本地快照 + 写研究台账）；复用 `FactorService._sample / _factor_vector / _hold_label`。顶部 `实时行情` 开关不会改变自动研究的输入或 `asOf`。
- main 白名单已加入三方法；`factor_research_round` 超时 300 秒，其余 60 秒。
- 研究台账目录由 worker 根据 `TDXVIEW_CACHE_DIR` 的父目录推导；`cache_dir` 为空时仅内存（测试/直接调用）。

---

## 5. 当前边界（必须和结果一起读）

- **P0/P1 只是第一版**：候选池默认 26 个，不是全 158；没有 GP/模板表达式搜索；没有 LLM 假设；没有跨轮“当前冠军”的边际 IC / 相关性对比；没有 DSR / Newey-West / 多重检验校正后的显著性判定；没有 PBO/CPCV。
- `nTrials` 目前只做诚实累计（本轮全部候选 + 跨轮累计），没有把 trial 次数折算进 IC 显著性。
- 没有新数据触发/调度；没有自动多轮循环；没有自动晋级/退役；没有 UI 执行 `promote`。这些是 P2–P4 的工作。
- 所有已知数据/回测偏差仍在：固定最新成交额前 300 只（幸存者偏差）、未复权、未建模停牌/涨跌停/ST、固定 bp 成本、样本区间有限，且参数/候选池是人选的。
- 当前默认结果 0 个通过，不代表系统没工作：37 个候选及每条失败 check 均留在台账。
- 自动研究不构成投资建议。

---

## 6. 下一步（按优先级）

1. **P2 跨轮/冠军比较**：记录并比较上一轮 validated/champion；新候选加“与冠军的边际 IC、最大相关、扣费后增量”。
2. **P2 统计修正**：用真实收益序列实现 DSR、Newey-West t、多重检验阈值；trial 计数接入。
3. **P2 扩大候选池**：分批扫描全 158 因子，或训练窗内便宜预筛后取 top-N；缓存因子向量避免重复计算。
4. **P3 表达式挖掘**：类型化 AST/GP/模板，LLM 可选假设；所有表达式必须过同一闸门。
5. **P4 持续运行**：新 snapshot 触发、应用内调度幂等、预算/熔断、自动退役（仍需人工开闸）。
