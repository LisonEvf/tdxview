# 自动因子研究循环：结合 Kagent 与 factorAgent 的设计

> **状态：P0/P1 首版已实现（2026-12-22）。** 实际入口、参数、闸门、台账与当前结果见 [AUTO_RESEARCH.md](AUTO_RESEARCH.md)；本文余下部分保留为总体蓝图与 P2–P4（跨轮冠军比较、统计修正、表达式挖掘、持续调度）的设计。当前 TDXView 已有：158 个 Qlib Alpha158 因子、因子评价、单因子回测、16 因子滚动 IC/ICIR 错位轮动、自动研究的确定性首版、可选 LLM Agent（8 个本地只读工具）。这份文档回答：怎样把这些能力继续升级成一个**会持续选出、组合、挖掘并验证因子**的研究系统。

## 0. 一句话结论

不要再做一个“能聊天的因子搜索框”。应当做一个**事件驱动、带持久化研究台账和硬性验证闸门的状态机**：

```text
新数据/快照 或 手动唤醒
  → 读历史研究台账
  → 提出候选（筛选已有因子 / 组合 / 新表达式）
  → 低成本筛选
  → 样本外验证
  → 组合与增量评估
  → 反思、写台账、更新下一轮策略
  → 人工晋级 → 持续监控/退役
```

其中：**LLM 只负责提出可执行的假设和解释结果；数字、资格判定、去重、扣费回测、晋级闸门全部由确定性代码负责。** 没有 LLM 也要能完整运行。

---

## 1. 两个参考项目真正值得借的东西

### 1.1 Kagent：借“运行骨架”，不借预测结论

Kagent 的强项不是“会分析的 LLM”，而是把分析放进了可重复的运行时：

| Kagent 机制 | 位置 | 迁移到因子研究 |
|---|---|---|
| **时间驱动而非提问驱动** | `kagent/runtime/scheduler.py` 的 `TradeScheduler`、`JobSpec` | 新数据快照到达后自动开一轮；不依赖用户先提问 |
| **显式状态机** | `kagent/agents/orchestrator.py` 的 `AFTER_HOURS → PLAN_READY → … → CLOSE`，含条件分支和 `RISK_HALT` | `WAKE → PROPOSE → SCREEN → VALIDATE → COMBINE → REFLECT → GATE → ARCHIVE → MONITOR`，明确 `deepen / explore / pivot / stop / retire` 边 |
| **暂停与续跑** | `run_day_checkpointed`、checkpointer/thread_id、`interrupt()` | 一轮研究可以断点恢复；失败不丢进度；重跑不重复计 trials |
| **幂等 job** | 调度器按 `{idempotency_key}:{date}` 记账，`job_runs` 落库 | 同一个 `as_of + 配置哈希` 不重复跑；手动“再跑”要另起 round id |
| **契约化状态** | `agents/state.py`：每个键必须显式声明；`contracts/*` 是 Pydantic 契约 | `Candidate / Experiment / GateResult / ResearchRound` 都存结构化的记录，不存聊天文本 |
| **可证伪的 claim 与验证徽章** | `contracts/review.py` 的 `verify_points`、`falsify_conditions`；`contracts/verification.py` 规定徽章只能由验证段写入 | 因子/组合在晋级时记录「下个窗口预期 IC 为正 / ICIR 不低于阈值 / 若失效则退役」；到期按冻结的规则核对 |
| **预算与上限** | `recursion_limit=50`、`cost_used`、预算字段 | 每轮最多试 N 个候选、最多 `K` 次 LLM 调用、最多 `R` 次重规划；超限停在安全点并写原因 |
| **规则决定结构，LLM 只解释** | README / 架构说明 | 资格和回测不看 LLM 自述；LLM 失败自动退回规则规划 |
| **人工点 + 留痕** | `_ask_human` / `HumanDecision`，写操作门槛 | 自动**评估**可以无人值守；晋级到实际轮动/策略池需要人工确认 |

**不直接搬的**：LangGraph、APScheduler、内外部服务依赖。TDXView 是 Electron + python stdio worker，自己写一个小的、显式的状态表和持久化节点即可；复杂度主要不在框架，而在状态契约、评分和闸门。

### 1.2 factorAgent：借“研究记忆”和“过拟合治理”

factorAgent 已经踩过并写下答案的坑，更值得照抄：

