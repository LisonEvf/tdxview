# 测试与验证

测试从仓库根目录执行：

```powershell
cd app
npm run typecheck
npm run build
npm run test:worker
npm run test:e2e
```

## 1. 最后运行结果

| 检查 | 结果 |
|---|---|
| `npm run typecheck` | 通过（TypeScript strict） |
| `npm run build` | 通过（Vite 7，renderer bundle ≈ 627 kB / gzip ≈ 198 kB） |
| `npm run test:worker` | **46 tests / OK**（约 13.5 秒） |
| `npm run test:e2e` | **通过**：0 个未捕获异常、0 个 HTTP 资源、全部交互断言成功 |
| `python tools/verify_bar_aggregation.py` | **通过**：1m/3m/5s/1w/1mo/1q/1y 与合成 5m→10m/15m/30m/60m/5s 全契约（见 [DATABASE_AGGREGATION.md](DATABASE_AGGREGATION.md)） |
| `md.intraday_minute` 等大表 | 直接以 Parquet 读取，未重写仓库文件 |

## 2. Python / worker 测试（46 项）

`app/worker/tests/`：

### `test_alpha158.py`（9 项）

- Alpha158 目录 = 158 个唯一因子，六类计数 `9/4/55/30/25/35` 合计 158；
- Qlib 0.9.7 表达式和窗口元数据抽查（`ROC20`、`BETA10`、`QTLU5`、`VWAP0`、`MAX60`）；
- 158 个因子在合成双标的 100 行数据上全部可算，最后一行全部有限；
- KBar、价格结构、ROC、MA、MAX、MIN、RSV、RANK、CNTP、VMA 与手算公式逐值比对；
- 常数收盘价窗口的 `RSQR` 按 Qlib 规则置 NaN；
- 截短未来数据不改变历史 `BETA20` → 无前视；
- 打乱输入行顺序后因子值仍按行对齐。
- 对打乱索引后的 `MA20/STD20/RSV20/RANK20/CORR20/WVMA20` 与未打乱基准逐值比对，覆盖内部滚动算术的索引对齐。

### `test_expression.py`（9 项）

- 字段算术、常量广播、`$vwap = amount / volume` 与输入行顺序；
- `Mean/Std/Slope/Rsquare/Resi/Rank/Corr/SUMP` 与 `qlib_alpha158.py` 同名/同义因子逐值对照；
- 比较与逻辑：`&` 括号形式、`And/Gt/Not/&&/and` 别名、链式比较、取反；
- 直接引用 Alpha158 因子 ID：`(ROC20 > 1.05) & (RSQR20 > 0.7)`，曲线与 MA5 对照；
- 更多算子：Quantile/IdxMax/IdxMin/If/Abs/Power/WMA/EMA/Cov/Mad/Med/Count/Delta/Skew/Kurt/Max/Min；
- `Ref($close, -1)` 触发 `lookahead=True` 与“未来引用” warning；正偏移不告警；
- 14 类非法/危险表达式被拒（未知字段、未知算子、参数错误、属性访问、推导式、`__import__`、过长等）；
- 无 `amount` 的 frame 仍能计算核心表达式，`$vwap` 为 NaN 并给 warning；
- 打乱索引/非默认索引输入时的对齐与长度。

### `test_services.py`（19 项，使用真实仓库）

