# P2 严格研究批次（第一切片）

**状态** 后端核心、ResearchModal 顶部严格批次面板、等权 rank 组合已接入；P2 v2 的 screen 硬门槛新增 **block bootstrap 下界 + BH q**，DSR / CSCV PBO / 短样本 CPCV 路径诊断均已接入但仍不是 gate。  
**代码** `app/worker/research_p2.py`；worker 方法 `factor_research_p2_*`。

## 已经实现

旧 `ResearchService.run_round` 保持不变，它仍是 legacy auto：一次调用同时看训练/验证/留出，只能用于自动闸门展示，不能当严格 G4。P2 是独立的新服务，不复用它看留出的路径。

严格流程：

1. `factor_research_p2_screen`：只读最近的 train + validation（两者之间有 purge）；单因子方向只由训练窗决定；再从训练窗通过预筛、且训练窗截面相关 < `maxCorrelation` 的方向性单因子中生成等权百分位 rank 组合（pair 优先，至多一个 triple，最多 `maxCombinations` 个）。验证窗做 IC/ICIR、覆盖率、扣费 Top 多头超额；单因子做验证窗相关性去重，组合还须验证窗 RankIC 高于最佳成员。返回中不含留出日期或留出结果。
2. `factor_research_p2_freeze`：把通过 screen 的候选冻结；同一批不能更改候选集合；没有 screened 候选就不能冻结。
3. `factor_research_p2_reveal`：只有冻结批次能调用；一次评估全部冻结候选的留出 IC 与扣费后多头超额。成功一次后，同批次再次调用只返回原结果（`reused:true`）；同快照的其他批次再次 reveal 会被 `HOLDOUT_CONSUMED` 拒绝。
4. `factor_research_p2_detail` / `factor_research_p2_list`：只读恢复清单、screen、freeze、reveal 与阶段。
5. `factor_research_p2_holdout_status`：返回当前快照的 `consumed`、原因（`legacy_auto` / `strict_reveal`）。
6. `factor_research_p2_brief`：确定性下一步简报：根据当前快照是否已消费和最新严格批次阶段，给出 `RUN_SCREEN / FREEZE / READY_TO_REVEAL / BLOCKED_HOLDOUT_CONSUMED / REVIEW_CANDIDATE / NO_CANDIDATE_REVEALED / WAIT_NEW_SNAPSHOT` 等动作、原因与“不要做什么”。不调用 LLM，不改台账。
7. `factor_research_p2_memory`：从 append-only 批次重建失败/尝试记忆。按 `kind + 成员方向 + horizon + topPct + universeSize` 分组；列出每次 screen/reveal 的失败 check、当前状态、尝试次数、同快照重复尝试警告与最多 20 条 `doNotRepeat`。不会自动解禁或删除。
8. `factor_research_hypothesis_register` / `factor_research_hypothesis_list` / `factor_research_hypothesis_retire` / `factor_research_hypothesis_review`：append-only 人工假设卡（`hypotheses.jsonl`）。登记至少需要 `title`、`thesis`、`factorIds`、`priorSign`、`horizon`、`falsify`、`nextCheck`；`falsify` 必须非空，默认状态 `idea`，不可覆盖；retire 只追加事件。`review` 追加复核结果 `still_open/supported/falsified/inconclusive` 与理由，必须写 note；可选 `nextCheck`（`next_snapshot` 或 `YYYY-MM-DD`）把下一次检查日期往后设；`falsified` / `supported` / `retired` 不再标记到期，仍可查看历史。`list` 会带当前 `asOf` 计算 `due`：`nextCheck=next_snapshot` 在快照推进后到期，日期形式在 asOf 达到日期时到期；**同一快照已复核（`still_open` / `inconclusive`）的卡不会继续每日提示到期，等下一个快照再到期**。worker 的 `factor_research_p2_brief` 会附带 `dueHypotheses` / `dueHypothesisCount`，并在有到期卡时把 `REVIEW_DUE_HYPOTHESES` 插到 `actions` 首位（先复核，再谈下一批）；同时计算只读 `dueWorkup`，按因子匹配 P2 失败记忆，给出已尝试状态、失败 check 与建议下一步，不自动重跑。假设卡只是预注册意图，不是证据、不改 gate。

**界面入口**：`自动研究` 弹层顶部新增「严格研究批次」面板（旧自动研究区已明确标注为 **Legacy**）。面板使用左侧当前候选与参数：