1. **研究台账，不是聊天历史**（`fa/agent/research_memory.py`、`loop.py`）：长期目标、假设、方向战绩、失败归因。每轮结束供下一轮 `StrategyRouter` 决定 `deepen / explore / pivot / stop`，例如“某方向试了 N 条仍无通过 → 判为证伪”。
2. **多重检验必须诚实计数**：`n_trials` 包含失败、调参与换 seed；DSR（Deflated Sharpe）把尝试次数换算进显著性，避免“从 1000 个噪声里挑最好的那个”。（方法论 §13）
3. **样本外留白 + Purged/Embargo 交叉验证**：不能只用最近窗口的 IC 排名。时间序列切分要挖掉标签窗口重叠的样本；最终 holdout 不参与下一轮决策。（方法论 §13.3–13.4）
4. **去重是数值级，不是表达式字符串级**：候选不仅与库内表达式去重，还与库内因子做截面相关检查（库内阈值约 0.70，本批约 0.85）；只保留真正独立的新信息。（§14）
5. **增量挖掘以“没解释掉的收益”为目标**：第二轮把当前库内因子对收益回归后的残差作为目标，挖的是边际 alpha，不是重复发现同一个动量。（§6.3、持续挖掘手册）
6. **生命周期**：候选 → 验证 → 归档 → 滚动重评估 → 退役。新入库不永久有效；滚动 IC 衰减触发退出；保留少量头部因子免于一次回撤误杀。（§15、`fa/library/store.py`）
7. **LLM 可选、失败降级、全链路 Trace**：没有 API Key 时走确定性模板/规则，同 seed 可复现；LLM 提议要经过表达式归一化、静态校验与自修复，之后仍必须过同一套回测闸门。
8. **手动开关**：挖矿/回测自动开，归档、退役、写库默认关；`pause` 是总闸。

**不要照抄的部分**：factorAgent 的“一刀切通过 10 项就 A 级”只适合作为初始门槛的参考值。TDXView 的样本池、持有期、收益标签和窗口与它不同，门槛必须在当前数据上重新校准，并在验证集而不是留出集上确定。

---

## 2. TDXView 现状与缺口

| 现在已有 | 还缺什么 |
|---|---|
| 158 个 Alpha158 因子、`factor_detail`（RankIC/ICIR/五分组/截面）、`backtest`、`factor_rotation`（滚动 IC/ICIR + signalLag≥2） | 没有“试过哪些、为什么失败、下次该试什么”的研究记忆 |
| 8 个只读 Agent 工具 + LLM 配置（多 provider、模型发现/切换） | Agent 只能回答用户主动提问，没有自主循环/计划/反思 |
| 固定 300 只样本、日线未复权、含方法的回测 | 没有样本外/留出集、试验次数、DSR、换手、衰减、生命周期 |
| `qlib_expression` 可做单标的 Qlib 表达式 | 没有面板级表达式挖掘、语义类型系统/新颖性/子代血缘 |
| 因子目录是固定 158 个 | 没有因子组合、正交化/边际增量 IC、组合权重与再平衡设计 |
| 数据为截至 2026-12-18 的静态快照 | 没有新数据到达的自动触发；没有调度器 |

**关键判断**：已有的滚动 IC/ICIR 轮动是“给定 16 个候选后如何动态选”，只是研究循环的最后一段；自动研究系统要补的是**候选生成、验证、记忆、组合**四段。

---

## 3. 推荐的目标架构

```
            数据到达 / 手动“开始研究” / 每周复核
                           │
              ┌────────────▼─────────────┐
              │  Research Controller      │  持久化状态机、预算、幂等
              │  phase / round / budget   │
              └────────────┬─────────────┘
                           │
   ┌───────────────────────┼─────────────────────────────┐
   ▼                       ▼                             ▼
[1] LOAD_LEDGER       [2] PROPOSE                  [3] SCREEN
读上一轮教训           已有因子扫描/组合候选/          便宜且明确无效的
读冻结的 holdout      带类型的新表达式               直接淘汰
   │                       │                             │
   └───────────────────────┴──────────────┬──────────────┘
                                           ▼
      [4] VALIDATE  ── 训练/验证切分 + Purged/Embargo ── 资格闸门
                                           │ 不合格 → REJECT 写原因
                                           ▼
      [5] COMBINE ── 与现有库/冠军组合做相关去冗余 & 边际 IC
                                           │ 无边际 → REJECT
                                           ▼
      [6] BACKTEST ── 扣费、换手、Top 组合、基准、压力参数
                                           ▼
      [7] REFLECT ── 归因失败/成功，更新方向战绩、下一轮策略
                                           ▼
      [8] GATE ── 全部硬条件；候选只进入 validated，不直接上线
                                           ▼ (人工确认)
      [9] ARCHIVE / SHADOW → MONITOR → RETIRE
```