- `health` 的统计值与仓库一致：日线 3,899,555、分钟 936,452,880、标的 5,583、交易日 725、因子 158；
- 搜索：代码、别称“茅台”、名称“宁德时代”；
- 榜单按涨跌幅降序、批量自选可返回缺失项；
- 日/周/月线 OHLC 合法且周/月最后收盘与日线相同；
- 1m/5m/1h 聚合数量关系、OHLC 合法、每天最多 48 根 5m、4 根 1h；
- 标的/周期非法输入被拒绝；
- 单标的因子快照 8 项、有界分位、spark 长度；
- `factor_detail` 的 IC 范围、截面降序排名、五分组、有效天数；
- `backtest` 净值终值 − 1 = 累计收益、回撤 ≤ 0、调仓期数、缓存可复现；
- `evaluate_expression`：`ROC20 > 1.05` 的布尔值、全量 triggers、连续区间合并、count/rangeCount；曲线 `Mean($close,5)/$close` 最新值、字段/算子元数据与缓存可复现；
- 表达式非法输入抛中文 `ValueError`；`Ref($close,-1)` 标记未来引用；5m 上 `ROC20` 返回 `barCount > 1000` 并带“非日线周期”warning；
- 分时：`ohlcv(intraday)` 仅返回 300750 最新交易日 240 根、09:30 → 14:59、`meta.tradeDate=2026-12-18`；`meta.prevClose` 等于报价昨收；`average` 全 240 根非空、首值等于首分钟收盘、末值等于 `Σ(close×volume)/Σvolume`；5m 不附带 average；
- 扩展排行：`speed_desc` / `gain5m_desc` 返回 30 只均非空且降序；第一名涨速用 intraday 倒数第 1/2 根收盘重算、第一名 5 分钟涨幅用倒数第 1/6 根收盘重算；`turnover_desc`、`amplitude_desc` 降序且前 10 非空；
- 因子轮动（错位）：默认 16 个候选都在目录中；用 3 个候选 × 80 日 × 10 日滚动窗口运行后，检查每期 `cutoffDate < date`、所选因子滚动 IC > 0、topK ≤2；对 cutoff 落在滚动日期数组内的每一期，用该日期的滚动 IC/ICIR 重算“只保留滚动 IC > 0、按 ICIR 降序取前 2”并与响应中的 `selectedFactors` 完全一致；还验证末值权益 = ∏(1+netReturn)、totalReturn = equity−1，以及 `signalLag=1` 被强制为 2；
- 因子轮动参数校验：未知因子、非法 horizon、非法 topPct、候选数 >24 都返回 `ValueError`；
- 自动研究切分：240 个交易日 × 50%/25% 的日期切分，断言训练结束于第 120 日、验证从第 127 日（index 126）开始、验证止于 index 179、留出从 index 186 开始、两段 purge 各 6 日、留出恰好 54 日；过短的 window 被拒绝；
- 自动研究轮次与台账：用 6 个真实因子、150 日窗口、120 只样本池运行一轮，断言 split `purgeDays=6`、按日期三段不重叠、候选去重、`singleCount=6`、`combinationCount>0`、`evaluated=single+combination`、`gatePassed=sum(gate.passed)`、每个 candidate 的 gate 状态与 checks 一致；单因子 train IC 经方向调整后非负、组合权重和为 1、组合含 `beatsMembers` 检查、全部候选含 `holdoutBacktestExcess` 检查；ledger.json / events.jsonl 落盘；同参数再次调用 `reused=true` 且 id 相同、roundCount=1、trialCount 不重复；window=160 再跑生成第 2 轮且 trial 累加；`round_detail` 可读回；
- 自动研究参数校验：默认参数/默认候选池（≥20）正确；未知因子、horizon=7、window=60、trainRatio=0.1、topPct=0.25、maxCombinations=99、comboSeedCount=1、costBps=-1、universeSize=5 都返回 `ValueError`，失败输入不写台账；
- 因子目录 158。

### `test_live_service.py`（8 项，不联网，注入 fake client）

- `live_quote`：字段映射（价格/昨收/涨跌/涨跌幅/量额/换手/振幅）、来源标记 `live/source/transport/fetchedAt`、按请求顺序返回批量 quote、missing 报告；
- 输入校验：非法 symbol、`symbols` 非数组、非法周期、`limit=0` 被拒；
- `live_ohlcv(intraday)`：tick chart → 分钟 bar，`average=上游 avg`、`volume=上游 vol×100`（手→股）、`tradeDate/prevClose` 来自上游日线、`quality=LIVE`；limit 截尾部；
- `live_ohlcv(1D/1m)`：日线时间/`prevClose`；1 分钟周期被映射到 `MIN_1` 且上游周期末端时间平移回起始（09:33 → 09:32）；
- `live_ohlcv(1h)`：从上游 `MIN_30` 的两根 bar 合并，按 09:30/10:30/13:00/14:00 锚定；验证 open/high/low/close/量/额，last close 正确；验证请求 period 是 `MIN_30`（规避旧客户端 1h 未完成 bar 异常时间）；
- 午休占位：上游午休时把最后一根上午 1m/5m 分钟 bar 临时标成 13:00，单测断言先还原为 11:30 再平移，1m/5m 最后一根落到 11:29/11:25，不会画出未来的 12:59/12:55；
- 断线后 disconnect + 自动重连/重登一次；第二次失败时结构化 `LIVE_UNAVAILABLE`；status 对不可达 host 返回 `available:false` 和错误；
- （另：真实网络冒烟不属于该单测；见 [LIVE_MARKET.md](LIVE_MARKET.md) 与 `scripts/live-smoke.py`。）