- `严格预筛（仅训练/验证）`：只调用 screen；显示候选的 train/validation 指标和预筛通过数。
- `冻结 N 个候选`：人工点击并固定候选集合。
- `准备一次性揭盲…` → 必须再点 `确认揭盲`：显示不可撤销提示后调用 reveal；不会自动用 LLM 或定时任务揭盲。
- 已消费留出的快照会显示警告并禁用揭盲按钮；最近严格批次可点开、恢复 phase/结果。
- 面板顶部显示确定性「下一步」提示（与 `factor_research_p2_brief` 一致）；AI 团队 `get_research_state` 也只读包含 `strictP2.nextActions`。
- AI 团队 `get_research_state` 新增 `strictP2.latestBatchDetail`：对最新严格批次再读一次 detail，返回前若干候选的 status、gatePassed/gateFailed/totalChecks、验证 IC/ICIR、base/entry 受限/exit 顺延超额与 tradabilityShadowPassed。让角色能引用候选级证据而不是只看批次计数；无批次时返回 null。
- 面板底部显示失败/尝试记忆摘要（`strictP2.memory`）；AI 团队可只读获得 `rejectedCount` 与 `doNotRepeat`。
- 面板显示已有假设卡摘要，并提供可折叠的「登记人工假设卡」表单（标题/假设/因子 ID/先验方向/持有期/下一次检查/证伪条件）。登记走 `factor_research_hypothesis_register`；表单只创建 `idea`，不能编辑或覆盖旧卡。AI 团队 `get_research_state` 的 `hypotheses` 只读。
- 面板另有「记录人工复核结论」表单：选择假设卡、`outcome`、可选证据批次和必填理由，走 `factor_research_hypothesis_review` 追加复核；不覆盖历史，falsified / supported 后不再显示到期。
- 复核表单还可选填「更新下一次检查」（`next_snapshot` / `YYYY-MM-DD`），用于把 `still_open` 的卡改到之后才再到期；旧检查日期仍保留在追加历史中。

留出口径：