### 3.1 最小状态机（不需要先上 LangGraph）

`phase` 是显式字符串，每条边有 guard；`max_rounds`、`max_candidates`、`max_llm_calls`、`max_seconds` 是硬上限。`REFLECT` 可以打回 `PROPOSE` 或 `SCREEN`，但带 `replan_count`；到上限或连续零产出进 `STOP` 并写明原因。

| phase | 输入 | 产出 | 失败/退出 |
|---|---|---|---|
| `WAKE` | snapshot id、trigger、上次 state | round_id、预算、锁定的 splits | 数据不匹配 → `FAILED` |
| `LOAD_LEDGER` | 台账、已试表达式/相关矩阵 | 范围、候选禁区、策略路由建议 | 台账不可读 → 降级新建，不静默覆盖 |
| `PROPOSE` | 目标、方向战绩、已有因子、当前冠军 | `Candidate[]` + provenance | 无候选 → `REFLECT`/`STOP` |
| `SCREEN` | 训练窗内的低成本指标 | 缩小后的候选集 | 全灭 → `REFLECT` 调策略 |
| `VALIDATE` | 验证窗 + 闸门 | 通过/拒绝及逐项原因 | 任一项硬失败 → 拒绝；可重试但计 trial |
| `COMBINE` | 通过候选 + 库内/冠军因子 | 组合成员、权重、边际 IC、相关矩阵 | 无增量 → 拒绝 |
| `BACKTEST` | 冻结的规则 | 净值、成本、回撤、换手、基准 | 失败不阻断整轮 |
| `REFLECT` | 本轮全部结果 | 教训、方向评分更新、下轮 action | `replan_count` 达上限 → `STOP` |
| `GATE` | 硬条件 | `validated / rejected` 徽章 + 证据 | 只有 `validated` 可申请晋级 |
| `ARCHIVE` | 人工确认（写操作门） | 版本化注册表 append | 未确认 → 留候选，不写“active” |
| `MONITOR` | 未来窗口 | 滚动验证、预警、`retire` 建议 | 失效 → 建议退役，不删除旧证据 |

### 3.2 持久化：两类数据，不要混在一起

**A. Append-only 事件日志** `research_events.jsonl`（一行一个事件，可重放）：

- `round_started / candidate_proposed / trial_run / gate_result / candidate_accepted / candidate_rejected / human_promoted / monitor_result / retired`
- 事件里带 `round_id`, `snapshot_id`（as_of + 数据哈希）, `ts`, `actor`（规则/LLM/人）, `rationale`, `evidence_ref`.
- 不覆盖旧结论；改结论只能追加新事件。

**B. 当前投影（可重建）** `research_state.json`：

```
Round { id, dataAsOf, snapshotHash, trigger, status, budgets, splitId, decision, summary }
Candidate {
  id, signature, source, family, expression, parameters, direction, horizon,
  parentIds, nTrialsAtEvaluation, lineage,
  splits: { train:{...}, validation:{...}, holdout:{...} },   // holdout 只读
  diagnostics: { coverage, turnover, maxCorrelation, ... },
  gate: { passed, failedChecks[], score, grade },
  status: candidate | validated | rejected | archived | retired
}
Combination { id, members[], weights, method, weightsAreShrunk,
             validationMetrics, marginalIc, maxCorrelation, turnover, costs }
Lesson { direction, attempts, passRate, bestValIc, verdict, note }
```

- 位置建议：`userData/factor-research/`（不是随缓存清理掉的 `factor-cache`）；截图/报告/大矩阵可以另放 `runs/<round_id>/`。
- 所有对象带 **snapshot/asOf**：不能把不同日期的结果拼成一条曲线。静态仓库里，重复运行同快照只做重放/监控，不冒充“新证据”。

### 3.3 触发与幂等（Kagent 式）