### `test_worker_protocol.py`（1 项）

启动真实 `tdxview_worker.py` 子进程，通过 stdin 一次写入 ping / search / ohlcv(1W) / factor_catalog / 未知方法 / evaluate_expression 六条 JSONL，检查：

- stdout 只有 6 条合法 JSON 协议消息，诊断只在 stderr；
- 错误包络为 `{ok:false,error:{code:"UNKNOWN_METHOD",...}}`；
- `ohlcv` 返回周线且 >100 根；`factor_catalog.count = 158`；
- `evaluate_expression` 返回 `barCount=725` 且 `count > 0`；
- 进程正常退出 0。

运行方式：

```powershell
npm run test:worker

# 单独跑某一组
python -m unittest discover -s worker/tests -p "test_alpha158.py" -v
```

数据测试可以用 `TDXVIEW_WAREHOUSE_ROOT` 指向另一套相同结构的仓库；不存在仓库时相关测试会 skip。

### 数据库聚合视图（独立于 unittest）

`python tools/verify_bar_aggregation.py` 是 2026-12-22 从 streamTDX 同步的只读验证脚本（不在 `npm run test:worker` 中）。它加载 `schema/warehouse_views.sql` 并检查：

- `md.bar` 物理只有 `freq='1d'`；`md.bar_all` 对 `CN.SH.600000` 可见 1d/1m/3m/5s/1w/1mo/1q/1y；
- `md.bar_1m` 240 行/日且 open/high/low=NULL、close=last_price、`CLOSE_ONLY`；`md.bar_3m` 80 行/日、保持 CLOSE_ONLY；
- `md.trade_tick` 示例 4,283 行 → `md.bar_5s` 2,746 根，首 `09:30:05`、末 `15:00:00`、午休为空；
- 1w=155 / 1mo=37 / 1q=13 / 1y=4 桶与独立 OHLCV/bar_count/is_complete 聚合一致；
- 合成 48 根 5m → 10m/15m/30m/60m 数量 24/16/8/4 且午休不跨桶；合成秒级逐笔的 5s 桶折迭/夹取/盘后剔除逐项通过。

本次日志存档 [docs/test-artifacts/warehouse-aggregation.txt](test-artifacts/warehouse-aggregation.txt)。`tools/ingest_second_ticks.py --dry-run` 实测 5 页/4,283 行，与样例核心字段逐行一致；`npm run test:worker` 当前为 46 项通过（新增午休占位标签单测）。UI worker 的 `v_bars` 已加 `freq='1d'` 防未来 5m base 混入日线；UI `ohlcv` 尚未切到 `md.bar_all`。

## 3. 桌面端 E2E（`scripts/e2e-smoke.cjs`）

脚本启动打包前的生产渲染页面（`dist/index.html`，`file:` 协议），通过 Chromium DevTools Protocol 在 Electron 中执行真实交互，并保存 20 张过程截图与 `e2e-result.json` 到 `app/.tmp/`（默认离线路径）。最后一次通过的 JSON 摘要存档在 [docs/test-artifacts/e2e-result.json](test-artifacts/e2e-result.json)；脚本仅用于测试，默认 `npm start` 不会启用远程调试端口。E2E 还会在 `127.0.0.1` 启动一个仅本轮存在的 OpenAI 兼容 mock LLM（临时端口，结束即关闭；`POST /chat/completions` + `GET /v1/models`）验证 LLM 出站、工具调用循环、模型发现与提供商管理；不会向外部 LLM 发送请求。

可选 `TDXVIEW_E2E_LIVE=1` 在步骤 20 之后插入**真实 TDX 上游**验证并多截 `e2e-21-live-upstream.png` 与 `e2e-22-live-intraday-4h.png`（分时固定 240 时段宽度）；结果存档 [docs/test-artifacts/e2e-live-result.json](test-artifacts/e2e-live-result.json)。不设置该变量时不会调用任何 `live_*` 方法。