- 同一数据快照（`asOf + lastDate + dailyBars + dataVersion + qlibVersion` 的哈希）只允许一次严格揭示。
- 如果现有 legacy `factor-research/ledger.json` 中存在同 `asOf` 的轮次，严格 reveal 会直接被挡下。当前 `2026-12-18` 快照因此被标为已消费。
- 最高状态是 `research_candidate`，不是 `research_ready`，也不是交易信号；G0b 的退市/停牌等缺口仍存在。新增只读 `factor_research_g0b_audit`：从 `schema/warehouse_tables.csv` 表清单与 health 推导 `delisted_history` / `pit_st` / `historical_industry` / `tradability_constraints` 的 present/missing/partial 状态，返回 `g0bReady`、`missing` 与证据；当前仓库应报告 `g0bReady=false`。AI 团队 `get_research_state` 的 `g0b` 字段会包含该审计，严格批次面板也会在 G0b 未就绪时显示缺口警告；但不能用它替代真实数据补齐。
- 新增只读 `factor_research_tradability_diagnostics`（也在 `get_research_state.tradability`）：用未复权 `pre_close`/`close` 与板块标准涨跌幅比例（主 10%、创业/科创 20%、北交所 30%）估算涨跌停候选，排除当前名称含 ST/退 的标的（历史 ST 与 IPO 无限制窗口仍未知）。当前真实仓库：3,899,555 行，`limitUpCandidates=48,008`，`limitDownCandidates=15,213`，`uncertainNameRows=140,776`；明确标 `appliedToBacktest=false, partial=true`，尚未进入任何 gate 或回测执行层，不能把它当作 G0b 已补齐。严格批次面板的 G0b 警告也会显示这两个候选数和“partial，尚未接入回测/gate”。
- `screen` 新增 `tradabilityExposure` 诊断：按每行信号日计算次日收盘（entry）是否涨停候选、以及持有 `horizon` 日后收盘（exit）是否跌停候选，统计验证窗受影响比例。`ROC20` 单因子实测：16,200 行中受影响 750 行（4.63%；entry 涨停候选 437，exit 跌停候选 350）。该字段 `appliedToBacktest=false`，当前不剔除任何选股或收益，仅能量化“若接入约束会影响多大”。
- `screen` 新增候选级 `validationBacktestEntryConstrained`：把 **entry 日涨停候选** 以及**规则未知（当前 ST/退 名称）的行**得分置 NaN，让 `_bucket_backtest` 在剩余可买标的中重新选 Top，再按原成本扣费。`ROC20` 验证窗实测：原始超额 +22.02%、总收益 -5.26%、Sharpe 0.088、最大回撤 -25.31%；保守约束后超额 +21.14%、总收益 -6.06%、Sharpe 0.058、最大回撤 -26.09%。**这是 entry-only 敏感性诊断**，未改 base gate/判定，也尚未建模 exit 跌停与延迟卖出；界面会显示该行。
- `_bucket_backtest` 可在不改选股/收益的前提下，按已选中的 Top 多头行统计 `tradabilitySelected`：`selectedRows`、`entryLimitUpSelected`、`exitLimitDownSelected`、`unknownNameSelected` 及占比（`unknownNameSelected` 是当前名称含 ST/退、但缺少历史状态而无法判断涨跌停档位的选中行）。`ROC20` 实测 base 选中 658 行，其中 entry 涨停候选 19 行（2.89%）、exit 跌停候选 24 行（3.65%）、规则未知 1 行（0.15%）；entry 约束版现在会同时保守剔除规则未知行，选中 638 行，entry 受限 0 行但仍有 exit 跌停 22 行、规则未知 0 行。说明 entry-only 还不够，exit 与 ST/IPO 规则仍有实质暴露。
- `screen` 新增候选级 `validationBacktestEntryExitStress`：在 entry 涨停买受限且规则未知行被保守剔除的基础上，对 exit 跌停候选的收益再扣该板块一个跌停幅度（作为“跌停卖不出、次日再跌一档”的压力近似，不是实际延迟成交回放）。`ROC20` 实测该压力情景：超额 +20.44%、总收益 -10.07%、Sharpe -0.140、最大回撤 -29.25%；仍为正超额，但 Sharpe 已转负。仅压力诊断，未进入 gate 或 base 判定。
- `screen` 新增候选级 `validationBacktestExitDelayed1d`：在 entry 涨停买受限且规则未知行被保守剔除的基础上，对 exit 跌停候选使用实际下一交易日收盘收益延长持有 1 日再卖出（用 full_frame 的 `_label0` 计算 `(1+label)*(1+next_day_return)-1`）。`ROC20` 实测：超额 +21.30%、总收益 -6.57%、Sharpe 0.032、最大回撤 -26.49%。只模拟 **延迟一日**，未处理连续跌停/停牌/无下一交易日；仍为诊断，未进入 gate 或 base。
- `screen` 新增候选级 `validationBacktestExitDelayed`：exit 日若跌停则按真实日线逐日顺延，直到遇到第一个非跌停候选日再按该日收盘卖出，累计每日 `_label0` 得到实际延期收益；`tradabilityExposure.exitDelayUnresolvedRows` 记录无下一交易日/缺数据的未解决行。`ROC20` 实测与 1 日延迟相同（超额 +21.30%、Sharpe 0.032），说明该样本没有选中连续跌停；若存在连续跌停则模型会继续顺延。仍只使用板块标准涨跌停候选并缺少 ST/IPO/停牌精确规则，未进入 gate 或 base。
- 新增 `tradabilityShadow` 影子门槛：要求 `entryConstrainedExcess > 0` 且 `exitDelayedExcess > 0`；`counts.tradabilityShadowPassed` 汇报通过数。默认 `requireTradability=false` 时它不改正式 status/gate，面板只显示「约束影子门 通过/未通过」。调用 `screen` 时显式传 `requireTradability=true` 会把这两条检查追加到正式 `gate.checks` 并参与 status/counts（仍保留影子字段与 note 说明）；默认仍为 false，因为 ST/IPO/停牌精确规则未补齐。ROC20 在 `requireTradability=true` 下仍有 11 项正式 check 且全部通过（`tradabilityShadowPassed=1`）。严格面板已提供复选框「把约束影子门纳入正式 gate」，勾选后点击严格预筛会传入 `requireTradability=true`；默认不勾选。
- `screen` 可选 `hypothesisId`（最长 64 字符）：写入 manifest/params，用于把本次严格批次追溯到人工假设卡；不改变任何 gate。严格面板新增「本次预筛对应的人工假设卡（可选）」选择器；P2 memory 的每次 attempt 也会带 `hypothesisId`。
- 严格面板的假设卡摘要每行新增「设为本次预筛假设」按钮：点击后把上方 `hypothesisId` 下拉直接选中该卡，并把假设卡的 `factorIds`（逗号连接）与 `horizon` 带入左侧研究表单；`priorSign` 不会强制设置输入方向（P2 单因子方向仍由训练窗决定）。按钮不会自动开跑，用户需核对后手动预筛。
- 默认 26 因子 + 11 组合全量实测（`requireTradability=true`，约 169 秒）：37 evaluated、**3 screened**（与关闭时相同：`MA60:+1`、`ROC20:+1`、`RSV20:-1`）；`tradabilityShadowPassed=17/37`。即在当前快照开启约束门槛没有减少正式 screened 集合，但影子通过率只有 17/37；仍因 ST/IPO/停牌规则精度未默认开启。