- **首选触发**：新 `as_of`/数据哈希到达（流水线写完后）。`userData` 里已有仓库时，只有检测到 snapshot hash 变化才开新研究轮。
- **可选触发**：手动“开始自动研究”/“每周复核”、新因子表达式草稿提交。
- **不依赖用户打开窗口才运行？** 第一版建议：**只做应用内、可断点续跑的调度**；应用关闭不运行。要做真正离线常驻再引入独立服务，但当前仓库是静态的，频繁定时没有意义。
- 幂等键：`snapshotHash + gateConfigHash + splitHash`；同一键重复触发直接返回上一轮，手动重跑要显式新建 round 并计入试验次数。

---

## 4. “筛选 → 组合 → 挖掘”的具体路线

建议分成四档，风险与收益逐级增加，不要一步跳到“LLM 自动写公式然后直接上线”。

### L0 自动筛选（最容易，先做）

- 候选空间：158 个 Alpha158 × 方向（+1/-1）× 持有周期（1/5/10/20）× 窗口稳健性。
- 方向必须从**训练窗**确定，不在全样本上挑“正/反”；
- 用 `factor_detail` 的训练窗 IC/ICIR/覆盖率/分组单调性做粗筛；验证窗做最终资格，不把两个窗口混成一个数。
- 自动选出的不是“最高 IC 的因子”，而是**通过硬闸门且边际相关低**的一组因子。

### L1 自动组合（TDXView 眼下性价比最高）

针对已有 158 个因子，做**带约束的组合搜索**，不是任意权重优化：

1. 同一交易日先把每个因子做截面百分位/去极值，缺失按规则处理。
2. 候选组合先从“等权 rank 合成”开始（强基准）；再考虑 **滚动 ICIR 权重 × 收缩**（如向等权收缩），权重只用截止日期前的数据。
3. 逐步加入因子的策略：每次加入最大化验证窗的**边际 IC/ICIR**，约束与已有成员的平均 |截面相关| ≤ 阈值（例如 0.7/0.8，先校准），成员数有上限。
4. 记录组合的成员、权重时间对齐、再平衡频率和换手。组合不能只报回测最好的一组；**必须与等权基准、当前冠军比较**，并重复评估参数扰动下的稳定性。
5. 不直接对原始值线性求和：rank 后等权/ICIR 加权通常更稳。权重不能手改历史。
6. 淘汰规则：若加入新因子后验证窗边际 IC 不显著、与现有因子相关过高、或换手/成本吃掉收益 → 仅登记为“已试，拒绝”，并写原因。

一个 `Combination` 的决策应包含：`members`, `weights`, `selectionCutoff`, `validationIсMean`, `marginalIc`, `maxCorrelation`, `turnover`, `costBps`, `beatsEqualWeight`, `nTrials`。**“是不是有效” = 相对于现有冠军有样本外增量，并且扣费后仍成立**。

### L2 增量 / 残差挖掘

- 目标从“预测未来收益”改为 **当前冠军组合回归后的残差**：`e_t = label_t − β·championScore_t`；
- 在新候选上评估与残差的 RankIC（incremental IC），只有通过增量闸门才入选；
- 这样避免库内 30 个同质因子把同一份动量重复算很多次；
- 记录 `residualR2` / 当前库解释度；如果解释度已经很高，应该报告“无新增 alpha”，而不是硬凑一个因子。

### L3 表达式/结构挖掘（真正“挖掘”）

- **不执行任意 Python**。沿用/扩展 `qlib_expression` 的 AST：白名单算子、字段单位/量纲、窗口、禁止未来 `Ref`；表达式先静态校验再算。
- 搜索路线：
  1. 经济逻辑模板（动量/反转/波动/流动性/量价相关/高阶矩…）——可解释、低搜索空间；
  2. 类型化遗传规划/变异：交叉、变异、子树剪枝；带复杂度惩罚与新颖性评分，防膨胀；同 seed 可复现；
  3. LLM 假设（可选）：LLM 输出“假设 + 表达式 + 经济解释 + 证伪条件”，经 `expr_normalize → AST 校验 → 面板计算 → 同一闸门`。LLM 不参与数值评分，不直接写库。
- 每个候选都要带 `parentIds`、`generation`、`operator/field`、表达式哈希、来源（模板/GP/LLM）；相同语义（数值截面相关高）仍然去重。
- 拟合/搜索只能看训练窗；验证窗用于本批选择；**最终 holdout 只能当“最终验货”，不能每次失败后换公式再看它**。如果自动循环反复利用 holdout，它就不再是 holdout。