覆盖步骤：

1. 启动后：自选 12 行、Qlib 快照 8 张卡片、主图 canvas 已绘制；页面协议是 `file:`；标题显示“贵州茅台 600519”。
2. 打开搜索，输入“宁德时代”，结果出现并点击 → 标题、图例、右侧快照切换到 300750；截搜索弹层。
3. 切到 5 分周期 → 数据源变为 `md.intraday_minute`，图例时间为 2026-12-18 14:55，2,112 根；截 5 分钟图。
4. 打开指标弹层（12 个指标项），勾选 RSI → 图例出现 `RSI14`，RSI 副图绘制且没有运行时异常；截图。
5. 选择趋势线工具，用真实鼠标事件在图上点两个锚点 → `localStorage` 中保存画线，SVG 多出一条趋势线；截图。
6. 打开因子实验室 → 默认 ROC20 的 RankIC、ICIR、胜率、多空、覆盖率、IC 曲线、五分组、30 行排名、当前标的序列全部出现；截因子实验室。
7. 切到“趋势与回归”，选 `RSQR20` → 标题/表达式/指标更新并重新加载；截因子的 RSQR20 页面。
8. 点击排名第一的标的 → 因子实验室关闭，图表和标题切换到“新疆火炬 603080”。
9. 打开 `{} 表达式` 面板：
   - 新建 `均线上方区间`，表达式 `$close > Mean($close, 20)`，显示方式“触发区间”；
   - 先用 `Mean($close, 5) +` 点击保存，确认出现中文语法错误且没有保存；修成合法表达式后再保存；
   - 新建 `5周期均价偏离`（`Mean($close, 5) / $close`，“曲线”）与 `均线上方触发点`（`$close > Mean($close, 20)`，“触发点”）；
   - 面板中 3 行状态分别为 `945 个触发点 · 109 段区间`、`最新 0.9950`、`945 个触发点`；截表达式编辑器与管理面板；
   - 关闭面板后图例出现 3 个 `.legend-expr` 标签、曲线图例出现 `fx 5周期均价偏离 0.995`、SVG 可见范围内有 7 个 `.expr-range-band`、图表 pane canvas 数从 7 增至 15；截表达式图层总览。