## 证据台账

- 路径：`userData/factor-research/v2/events.jsonl`。
- 只追加，不截断、不改写；事件类型：`batch_registered` → `batch_screened` → `batch_frozen` → `holdout_revealed`。
- 每行含 `seq`、`prevHash`、`hash`；读取时重新校验链，任何篡改/断链抛 `EVIDENCE_CORRUPT`，不会回退为重新计算。
- 同一 batch 通过确定性 `manifestHash` 识别，重复 screen/freeze/reveal 返回原结果且不新增 trial。
- 清单包含数据快照、数据版本、因子定义指纹、参数、切分边界和代码版本；原始 manifest 不因重复调用而变化。
- `validationStats` / `holdoutStats` 提供每日 IC 的 Newey-West HAC（lag=horizon）、循环块 bootstrap（block=horizon+1，B=1000，种子由 snapshot/candidate 派生）和 BH q（family 包含全体候选，缺 p 仍计入 family 大小）；还带 DSR（以验证/留出逐期净收益、全体候选为 trial family）与验证期 batch `pbo`（CSCV，S=10）及 `cpcv`（4 块 6 条组合路径：一半区间选最佳候选、另一半评估，报告最佳 OOS Sharpe 均值、中位数与正路径占比）。CPCV 是短验证窗诊断，样本不足返回 null，不是完整长样本 CPCV 验收。
- **P2 v2 screen 统计门**（默认 `maxBhQ=0.10`、`minBootstrapLower=0`）：`bootstrapLower`（验证窗 IC 的 block bootstrap 5% 下界 > 0）与 `multiplicity`（验证窗 HAC p 的 BH q ≤ 0.10）现在都是 `screen` 的必过 check，并进入 gate failed 原因。DSR 与 PBO 仍只是诊断，未设硬阈值；仍不能把“通过 screen”称为统计显著或严格 G4。

## 当前 API 错误码

`HOLDOUT_CONSUMED`、`SNAPSHOT_CHANGED`、`BATCH_NOT_FOUND`、`BATCH_NOT_READY`、`BATCH_ALREADY_FROZEN`、`NO_SCREENED_CANDIDATE`、`BAD_CANDIDATES`、`EVIDENCE_CORRUPT`、`LEGACY_LEDGER_UNREADABLE` 等（worker 通过 `RpcError` 原样返回 code）。

## 本轮明确未做

- **统计检验**：HAC / block bootstrap / BH q 已进入 screen 的统计门（v2）；DSR / CSCV PBO / 短样本 CPCV 路径诊断只是诊断，没有硬阈值，也还不支持长样本多折叠 CPCV；仍不能宣称统计显著或可研究使用。
- **人工审批权限**：界面已有冻结/确认揭盲步骤，但底层 API 仍可直接调用；没有账号/权限系统或审批审计。LLM 的只读工具没有 screen/freeze/reveal 写方法。
- **假设注册/失败记忆**：已有从 P2 批次自动重建的只读失败记忆、append-only 人工假设卡服务、网页登记与人工复核表单、到期标记/简报与追加式复核记录；仍缺“到期后自动重新评估并写回”的自动化，以及编辑（追加新版本/调整下一次检查）。
- **主动触发**：已有按当前状态计算的下一步简报；打开严格面板时也用 localStorage 记录上次见到的 `asOf`，当 `brief.asOf` 更大时显示「检测到新数据快照，旧留出不能复用」的提示。Electron 主进程另新增只读后台 watcher：定时调用 worker `health`，把上次 `asOf` 写进 `userData/snapshot-watch.json`；当 `asOf` 前进时用系统通知提醒“请重新做严格预筛与冻结；旧留出不能复用”，点击通知聚焦主窗口并通过 `snapshot-watch:open-research` 让渲染层直接切到「自动研究」面板。同时它读取 `factor_research_p2_brief`，若 `dueHypothesisCount > 0` 且当天尚未通知，会发「假设卡到期」通知并写 `lastDueNoticeDay`（每天最多一次；到期不等于证伪，也不等于可交易）。它不运行 screen/freeze/reveal，也不消费留出；状态写回时保留 `enabled` / `dueEnabled` 等字段；smoke 模式和 `TDXVIEW_SNAPSHOT_WATCH=0` 下禁用，可用 `TDXVIEW_SNAPSHOT_POLL_MS` 调整轮询间隔。watcher 的 tick/首轮建档/跨快照通知/到期通知/到期通知抑制/错误吞掉逻辑有独立 Node 测试 `scripts/test-snapshot-watcher.cjs`（SNAPSHOT_WATCHER_TESTS_OK）；完整 e2e 中 watcher 正常写入 e2e profile 的 `snapshot-watch.json`；设置页「新快照提醒」有总开关和独立的「假设卡到期通知」复选框，分别经 `snapshot-watch:get/set` 与 `snapshot-watch:set-due` IPC 在运行时启停并持久化 `enabled` / `dueEnabled`；可用 env 强制禁用整个能力。
- **停牌/退市/ST/行业/市值**：未补；仍是 `research_candidate` 上限。
- **崩溃原子性**：reveal 结果与 `holdout_revealed` 事件的追加在正常路径下先计算后追加；极端进程崩溃窗口未做恢复协议。