### 分阶段先后

| 阶段 | 范围 | 为什么先做 |
|---|---|---|
| P0 | 台账 + 数据切分 + 通用评估闸门 + 确定性筛选 | 没有可信的验证层，挖得越多越危险 |
| P1 | L1 组合搜索 + 与冠军比较 + 扣费回测 | 现有 158 因子已足够，先提升“选择/组合” |
| P2 | L2 残差增量挖掘 + 退役监控 | 让循环有增量方向与生命周期 |
| P3 | L3 模板/GP/LLM 表达式挖掘 | 搜索空间扩大后更需要预算与过拟合治理 |
| P4 | 应用内自动循环、断点续跑、人工晋级 | 最后才放开“持续” |

---

## 5. 验证闸门（核心，不要省）

参考 factorAgent 的检查项，但门槛要在 TDXView 数据上重新校准：

| 维度 | 建议要求（起点，非定论） | 防什么 |
|---|---|---|
| IC | 验证窗 RankIC 均值 > 0，方向与训练一致；可先参考 \|IC\| ≥ 0.02 | 没预测力/方向反了 |
| IC 稳定性 | ICIR（均值/标准差，未年化）≥ 0.25；IC > 0 比例 ≥ 52% | 少数极端值撑起均值 |
| 显著性 | Newey-West/自相关修正 t 检验 p ≤ 0.05 | 串行相关导致虚假显著 |
| 样本外 | 留出窗 IC > 0 且至少 ≥0.01（按验证校准）；与验证方向一致 | 过拟合训练窗 |
| 成本 | 扣 `costBps` 后多空/多头组合夏普或超额 > 基准；换手有上限 | 换手吃掉收益 |
| 覆盖 | 有效截面覆盖率 ≥ 50% | 大量缺失/无法交易 |
| 冗余 | 与已选/库内因子最大 \|截面相关\| 低于阈值（如 0.7）；新组合的边际 IC 通过 | 同质因子换皮 |
| 多重检验 | 记录 **全部 `nTrials`**（失败、调参、换 seed 都算）；DSR 达阈值（如 ≥ 0.95）或 BH/White 类校正 | “试多了挑最好”的过拟合 |
| 稳健性 | 相邻窗口/参数（如 19/20/21 日）仍成立；分子区间方向不反转 | 单一参数巧合 |
| 可交易性 | 与现有未复权/固定 300 池假设一致；未来接入 T+1/涨跌停/停牌过滤时同步收紧 | 不可成交的纸面收益 |

**实现要点**：

1. **Split**：训练/验证/最终留出按**日期**切，不是随机 KFold。按标签持有期做 purge 和 embargo（例如 holdout 前留出 `horizon + signal_lag` 天）；每次评估输出 `trainRange / validationRange / holdoutRange`。当前 `factor_rotation` 的 `cutoff = dt − signalLag (≥2)` 不变，研究搜索也必须调用同一口径。
2. **Final holdout 锁定**：`holdout` 的数值只在 `GATE` 阶段读取，**不进入 PROPOSE/策略路由/反思输入**；若一定要反复看它，就把它降级为普通验证集，再另取新的最终留出集。
3. **试验次数**：`trial_run` 事件每次新建候选/参数组合都 +1；`nTrials` 是候选档案的一部分；人工“再跑一次”也算。失败不等于没试过。
4. **晋级策略**：
   - `candidate`：入库前候选，禁用于实盘/轮动；
   - `validated`：全部硬条件通过，但仍只是研究候选；
   - `active`：仅人工把某个 `validated` 版本推进到 `因子轮动`/`策略测试` 的候选池；
   - `retired`：滚动窗口连续不达标（如最近 60 日 \|IC\| < 0.005）且有保护规则（头部 K 个可豁免本轮）。
   任何状态都只追加事件，不删历史。
5. **记录所有实验**：用 `nTrials`、`DSR`、参数扰动、以及 `max zero rounds`。如果连续 N 轮没有通过闸门，进入 `STOP` 并留下 `stopReason`，而不是无限挖。
6. **不要用胜率/回测 Sharpe 单独决策**：市场状态、成本、样本量都会影响它；所有指标必须同窗、同方向、同交易假设，并展示对照基准。

---

## 6. 自动研究与 LLM 的职责边界