10. 打开“策略测试” → 6 个指标、3 条净值路径、5 条最新持仓出现，回测结果与接口一致；截策略测试。
11. 打开“数据” → 6 个统计卡、`Parquet → DuckDB → stdio JSONL → Electron IPC` 链路和路径出现；截数据页。
12. 打开设置的四个分区，验证文案含 `stdio JSONL`；截设置弹窗。
13. 点击主导航 `图表` → 底部研究面板收起，回到全高度图表。
14. 点击周期栏 `分时` → 图例时间框为 `分时`、数据源为 `md.intraday_minute · 240 根`，图例出现 `分时均价 31.34`，样式下拉为禁用的 `分时图`，指标按钮禁用；表达式在分时上重算就绪；截分时图（`e2e-14-intraday.png`）。
15. 依次点击 7 个截面榜单：`涨速 / 5分涨幅 / 成交额 / 换手 / 振幅 / 涨幅 / 跌幅` → 每次标题、最后一列表头与行内 `data-metric-value` 同步；前 40 个非空值按对应方向排序（跌幅升序，其余降序）；每榜 100 行；`5分钟涨幅榜` 截 `e2e-15-ranking-gain5m.png`。`RANKING_TABS` 为 `自选,涨幅,跌幅,涨速,5分涨幅,成交额,换手,振幅`。
16. 切回 `5分` → 数据与表达式 3 层重新就绪，`.expr-range-band` 可见。
17. 点击主导航 `因子轮动` → 默认 16 因子、240 日、40 日滚动窗口、topK 3、signalLag 2 首次计算完成；检查 9 个指标卡、`48` 行调仓记录、16 个 `.rotation-legend-item`、默认 5 个 `.active` 图例、滚动 IC/ICIR 区有 10 条 SVG 路径；最新一期 cutoff 为 `2026-12-02`；截 `e2e-16-factor-rotation.png`。关闭面板。
18. 点击主导航 `AI 研究` → 初始 pill 为 `LLM 尚未配置`；点击 `管理模型提供商` 打开原生 `<dialog class="llm-settings-modal" open>`。在预置的 DeepSeek 卡片编辑 Base URL 为 E2E mock、填测试 Key → `保存提供商` → 状态 `已保存` 且显示 `test-…real` 脱敏预览 → `测试连接` 成功（`连接成功 · deepseek / deepseek-chat · 约 2 ms · 回复：OK`）→ 关闭设置 → pill 显示 `LLM 可用 · deepseek / deepseek-chat` → 右侧 `测试连接` 成功 → 发送“用工具搜索 ROC 相关因子…” → 页面收到 mock 的 `search_factors` tool_call，renderer 调本地 worker 执行后回传，mock 再返回最终中文回答；断言 `.agent-trace.done[data-tool="search_factors"]`、1 条 user、1 条 assistant、8 个工具清单；截 `e2e-17-ai-agent.png`。此时 mock 共 4 次 POST（2 次连接测试 + 2 次对话）、1 次工具调用、1 个最终回答。
19. **DSH 风格模型管理**：重开设置 → `添加模型提供商` → 预设选“自定义 OpenAI 兼容 API” → 填 `mock-lab` / `Mock Lab` / mock Base URL / 测试 Key → 保存 → `获取可用模型` 得到 `mock-alpha`、`mock-beta`（mock `GET /v1/models` 1 次）→ 勾选两个并 `加入所选模型` → 保存 → 点击 `mock-alpha` 胶囊设为当前模型，截 `e2e-18-llm-provider-settings.png` → 关闭设置 → pill 变为 `mock-lab / mock-alpha` → `getConfig` 返回 `providerCount=2`、`activeProviderId=mock-lab`、`activeModel=mock-alpha`，`keyMasked=test-…real`、`plainKeyLeakedToRenderer=false`。重开设置选 `mock-lab` → `删除提供商` → 回退 `deepseek / deepseek-chat`；再对该提供商 `更换 API Key` 为 `replacement-key-5678` → 保存，预览含 `5678`；`清除 API Key` → 保存，卡片显示缺少 Key，pill 回到 `LLM 尚未配置`，`getConfig` 为 `providerCount=1`、`deepseekHasStoredKey=false`、`configured=false`。本轮 mock 最终共 5 次请求（4 POST + 1 GET）、`modelDiscoveries=1`。
20. 点击主导航 `自动研究` → 首次打开自动跑默认一轮（约 19s）。断言页首 `.research-decision` 文案为 `本轮没有候选通过闸门` 且 `data-gate-passed=0`；摘要 `evaluated=37`、`passed=0`、`trials=37`、`rows=12`（默认只显示前 12 个）、组合种子 `STD5 / WVMA20 / CNTP20 / SUMP20 / STD20`；时间切分为训练 2025-12-15 → 2026-06-16（120 日）/ purge 6 日 / 验证 2026-06-26 → 2026-09-09（54 日）/ purge 6 日 / 留出 2026-09-18 → 2026-12-10（54 日）；截 `e2e-19-auto-research.png`。点击第一条 `single:CORD20:-1` → 展开 `.research-candidate-detail`：8 项 gate，失败原因是“留出窗扣费后 Top 多头组合超额 > 0”，分段（训练/验证/留出）IC 为 0.0274 / 0.0351 / 0.0051，留出回测 `-14.25%` vs 等权 `-10.51%`、超额 `-3.74%`、回撤 `-26.14%`、夏普 `-1.49`、换手 35%；截 `e2e-20-auto-research-detail.png`。再点 `运行研究轮次`（同参数）→ `.research-notice` 出现“复用既有轮次”→ `historyRows=1`、trials 仍为 37，`本轮研究（复用已有结果）`。
20b. **可选 live（`TDXVIEW_E2E_LIVE=1`）**：点击自选 tab → 再点 `.datastate-pill`（`aria-pressed=false → true`）→ 等 `data-live-state="live"`；断言自选 `.wl-row[data-live="true"] ≥5`、图表 source 含 `tdx:` 与 `实时`、`.rs-quote-note` 含“上游实时快照”、footer 含“实时行情”；实测（2026-12-22 12:15:12 本地）`603080` 报价 36.31，`tdx:kline · 800 根 · 实时`，12 只自选 live，`.datastate-pill` 显示 `实时行情 12:15:12`；截 `e2e-21-live-upstream.png`。再切 `分时` → 等 `tdx:tick-chart · 120 根 · 实时`，断言 `.tv-chart-mount[data-visible-bars="240"]`，截 `e2e-22-live-intraday-4h.png`；切回 `5分`。再点 pill → `aria-pressed=false` / `data-live-state=idle` → 图表 source 回到本地；随后 reload 仍正常（不把 live 留作默认）。
21. `Page.reload` 后等待自选与图表恢复：`.legend-expr` 数量仍为 3、`.expr-range-band` 仍可见、`localStorage["tdxview.expressionLayers.v1"]` 长度 3 → 确认表达式图层持久化并重新计算。
22. 收集 `Runtime.exceptionThrown`：必须为 0；收集 `performance` 中的 `http` 资源：必须为空（LLM 请求发生在 main，不是 renderer HTTP 资源）。