## 测试

`app/worker/tests/test_research_p2.py`：screen 只返回 train/validation、幂等；freeze 不可变；reveal 只一次并复用；同快照第二批 `HOLDOUT_CONSUMED`；证据链篡改可检测；legacy 台账使快照标记为已消费。

全套 worker 测试 **88 tests OK**（约 124 秒）；前端 `npm run typecheck`、`npm run test:unit`（23 项）与 `npm run build` 通过。

`npm run test:e2e`（2026-12-22，本地 mock LLM）：**E2E_SUCCESS，ERRORS 0**。其中 AI 研究已通过「负责人分派 → 因子侦探搜索 → 验证工程师读取台账 → 红队判决 → 负责人综合」的真实 Electron 点击流程；Legacy 自动研究复用轮次也通过。严格批次面板也通过真实点击：先预置上次已见日期，断言「检测到新数据快照 2026-12-17 → 2026-12-18」提示；随后单因子 `ROC20` → 严格预筛 1/1，并断言验证窗「涨跌停暴露 … 仅诊断，未剔除」可见、候选行显示「约束影子门 通过」「exit 跌停顺延至可卖后超额」「选中行受限」「规则未知」→ 冻结 1 个 → legacy 已消费留出时「不能揭盲」且揭盲按钮 disabled（[strict-p2.png](<../screenshots/strict-p2.png>)）。同一流程还断言了 G0b 未就绪警告可见且包含 `pit_st`，并显示涨停候选数及「尚未接入回测/gate」的 partial 提示。人工假设表单也完成真实点击登记：标题、因子改为 ROC5、持有期 10、假设、两条证伪条件提交后出现新 `idea` 卡，列表与 notice 一致（[hypothesis-card.png](<../screenshots/hypothesis-card.png>)）。点击「设为本次预筛假设」后，e2e 断言左侧因子输入变为 ROC5、持有期变为 10 日、上方关联 ID 被选中；复核表单同轮真实点击：第一次选该卡、`still_open`、证据批次、理由并把 nextCheck 改为 `2027-02-01` → 追加成功，读回 `status=idea, nextCheck=2027-02-01, due=false, lastReview=still_open`；第二次选 `falsified`、清空 nextCheck、填写理由 → 追加成功，notice 提示历史保留且不改 gate，列表状态更新为 `falsified`、到期 0 张（[hypothesis-review.png](<../screenshots/hypothesis-review.png>)）。本轮还在界面勾选「把约束影子门纳入正式 gate」并读回 detail：`manifest.params.requireTradability=true`、正式 `gate.checks` 含 `entryConstrainedExcess` / `exitDelayedExcess`、`totalChecks=11`、`tradabilityShadow.passed=true`。设置页还真实切换并读回 watcher 总开关 `enabled:false/true` 与到期通知开关 `dueEnabled:false/true`。一键自动决策也完成真实点击：默认 37 个候选 → 7 个通过自动闸门，取正向成员 VMA20 送入错位轮动，最新调仓日 2026-12-04 选中 VMA20，界面给出 `use` 决策、历史超额 +3.73%、最大回撤 -51.69%，并显示“本期按轮动使用 1 个因子”（[auto-decision.png](<../screenshots/auto-decision.png>)）。本次 e2e 没有执行真实 strict reveal（该快照留出已被 legacy 消费）。

本机实测（P2 v2 默认统计门）：默认 26 因子 + 11 个组合的严格 screen 约 174 秒，37 个候选里 **3 个**通过 train/validation 预筛（`MA60:+1`、`ROC20:+1`、`RSV20:-1`；仅开发快照的预筛，不是留出结果）。