| 角色 | 允许 | 不允许 |
|---|---|---|
| Research Controller（确定性） | 调度相位、预算、切分、提交候选、跑闸门、写台账 | 用“LLM 判断”替代数值闸门 |
| LLM（可选） | 按经济逻辑提出假设/表达式；失败归因的解释；生成实验计划；对结果做中文总结 | 编造 IC；修改评估指标；绕过闸门直接 `active`；直接调外部数据 |
| 人工 | 确认晋级/退役、冻结 holdout、批准新搜索方向 | 每次试错都手工操作，丧失自动化价值 |
| Holdout 验证器（确定性，写保护） | 在 GATE 一次性评估并给出徽章 | 被规划/反思反复读取后当作训练信号 |

LLM 调用需要：保存系统提示摘要、输入上下文摘要、模型、token、耗时、原始输出（密钥永不落盘日志）；失败/JSON 解析失败/超时 → 走规则规划；单轮 token 与调用次数上限。没有 LLM API Key 时，模板/规则引擎和 GP 仍可运行。

**可证伪的“研究卡”**：每轮通过验证的候选写一条，例如：

```json
{
  "claim": "ROC20 与 MA20 的等权 rank 组合在下一窗口仍有正 IC",
  "falsifyConditions": ["验证窗 RankIC <= 0", "相对等权基准的扣费超额 <= 0"],
  "verifyAfterTradingDays": 20,
  "status": "pending"
}
```

到期用预先冻结的规则核对，写回 `confirmed / falsified / pending`；这些结果回喂 `ResearchMemory` 的方向战绩。这是 Kagent “昨天的话今天对账”的因子版。

---

## 7. 落到 TDXView 的具体改动（建议文件级）

### 后端

- 新增 `app/worker/research_service.py`（或者扩展 `factor_service.py`，但独立文件更清晰）：
  - `factor_research_round(payload)`：执行一轮，返回 round summary、gate details、`ledgerPath` 等；
  - `factor_research_status()`、`factor_research_ledger(limit)`、`factor_research_candidates(...)`；
  - `factor_research_promote(candidateId, action)`（只写候选池，不接券商）；
  - 评估复用 `FactorService._sample / _factor_vector / _hold_label` 及现有 IC/回测口径；把 `_factor_vectors` LRU 容量从 10 提到适合一轮的范围，或在轮内本地持有向量（避免 158 个因子抖动缓存）。
  - 不要直接外部联网；LLM 假设由 main 发起（已有 `llm:chat`），worker 只收已校验的表达式。
- `tdxview_worker.py` 白名单新增方法；`main.cjs` 的 `ALLOWED_METHODS`/timeout 组同步（研究轮可能要 180–300s，建议流式事件/分段 job 而非一个长 IPC）。
- 建议新增 IPC：`research:run-round`、`research:get-state`、`research:get-ledger`、`research:promote`；如果做完整状态机，增加 `research:pause/resume/step`。
- 持久化路径：`userData/factor-research/`（与 `factor-cache` 分开）；事件 JSONL + state 投影。`main.cjs` 启动 worker 时传 `TDXVIEW_RESEARCH_DIR`（或复用 `userData`）。
- 计算字段：`snapshotId`, `splitId`, `train/validation/holdout` 指标、`nTrials`, `dsr`, `turnover`, `coverage`, `maxCorrelation`, `marginalIc`, `gate[]`, `stopReason`。
- 引入面板级表达式引擎前，先确认 `qlib_expression` 的算子/字段/单位体系可复用；所有 LLM 表达式必须过 AST 白名单。

### 前端

- 新导航 `自动研究`（或放在因子实验室内作为独立 tab），不要塞进 `AI 研究` 聊天框：
  - 顶部：当前 snapshot / 上次运行 / 预算 / 运行/暂停/单步；
  - 主区：轮次时间线（phase + 决策 + 结果摘要）；
  - 候选表：source/family、IC/ICIR/DSR/边际 IC、状态、失败原因（可展开证据）；
  - 组合卡：成员/权重/样本外净值 vs 等权/冠军、换手、成本；
  - 右侧研究台账：方向战绩、已证伪路线、下一步建议；
  - “晋级”按钮只对 `validated` 开放，需二次确认并留人工操作记录。