运行：

```powershell
npm run test:e2e
# 或指定输出目录
$env:TDXVIEW_E2E_OUT = "C:\temp\tdxview-e2e"
npm run test:e2e
```

> E2E 为驱动 Electron 打开 `--remote-debugging-port=9334`，并在 `.tmp/e2e-profile` 使用一份独立浏览器配置（不会污染日常自选/画线）。该端口只是测试用的 CDP，不属于产品服务，更不是 Socket 行情服务。

## 4. 手工检查建议

- `npm start` 后把窗口缩到最小宽度 1120：右侧详情自动隐藏，图表和底部仍可用；
- 依次点击 分时 / 1分 / 5分 / 15分 / 30分 / 1时 / 日 / 周 / 月，确认图表加载与图例时间；分时确认价格为白色线、均价为黄色线、昨收为灰色虚线、成交量柱保留、普通指标隐藏且切回 5m 后恢复；
- 切换 8 个列表：涨速/5分涨幅显示分钟级指标（截至 14:59）、成交额/换手率/振幅显示对应数值；确认每榜 100 行、排序方向正确、点击行切换标的、自选星标可用；用 1 分钟线手工核对榜首两只的涨速/5 分钟涨幅；
- 切换空心 K 线、收盘线、面积图；
- 指标菜单里依次勾选/取消 MACD、KDJ、ATR，检查副图增减；
- 画趋势线、水平线、垂直线、矩形，缩放平移后确认画线仍锚定；切换标的后确认画线按分区保存；
- 表达式图层：分别添加曲线（`ROC20`）、触发点（`(ROC20 > 1.05) & (RSQR20 > 0.7)`）、触发区间（`$close > Mean($close, 20)`），缩放/平移后确认触发区间仍锚定、切换标的/周期重新计算、眼睛按钮可显隐、编辑/删除生效；输入 `Mean($close, 5) +` 与 `$nope > 1` 确认中文错误和未保存；在日线与 5 分钟线切换，确认 5m 的 Alpha158 因子 ID 显示非日线 warning；
- 表达式图层面板中确认 `Ref($close, -1) > $close` 出现“未来引用”标签；确认上限 6 层；重启后图层仍存在；
- 因子轮动：默认打开一次后调小 `window=120`、`rollingWindow=20`、`topKFactors=2` 重跑，确认调仓记录减少、图例点击可显隐、表头与 cutoff 分离；把 `signalLag` 设为 2/3/5 比较结果是否改变；确认编辑候选因子非法 ID 时显示错误；用单独手工核对某一期 cutoff 的滚动 IC/ICIR 与所选因子是否一致；
- 自动研究：打开后确认首次自动跑默认一轮；调 `window=160`、`maxCombinations=4`、`comboSeedCount=3` 再跑，确认候选表与轮次历史增加、`累计 trial` 只是叠加、同一参数再次运行走 `reused`；核对 `train/validation/holdout` 日期不重叠且段间差为 `horizon+1`；点开一条失败的候选，确认失败 check 的 label/value/threshold 与留出回测一致；重启应用后确认台账还在；不要把 `validated` 当作已进入轮动池（首版没有自动晋级）；
- 实时行情：点击顶部 `本地快照` → `实时行情`，核对 15s 内自选/当前报价/图表 source 变为 `tdx:*` 和 `实时`；切到分时确认上游 `avg` 均价可用；断网/禁用主站后确认显示 `实时不可用` 且回退本地；关闭实时后 `tdxview.liveMode.v1=false` 且图表回到本地；确认 7 个截面榜/因子/自动研究仍是本地 `asOf` 且未被改写；`python scripts/live-smoke.py` 验证真实上游；**不要**把实盘 `asOf` 弄混；
- AI 研究：未配置 Key 时确认不会请求外部；在 `管理模型提供商` 中编辑 DeepSeek 或添加自定义 OpenAI 兼容提供商；输入非法 Base URL（如 `http://example.com`）、重复 Provider ID、不存在的模型应被拒绝；保存自己的 API Key 后 `测试连接`、`获取可用模型`、在侧栏下拉框切换提供商/模型、`更换 API Key`、`清除 API Key`、删除提供商；确认 `llm-config.json` v2 中 Key 不是明文（安全存储可用时应为加密内容），界面/日志只显示脱敏预览；确认清空对话不会清掉配置；
- 打开图片保存对话框（可取消，不影响运行）与因子截面 CSV 导出；
- 搜索不存在的关键词，确认空状态；
- 关闭并重新打开应用，确认窗口大小/标的/周期/自选/画线持久化（窗口位置由系统管理，不写自定义配置）。

## 5. 已知不在自动化中的部分

- Windows 原生保存对话框需要人工确认路径；E2E 不点击它们，只验证按钮可调用与导出数据构造。
- 打包（electron-builder）不是常规启动路径的必需步骤；`npm run dist` / `dist:portable` 的配置会额外复制 4.5 GiB 仓库，耗时和磁盘占用明显更大。
- 默认离线 E2E 不触达任何真实行情；另用 `TDXVIEW_E2E_LIVE=1` 和 `scripts/live-smoke.py` 验证了真实 TDX 上游 TCP（见 [LIVE_MARKET.md](LIVE_MARKET.md)）。仍未验证券商交易、逐笔/Level-2 或推送流；开盘竞价、停牌、退市、ST 等实时边界只依赖第三方上游。

## 6. 无监听端口进程审计（实时关闭、未配置 LLM）

除 E2E 外，另用**不带任何调试端口**的生产启动方式审计：

```powershell
# 在 app 目录：由 launcher 启动并在 20 秒后自动截图退出
$env:TDXVIEW_SMOKE_SCREENSHOT="$PWD\.tmp\socket-audit.png"
$env:TDXVIEW_SMOKE_RESULT="$PWD\.tmp\socket-audit.json"
$env:TDXVIEW_SMOKE_DELAY_MS='20000'
Start-Process node 'scripts\launch-electron.cjs'
```

启动约 7 秒后，递归收集 launcher 的全部子进程（node launcher、electron 主/GPU/utility/renderer、`python ... tdxview_worker.py`），并查询：

```powershell
Get-NetTCPConnection -State Listen | Where-Object { $ids.Contains([int]$_.OwningProcess) }
Get-NetUDPEndpoint | Where-Object { $ids.Contains([int]$_.OwningProcess) }
```

最后实测：**TCP LISTEN = NONE，UDP ENDPOINTS = NONE**；仅存在 Electron 自身 `--type=network.mojom.NetworkService` 子进程（Chromium 内部网络服务，不监听端口；生产 CSP `connect-src 'none'` 且没有上游请求），以及通过 stdin/stdout 通信的 Python worker。launcher 正常退出 0，截图结果标题为“贵州茅台 600519 · 1516.44 · TDXView”。这次审计未配置 LLM API Key、也未打开实时开关，因此没有外部请求。打开实时开关后 worker 只发起 outbound TCP `connect()`（无 `listen()`），同样不产生监听端口；该次审计不包含实时模式。

这证明 TDXView 的生产路径没有 Web/HTTP 服务、TDX Socket 服务或 UDP 发现服务；实时模式只是 worker 内的 outbound socket 客户端，不会新增监听端口。详见 [LIVE_MARKET.md](LIVE_MARKET.md)。