- `AgentModal` 新增只读研究工具（`get_research_status`, `list_research_candidates`, `get_research_round`）和可选的 `run_research_round`（需用户明确触发）；Agent 不该有 `promote/retire` 写工具。
- 新增截图/E2E：至少验证默认一轮产生候选表、闸门拒绝原因、下一轮能读取台账、同一 snapshot 幂等不重复计 trial。

### 测试要点

- 截断未来数据后历史候选分数不变（无前视）；
- 标签持有期跨 split 边界有 purge/embargo；
- 同一 snapshot 的重复触发不再计 trials，手动重跑另起 round；
- `nTrials` 递增时 DSR 单调不增/不显著（回归测试）；
- 与现有因子相关 > 阈值的候选被拒绝；
- 训练/验证/留出窗的 range 和 metrics 在响应里明示；
- LLM 失败/坏 JSON/表达式不合法 → 规则路径继续，不产生 `validated`；
- 只有人工 promote 才可进入 `active`，默认 `auto_archive/auto_retire` 关闭。

---

## 8. 建议的下一步（最小闭环，先不做 LLM 挖掘）

1. **先做 P0 + P1 的一部分**：
   - 冻结 split 生成器（asOf、train/validation/holdout、purge/embargo）；
   - `research_events.jsonl` / `research_state.json` 最小 schema 与读写；
   - 现有 158 因子在训练/验证/留出三窗的指标评估与 gate 函数（纯确定性，可单测）；
   - 从已有 `factor_detail`/`factor_rotation` 派生一个 `candidate` 列表和可解释的拒绝原因；
   - 一个 CLI/worker 方法 `factor_research_round`，先不接 UI。
2. **通过单测和一个小样本真实回测**（例如 30 只样本、10 个候选），确认：
   - 同一轮结果可重放；同一 snapshot 幂等；
   - holdout 从未进入选择；拒绝原因完整；
   - 与已选因子高度相关的候选确实被挡掉。
3. **再做组合搜索**（等权 rank 起步，逐步加入 ICIR 收缩/边际约束），并把组合与当前冠军/等权基准比。
4. **最后才做自动循环/LLM 假设生成**：先把“人一键跑一轮 + 读台账 + 人工晋级”的闭环跑顺，再考虑后台定时与自动多轮。否则会先把“自动过拟合”自动化。

---

## 9. 反模式与边界

- ❌ 把 158 个因子按全样本 IC 排个序，取最高 5 个当“有效因子”——这是选择偏差，不是验证。
- ❌ LLM 说“这个因子逻辑好，IC 也高，建议入选”就改写因子库。
- ❌ 用 test/holdout 反复调参、用“多跑几轮直到最好”作为自动研究终止条件。
- ❌ 只报 IC/ICIR，不报覆盖率、换手、成本、基准、试验次数和失败记录。
- ❌ 把跟现有库相关 0.9 的改写法子当“新因子”；应该比较数值相关与边际 IC。
- ❌ 用静态 2026-12-18 的快照假装日更推送。没有新数据时，正确行为是“无新证据，可做监控/重放”，不是每天重新挖一遍。
- ✅ 自动的是**探索与验证的流程**；保留的是**可复现的证据、失败记录和人的最终晋级权**。
- ✅ 先减搜索空间（经济逻辑、语义类型、去重），再谈更强的挖掘算法。
- 现有回测本身的已知局限依然成立：固定最新成交额前 300 只（幸存者偏差）、未复权、未建模停牌/涨跌停/ST、固定 bp 成本、样本区间有限。自动研究不会消除这些偏差，必须一并输出。

---

## 10. 参考

- Kagent（参考本地仓库）：`kagent/agents/orchestrator.py`、`agents/state.py`、`agents/registry.py`、`runtime/driver.py`、`runtime/scheduler.py`、`contracts/review.py`、`contracts/verification.py`、`memory/store.py`。
- factorAgent（参考本地仓库）：`fa/agent/loop.py`、`strategy_router.py`、`research_memory.py`、`hypothesis.py`、`fa/mining/*`、`fa/eval/metrics.py`、`fa/library/store.py`；`docs/因子挖掘方法论.md`（尤其 §9、§10.3、§13–16）、`docs/持续挖掘操作手册.md`、`docs/自主迭代Agent.md`。
- TDXView 当前：`app/worker/factor_service.py`、`qlib_expression.py`、`app/src/components/FactorRotationModal.tsx`、`AgentModal.tsx`、`app/src/lib/agentTools.ts`。
