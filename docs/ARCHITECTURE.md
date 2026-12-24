# TDXView 架构

## 1. 总览

```text
┌──────────────────────────────────────────────────────────────────────┐
│ Electron renderer（React 19 + TypeScript + Lightweight Charts 5）    │
│  · 行情图表 / 自选列表 / 因子实验室 / 因子轮动 / AI 研究 / 策略测试 / 数据仓库 │
│  · sandbox=true, contextIsolation=true, nodeIntegration=false        │
└──────────────────────────────┬───────────────────────────────────────┘
                               │ contextBridge：window.tdxview.*
                               │ IPC（白名单方法，无任意 shell/文件接口）
┌──────────────────────────────▼───────────────────────────────────────┐
│ Electron main（electron/main.cjs）                                    │
│  · 无边框窗口与窗口控制、保存 PNG/CSV、打开数据目录                 │
│  · 管理 Python 子进程生命周期；stdout 按 JSON Lines 解帧            │
│  · 可选：AI 研究的 LLM HTTPS 出站（仅用户保存 Key 后）              │
└──────────────────────────────┬───────────────────────────────────────┘
                               │ stdin/stdout JSON Lines（无端口）
┌──────────────────────────────▼───────────────────────────────────────┐
│ Python worker（app/worker/）                                          │
│  data_service.py  → DuckDB read_parquet → 行情查询与 K 线聚合        │
│  qlib_alpha158.py → 158 个 Qlib Alpha158 原始因子                    │
│  qlib_expression.py → Qlib 风格表达式解析、算子与触发求值          │
│  factor_service.py→ 因子评价、截面排名与因子轮动回测               │
│  research_service.py→ 自动研究：切分/筛选/组合/闸门/台账          │
│  live_service.py  → 可选实时 overlay（outbound TDX TCP，无监听）  │
│  ingest_service.py→ 可选收盘落库（outbound TDX TCP，写按日分区）   │
│  backfill_service.py→ 可选历史回补（显式日期范围，写按日分区）       │
└──────────────────────────────┬───────────────────────────────────────┘
                               │ 查询只读（显式开启落库时按日写入）
                               │           ┌──────────────────────────────┐
                               │ opt-in    │ TDX 上游行情主站（TCP :7709）│
                               └──────────▶│ 旧私有二进制协议，不是 HTTP   │
                                           └──────────────────────────────┘
┌──────────────────────────────▼───────────────────────────────────────┐
│ data/warehouse/2026_12_parquet（约 4.49 GiB canonical Parquet）      │
└──────────────────────────────────────────────────────────────────────┘
```

运行时不创建 HTTP 服务、不绑定 TCP/UDP 监听端口。历史行情与因子计算完全本地；**实时模式默认关闭**，只有用户点击顶部状态胶囊后，Python worker 才通过 `live_service.py` 与 vendor 的旧 Python TDX 客户端，向固定上游主站发起 TCP **出站**连接（`live_quote` / `live_quotes` / `live_ohlcv`）。实时数据只做显示 overlay，不写回仓库、不进入因子/回测。第二条可选出站是 **收盘自动落库**（默认关闭，见 [RUNTIME_INGEST.md](RUNTIME_INGEST.md)）：`ingest_service.py` 在 15:30 后拉取最新已收盘交易日，按日写入 canonical Parquet 并刷新 `asOf`；空仓库也能启动，界面进入空态。第三条是 **AI 研究**：用户保存提供商与 Key 后，由 Electron main 向其 Base URL 发起 HTTPS 请求。开发期 Vite dev server 只用于热更新。

## 2. 进程与通信

### 2.1 启动顺序

1. `app.whenReady()` 后确定行情仓库路径：`TDXVIEW_WAREHOUSE_ROOT` → 开发目录 `../data/warehouse/2026_12_parquet` → 打包资源目录 → 当前/上级目录下的 `data/warehouse/...`。
2. 创建 `BrowserWindow`（`frame: false`, 1600×980，最小 1120×720），同时 `LocalWorker.start()` 启动 `python worker/tdxview_worker.py`。
3. 渲染进程启动后通过预加载 API 请求 `health`、`factor_catalog`、`app:info`，完成启动。
4. 选中标的后并发加载 `quote`、日线 `ohlcv`、`factor_snapshot`；自选列表请求 `quotes` 或 `universe`。
5. 关闭窗口时主进程关闭 worker 的 stdin，等待其自行结束；超时则终止子进程。

### 2.2 stdio 协议

每条消息占一行 UTF-8 JSON：

```json
{"id":42,"method":"ohlcv","params":{"symbol":"CN.SH.600519","interval":"1D"}}
```

成功响应：

```json
{"id":42,"ok":true,"result":{...},"elapsedMs":104.2}
```

失败响应：

```json
{"id":42,"ok":false,"error":{"code":"INVALID_ARGUMENT","message":"..."}}
```

- `stdout` 只允许协议 JSON；诊断信息写 `stderr`，避免破坏行分帧。
- 主进程只允许白名单方法；未知方法会被拒绝。渲染进程不能指定可执行文件、任意文件路径或任意环境变量。
- 超时：普通查询 60 秒；`live_*` 90 秒；因子评价、回测与因子轮动 600 秒；`factor_research_round` / `factor_research_p2_*` 600 秒。PIT 面板需加载全历史入池标的，首次默认自动研究在本机约 170 秒；超时后仅拒绝该请求，进程继续服务。
- 单请求顺序处理；因子结果同时落盘于 `%APPDATA%/tdxview/factor-cache`（或 `app.getPath('userData')/factor-cache`），同参数下次直接命中。
- 主进程的 worker 退出后会拒绝所有待处理请求；下一次请求可自动重启。

### 2.3 方法表

| 方法 | 作用 | 主要参数 |
|---|---|---|
| `ping` / `health` | 探活、仓库统计与数据截至日 | — |
| `search` | 代码 / 简称 / 别称搜索 | `query`, `limit` |
| `universe` | 行情截面排行与筛选（涨幅、跌幅、成交额、涨速、5分钟涨幅、换手率、振幅等） | `query`, `market`, `sort`, `limit`, `offset` |
| `quotes` | 轻量批量快照（自选列表） | `symbols[]` |
| `quote` | 单标的详情（含 52 周高低） | `symbol` |
| `ohlcv` | 9 个周期的行情序列（8 个 K 线周期 + 最新交易日分时） | `symbol`, `interval`, `limit?` |
| `factor_catalog` | 158 因子目录、分类、Qlib 表达式 | — |
| `custom_factor_list` | 已登记的自研因子定义（不可变 `factorKey=OF_...@version`） | — |
| `custom_factor_register` | 校验并登记自研公式：安全检查、未来引用、数值性、warmup、公式哈希 | `id`, `version`, `name`, `hypothesis`, `formula`, `priorSign`, `horizon` |
| `factor_series` | 单标的因子历史序列 | `symbol`, `factor`, `limit?` |
| `factor_snapshot` | 单标的 8 个代表因子快照 | `symbol`, `factors?` |
| `factor_detail` | IC、分组、截面排名、方法口径（Alpha158 裸 ID 或自研 `OF_...@version`） | `factor`, `universeSize`, `window`, `limit` |
| `backtest` | 因子轮动回测 | `factor`, `horizon`, `topPct`, `costBps`, `universeSize`, `window` |
| `factor_rotation` | 错位滚动 IC/ICIR 因子选择回测；返回对齐的滚动序列与调仓记录 | `factors`, `horizon`, `topPct`, `costBps`, `universeSize`, `rollingWindow`, `topKFactors`, `signalLag`, `window` |
| `factor_research_state` | 读取 legacy 研究台账摘要、最新轮、默认参数与累计 trial | `limit?` |
| `factor_research_round` | 执行（或按 snapshot+params 幂等复用）一轮 legacy 自动研究：训练/验证/留出同时看、筛因子、rank 组合、gate 与留出回测。**不是严格 G4。** | `factors?`, `horizon`, `window`, `trainRatio`, `validationRatio`, `universeSize`, `costBps`, `topPct`, `maxCombinations`, `comboSeedCount`, `minTrainIc`, `minTrainIcir`, `minValidationIc`, `minValidationIcir`, `minHoldoutIc`, `minCoverage`, `maxCorrelation` |
| `factor_research_round_detail` | 读取某一历史轮次完整候选/闸门/回测详情 | `roundId` |
| `factor_research_p2_screen` | P2 严格 batch 第一步：只用 train+validation 筛单个因子，不返回留出日期/结果；按 manifestHash 幂等 | `factors?`, `window`, `horizon`, `trainRatio`, `validationRatio`, `universeSize`, `costBps`, `topPct`, … |
| `factor_research_p2_freeze` | 冻结本批 screened 候选；冻结后不能再改 collection，不产生留出结果 | `batchId`, `candidateIds?` |
| `factor_research_p2_reveal` | 对已冻结 candidates 一次性揭盲；同 batch 重试复用；同 snapshot 第二批拒绝 `HOLDOUT_CONSUMED` | `batchId` |
| `factor_research_p2_detail` / `factor_research_p2_list` | 只读恢复清单/screen/freeze/reveal/阶段 | `batchId?`（list 无） |
| `factor_research_p2_holdout_status` | 当前快照是否已消费留出、原因（legacy_auto / strict_reveal） | — |
| `factor_research_p2_brief` | 确定性下一步简报：最新阶段、留出消费状态、动作码与原因；不调用 LLM、不改台账 | — |
| `factor_research_p2_memory` | 只读失败记忆：由 append-only P2 批次重建的 hypothesis 分组、尝试次数、被拒 check、`doNotRepeat` | — |
| `factor_research_g0b_audit` | 只读 G0b 数据准备度审计：从仓库表清单推导退市历史/PIT ST/历史行业/可交易约束缺口，返回 `g0bReady` 与 `missing` | — |
| `factor_research_hypothesis_register` / `_list` / `_retire` / `_review` | 人工预注册假设卡：`falsify` 必填、不可覆盖、状态 `idea`；`review` 追加复核结果；只追加 `hypotheses.jsonl`，不改 gate | `hypothesisId?`/`title`/`thesis`/`factorIds`/`priorSign`/`horizon`/`falsify`/`nextCheck`；review: `outcome`/`note` |
| `live_status` | 尝试连接 TDX 上游并返回连接状态、host/port、checkedAt；失败为结构化的 `available:false` | — |
| `live_quote` | 从 TDX 上游取单个标的最新报价（同一时点覆盖现价/涨跌/开高低/昨收/量额/换手/振幅 + provenance） | `symbol` |
| `live_quotes` | 批量取实时自选报价（最多 50 个合法且不重复 symbol，按请求顺序返回） | `symbols[]` |
| `live_ohlcv` | 实时 OHLCV：`intraday` 来自 stock_tick_chart；`1m…1M` 来自 stock_kline；`quality:"LIVE"` | `symbol`, `interval`, `limit?` |
| `ingest_status` / `ingest_configure` / `ingest_run` | 收盘落库状态 / 开关（持久化）/ 立即启动；默认关闭；`ingest_run` 已有任务时 `INGEST_BUSY` | configure: `enabled`；run: `date?` |
| `backfill_status` / `backfill_start` / `backfill_cancel` | 历史范围回补状态 / 启动 / 停止；只补缺失日期；与 `ingest_*` 共用 writer lock | start: `start`, `end`, `datasets?`, `symbols?` |
| `evaluate_expression` | 当前周期上的 Qlib 表达式求值与触发检测 | `symbol`, `interval`, `expression` |

`universe` 的 `sort` 固定白名单：`amount`、`volume`、`change_desc`、`change_asc`、`price_desc`、`price_asc`、`symbol`、`turnover_desc`、`amplitude_desc`、`speed_desc`、`gain5m_desc`。`speed_desc` 是最后一根 1 分钟线相对上一分钟的涨速，`gain5m_desc` 是相对 5 分钟前（倒数第 6 根）的累计涨幅；二者由 `DataService._intraday_momentum()` 对最新交易日全市场分钟线用窗口函数计算，并按 worker 进程缓存。`turnover_desc` 优先用 `SHORT_TURNOVER`，缺失时回退报价换手率。

### 2.4 安全边界

- 生产构建的 `index.html` 注入 CSP：`default-src 'self'; script-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'self'; form-action 'none'`。
- `webPreferences`：`contextIsolation: true`、`nodeIntegration: false`、`sandbox: true`。预加载脚本只暴露白名单函数。
- `setWindowOpenHandler` 拒绝新窗口；`will-navigate` 阻止离开当前页面；`will-attach-webview` 阻止嵌入。
- 权限请求与检查一律拒绝（不申请摄像头、麦克风、剪贴板、通知等权限）。
- 所有渲染进程输入在 worker 侧再次校验：标的必须匹配 `^CN\.(SH|SZ|BJ)\.\d{6}$`；SQL 使用参数占位且排序字段为固定映射；周期、因子 ID、回测参数均有白名单/范围检查。
- 实时通道：worker 的 `LiveService` 使用 vendor 包 `app/worker/opentdx`（从 Git 历史恢复的旧 `opentdx` 0.2.4；MIT）直接 `socket.connect()` 到 `const.py` 的 `mac_hosts`（当前 3 个 MAC 行情主站，:7709），无用户可控 URL、无监听端口；`live_quotes` 最多 50 只、`live_ohlcv` 周期/limit 白名单，读取后只返回重组的数值字段。渲染进程 CSP 和 `connect-src 'none'` 均不变。实时结果只存前端内存 overlay，不写回 Parquet / factor-cache / research ledger。
- 数据默认只读：worker 的查询连接只读 Parquet；只有显式开启「收盘自动落库」或点击「立即落库最新收盘日」时，`IngestService` 才向仓库写入**已收盘**的按日分区（临时文件 + `os.replace`，成功后 `DataService.refresh()`），并写 `ops/runtime_ingest/` 的 pending/completed 标记。其它可写内容为 `userData/factor-cache` 的派生结果缓存、`userData/factor-research` 的研究台账、`userData/ingestion/state.json`（开关/最近运行）、`userData/llm-config.json`（AI 研究配置与加密 Key）、渲染层 `localStorage` 和用户主动触发的 PNG/CSV 保存对话框。空仓库用 canonical schema 的零行视图启动（`health.hasHistory=false`），渲染层进入空态而不是发起历史查询。
- AI 研究的 LLM 出站只在 main 的 `callLlm()` 和 `discoverLlmModels()` 中发生：Base URL 仅允许 https（或 localhost/127.0.0.1 的 http），禁止内嵌账号密码；模型名、提供商 ID 与 messages/tools 形状受校验；provider 响应只取 content/tool_calls/usage 等字段。一个用户可配置多个 OpenAI 兼容提供商，每个提供商有独立 Base URL、模型列表、可选环境变量后备和独立 Key；Key 仅 main 读取，系统 `safeStorage` 可用时加密写入 `userData/llm-config.json` v2（不可用时明确提示本机文件保存）。`llm:get-config` 只返回 `keyMasked`/`keySource` 等公开字段，不返回 Key。完整边界见 [AGENT_AND_ROTATION.md](AGENT_AND_ROTATION.md)。
- Electron 启动参数中的 `ELECTRON_RUN_AS_NODE` 在本环境会被某些宿主（包括当前 Harness）设置为 1，使 `electron.exe` 退化成 plain Node。`npm start` / `npm run dev` 统一经 `scripts/launch-electron.cjs` 启动，在 spawn 前删除该环境变量；自动化脚本也显式删除。

## 3. 渲染层

### 3.1 组件

- `TopBar`：品牌、标的搜索、唯一的主导航（`图表 / 因子库 / 因子轮动 / 自动研究 / AI 研究`，共 5 项，`aria-current="page"` 标出当前项）、数据状态胶囊（`本地快照` ↔ `实时行情` 的 `aria-pressed` 按钮）、快照、设置、窗口控制。主导航的 key/文案来自 `src/lib/navigation.ts` 的 `PRIMARY_NAV`；`策略测试` / `数据仓库` 是图表工作区的底部研究面板，只由 `BottomDock` 页签切换，不再重复出现在顶栏。
- `WatchlistPanel`：自选 + 7 个截面榜（涨幅、跌幅、涨速、5分钟涨幅、成交额、换手率、振幅，各取前 100 只）；标题下的 8 个页签（`LEFT_PANEL_TABS`）是列表类型的唯一切换器，列头/行指标随榜单变化，点击行切换图表标的，星标加入自选。原左侧 `IconRail` 已删除：它的 8 个列表按钮与这里重复，因子/数据/设置三个按钮与 `TopBar` 重复。
- `ChartToolbar` + `ExpressionMenu` + `ChartPanel` + `TradingChart`：周期（含 `分时`）、4 种图表样式、指标弹层、Qlib 表达式图层管理、画图工具与图例。
- `RightSidebar`：报价统计、52 周区间、单标的 Qlib 因子快照。
- `BottomDock`：因子速览、策略测试、数据仓库三个页签（`DOCK_TABS`，`data-dock-tab` 标出 key）。因子速览里的 6 张分类卡片、右栏的 8 张因子卡片、策略测试的「查看当前因子」是带因子 ID 的上下文深链，不属于主/次导航。
- `SearchModal`、`FactorLabModal`、`FactorRotationModal`、`ResearchModal`、`AgentModal`、`LlmSettingsModal`、`SettingsModal`。
- `FactorRotationModal`：参数面板、滚动 IC / 滚动 ICIR 双图（16 个候选可点图例显隐）、轮动净值、48 期调仓记录和方法说明。
- `ResearchModal`：顶部 `StrictResearchPanel` 展示 P2 严格批次（仅 train/validation 预筛 → 人工冻结 → 二次确认后一次性揭盲；显示当前快照是否已消费留出）；下面是旧的 Legacy 自动研究参数、台账历史、轮次摘要、候选表（点击展开逐项 gate 与留出回测）、时间切分和方法展示；首次打开自动跑默认 legacy 一轮，顶部导航 key 为 `research`。
- 实时 overlay：app 内存维护 `liveQuotes` map；当前标的和 `自选` 列表每 15 秒用 `live_quote` / `live_quotes` 刷新；`ChartPanel` 另以 `live_ohlcv` 先本地后实时，15 秒刷新；失败移除实时层并回退本地快照。`RightSidebar` 在实时时显示“实时 · HH:MM:SS”，并明确因子快照来自本地 `asOf`；`WatchlistPanel` 仅 `自选` 页签显示实时 footer，其它 7 个截面榜仍是本地快照。
- `AgentModal` + `LlmSettingsModal` + `agentTeam.ts` + `agentTools.ts`：多角色 LLM 研究团队、当前模型选择、团队协作卡片、9 个只读工具 schema 与执行器；`agentTeam.ts` 负责负责人路由、角色独立上下文/工具子集/预算、侦探→验证→红队交接、最终综合与计划解析；工具通过 `window.tdxview.request` 调本地 worker，LLM 通过 `window.tdxview.llm.chat` 由 main 转发。渲染层自身不能发网络请求。`LlmSettingsModal` 用原生 `<dialog>`（`showModal()`）展示提供商列表/编辑器，包括只写 Key 预览与更换/清除、环境变量后备、模型发现和当前模型切换。

### 3.2 图表

- Lightweight Charts 5.4.0；`createChart()` 的容器在 React 中以独立挂载节点存在，避免重渲染影响 canvas。
- 价格图与成交量共用主 pane：成交量独立 `volume` 价格轴，`scaleMargins: { top: 0.82, bottom: 0 }`，主价格轴 `bottom: 0.2` 留出空间；成交量为红涨绿跌（A 股习惯）。
- 辅助 pane：MACD、RSI、KDJ、ATR 各自一个 `chart.addPane()`；主 pane 与副 pane 通过 `setStretchFactor` 保持高度。
- 悬停图例通过 `subscribeCrosshairMove` 更新 React 状态（不重建图表）；指标值同步显示当前 bar 的数值。
- 时间：日/周/月线传 `YYYY-MM-DD`；分钟周期把上海墙上时间编码为 UTC epoch，并使用自定义 tick/formatter，保证跨机器时区显示一致。
- 分时：`interval=intraday` 时后端只保留当前标的最新交易日 240 根 1 分钟线，在每根 bar 上附带 `average`（累计 `last_price × volume / 累计 volume` 的估算均价），`meta.prevClose` 取上一交易日日线收盘；前端固定用收盘价线（白色）、均价线（黄色）、昨收虚线（灰色），忽略普通均线/副图指标并禁用指标菜单，成交量覆盖层保留。`fitContent()` 显示整日。通用指标在切回其他周期后恢复。
- 实时分时：`live_ohlcv(intraday)` 用上游 tick chart 的分钟 `price`/`avg`/`vol`；tick 成交量单位是手，×100 换为股，`average` 用上游累计均价，`meta.prevClose` 取上游日线倒数第二根收盘，`meta.tradeDate` 取最后一根日线日期。实时多分钟/小时 K 线把上游“周期结束”时间标签平移回周期起始（1/5/15/30/60 分钟）以与本地坐标一致；`meta.quality="LIVE"` 表示可能仍有未完成 bar。
- 初始可见区间：日线最多 210 根、分钟 150 根、分时显示全部 240 根；用户可缩放/拖拽，时间轴右偏移 7。
- `TradingChart` 在数据、样式、指标集、区间或标的变化时重建；`ResizeObserver` 调整宽高。
- 指标：SMA/EMA/BOLL/RSI/MACD/KDJ/ATR/VWAP 均在前端 TypeScript 中计算；RSI/ATR 使用 Wilder 平滑。
- Qlib 表达式图层：`evaluate_expression` 在当前标的、当前周期的 bars 上计算；`curve` 为独立副图 LineSeries（布尔表达式为 0/1 阶梯线），`points` 用 `createSeriesMarkers` 在触发 K 线下方画圆点，`range` 由 SVG 覆盖层把连续触发的 K 线画成半透明背景带。三者均可与 K 线、指标副图、画线共存。
- 表达式图层只在结果自带的 `symbol` / `interval` / `expression` 与当前图一致时绘制，避免切换标的时短暂叠加旧结果；隐藏/删除/编辑图层会使对应旧请求失效（按 layer id + token 判断）。
- 表达式面板最多保存 6 层；可见曲线每层新增一个 pane，点位渲染每层最多取最近 400 个触发点，区间覆盖层只画当前可见逻辑范围相交的段。
- 排行：`WatchlistPanel` 根据 `LeftPanel` 切换标题、副标题、最后一列指标与数值格式；`data-metric-value` 暴露原始排序值。涨速 / 5 分钟涨幅行返回 `speedPct` / `change5mPct` / `lastMinuteAt`，非分钟指标行保持 null。
- 因子轮动：`FactorRotationModal` 首次打开自动用默认参数调用 `factor_rotation`；params 的 `signalLag` 最小 2。图表来自 `rolling.dates` / `rolling.factors[*].ic|icir`；`periods` 倒序展示；默认显隐 `timesSelected` 最多的前 5 个因子。后端结果同时使用内存和 `userData/factor-cache` 磁盘缓存。
- 自动研究：`ResearchModal` 打开时 `factor_research_state` → 若无历史轮次则自动调用 `factor_research_round` 默认参数。`research_service` 仅复用 `FactorService._sample/_factor_vector/_hold_label`：训练/验证/留出按日期切分且段间 purge=horizon+1；单因子方向仅用训练窗；等权 rank 组合来自训练窗 seed；gate 含 IC/ICIR/覆盖率/相关去重/组合胜过最佳成员/留出扣费 Top 多头超额。`factor-cache` 兄弟目录 `userData/factor-research/ledger.json` 保存最近 16 轮完整结果，`events.jsonl` 追加轮次事件；`roundKey` 幂等，同 snapshot+params 复用且不重复计 trial。**自动研究无 LLM 调用、不自动晋级到轮动/策略池。**
- LLM 研究团队：负责人先只读路由（`quick` 或 `team` JSON 计划）；team 依次运行 Scout（候选检索）、Validator（工具取证）、Red Team（反方审查）和 Lead（综合）。每个角色独立 system prompt、消息上下文、工具子集与调用预算（Scout 3轮/6次、Validator 4轮/10次、Red Team 2轮/3次、Quick 5轮/12次，团队总预算约最多 11 次模型调用）。数字必须来自工具结果；红队判决 downgrade/reject 时综合必须降级；legacy 自动研究不得写成严格 G4。工具输出压成紧凑 JSON（长结果截断 40000 字符），UI 用团队角色卡片显示状态、参数、摘要与可折叠结果。API Key 不进入对话/日志/渲染层；`llm:update-provider` 的 `apiKey` 为空不会改旧 Key，`clearKey` 才清除。`llm:test-provider` 发一条“只回复 OK”的短请求；`llm:discover-models` 调提供商 `/models`（GET，30s 超时），只把最多 200 个 ID 返回渲染层。`AgentModal` 的下拉框按提供商分组选择当前模型；`llm:select-model` 持久化。

### 3.3 画图

- 工具：趋势线、水平线、垂直线、矩形、撤销、清空。
- 点位以 `{logical, price}` 存储：`logical` 是图表时间轴的逻辑索引，缩放/平移后保持锚定；价格用主价格轴反算。
- 覆盖层是绝对定位 SVG，仅工具激活时接收指针事件；`Esc` 取消当前未完成的两点画线并回到光标。
- 画线按 `symbol:interval` 分区保存到 `localStorage["tdxview.drawings.v1"]`，最多保留 140 条/分区。
- 屏幕快照：主进程 `dialog:save-png` 调用 `webContents.capturePage()`，写入用户选择的位置。

### 3.4 本地状态

| localStorage key | 内容 |
|---|---|
| `tdxview.symbol.v1` | 最近标的 |
| `tdxview.interval.v1` | 最近周期 |
| `tdxview.chartStyle.v1` | K 线样式 |
| `tdxview.indicators.v1` | 指标开关 |
| `tdxview.favorites.v1` | 自选列表 |
| `tdxview.drawings.v1` | 画线记录 |
| `tdxview.expressionLayers.v1` | Qlib 表达式图层定义（id/name/expression/display/color/visible） |
| `tdxview.liveMode.v1` | 是否开启实时 overlay（默认 `false`；不保存任何实时数据） |

这些状态不离开本机；程序目录中的 `app/build/icon.*` 只是应用图标。

## 4. 主进程 IPC

| 通道 | 说明 |
|---|---|
| `tdx:request` | 仅转发白名单 worker 方法 |
| `app:info` | 版本、Electron/Chrome/Node、仓库路径、是否打包 |
| `window:minimize` / `window:toggle-maximize` / `window:is-maximized` / `window:close` | 无边框窗口控制 |
| `window:maximized`（主→渲染） | 最大化状态变化 |
| `dialog:save-png` | 保存当前窗口 PNG 快照 |
| `dialog:save-csv` | 保存 UTF-8 BOM CSV（因子截面导出） |
| `shell:open-data-folder` | 用系统文件管理器打开当前仓库目录 |
| `llm:get-config` | 读取提供商公开视图（`keyMasked`/`keySource`，不回传 Key）、当前模型与预设清单 |
| `llm:add-provider` / `llm:update-provider` / `llm:remove-provider` | 新增（预设或自定义）；修改名称/Base URL/环境变量/模型/Key；删除（至少保留一个）；Provider ID 创建后不可改 |
| `llm:select-model` | 选择当前提供商与模型；下一次请求生效 |
| `llm:test-provider` / `llm:discover-models` | 向指定/当前提供商发测试请求；GET `/models` 做模型发现（只返回模型 ID，不直接写入配置） |
| `llm:chat` | 使用当前提供商/模型与 Key 发起带 tools 的 OpenAI Chat Completions 请求 |

## 5. 数据查询实现要点

- 启动时创建 6 个 DuckDB 视图：`v_bars`、`v_minutes`、`v_quotes`、`v_metrics`、`v_instruments`、`v_trading_day`；再用 `v_turnover` 汇总 `SHORT_TURNOVER` / `ACTIVITY` / `VOL_RISE_SPEED`，进而建立 `v_universe`。`v_bars` 固定过滤 `freq='1d'`（新的 canonical 契约允许多存 5m base；当前 5m 仍为 0 行）。
- 日线原样映射 1d `md.bar`；周/月线按 pandas Period（`W-FRI` / `M`）聚合，标签取周期内最后一个真实交易日。
- 分钟周期一次读取所选窗口内的 1 分钟线，在 pandas 中按 240 个交易分钟槽分组：`bucket = floor(slot / N)`，所以 1 小时为 09:30–10:29、10:30–11:29、13:00–13:59、14:00–14:59 四根，午休不会错位。
- 分时 `intraday` 复用同一分钟读取路径，但只保留当前标的在窗口内的最新交易日（为 240 根）；分时均价为累计 `last_price × vol_shares` / 累计 `vol_shares`，并从 `v_bars` 取上一交易日收盘作为 `meta.prevClose`。`meta.averageMethod` 明示这是估算均价（分钟线无成交额）。
- 分钟成交量 = `volume × volume_multiplier`（从“手”换算为“股”）；分钟 `amount` 目前为空，不用它计算 VWAP 指标——前端 VWAP 由典型价加权计算。
- 查询缓存：worker 的 `OrderedDict` 缓存最近 24 个 `(symbol, interval)` 的 OHLCV；报价详情另缓存 52 周统计；`_intraday_momentum()` 的结果（约 5.6k 行的涨速/5分钟涨幅）单独缓存。仓库数据是静态快照，因此缓存不设 TTL。
- 因子研究统一使用 `DataService.load_research_panel(universe_size)`：按当日 `amount` 重建历史 PIT 前 N 样本池，复用现有 HFQ 除权链（成交量反向、成交额不变），先在完整历史上算因子/标签，再按当日入池行做横截面评价。`_sample` 同时保留 `full_frame` 与 `frame`，并用 `_row_id` 对齐；缓存 schema 与 roundKey 都带 `dataVersion=rd_hfq_pit_amount_v1`，旧口径缓存/轮次不会复用。
- `factor_detail` 计算全部历史 HFQ 因子向量并按日截面评价（内存 + 磁盘缓存）；结果带 `dataVersion`、`universeRule` 与残余偏差说明。
- `factor_rotation` 使用同一 PIT 样本与 `_hold_label`；对每个候选因子只计算 `window + rollingWindow + signalLag + 5` 个有效日的 IC 尾部，再以 `rolling(min_periods=window)` 得滚动 IC/均值与 ICIR。每个调仓日 `dt` 的因子排序只读取 `valid_dates[dt - signalLag]` 的 cutoff 值（`Series.asof`），然后复合截面百分位排名做多。结果包含对齐滚动数组、periods、equityCurve、factorUsage 和方法字段。
- `factor_research_round` 默认池仍为 26 个跨类别 Alpha158 因子，也可接受已登记的 `OF_...@version` 自研因子；切分、purge、闸门、台账规则不变，`roundKey` 额外包含数据版本与因子定义指纹。结果与拒绝原因进 ledger，研究失败不算异常。仓库仅含当前上市标的，退市/ST/涨跌停/行业市值等残余偏差仍在结果中声明。
- `custom_factor_service.CustomFactorService` 在 userData 的 `custom-factors/registry.json` 保存不可变自研因子定义；`custom_factor_register` 校验安全表达式、未来引用、数值性与 `expression_warmup`，求值复用 `qlib_expression` 并按 full-window warmup 遮罩早期行。`FactorService` 统一解析 Alpha158 裸 ID 与 `OF_...@version`，现有 `factor_detail`/`backtest`/`factor_rotation`/`research_round` 因而可混用两类因子。
- `live_service.LiveService`：惰性导入 vendor 的 `TdxClient` 并连接 `TdxClient.q_client()`（MAC hosts :7709）；同一连接复用心跳，出错断开并重连/重登一次；`live_quote` 的涨跌/振幅由 close/high/low/prev_close 计算，`tradeDate` 不从系统日期推断；`live_ohlcv` 的 `1m/5m/15m/30m/1h` 时间戳从周期结束平移至起始（上游 10:50 的 5 分钟 bar → 10:45），日/周/月不变；分钟量以本地/上游对比确认：日 K 的 vol 已是股，tick 的 vol 是手需 ×100。完整字段/边界见 [LIVE_MARKET.md](LIVE_MARKET.md)。
- 数据库 K 线聚合：`schema/warehouse_views.sql` 提供 `md.bar_1m / 3m / 5s / 10m / 15m / 30m / 60m / 1w / 1mo / 1q / 1y` 与统一入口 `md.bar_all`；物理只存 1d / 5m base、分时点、秒级逐笔。工作台 UI 的 `ohlcv` 仍使用上面的 Pandas 聚合，`md.bar_all` 供离线 DuckDB 查询；详见 [DATA.md](DATA.md)。`live_service.second_transactions()` 分页读取秒级逐笔，供 `tools/ingest_second_ticks.py` 按需写 `md.trade_tick`。
- 因子轮动缓存：`FactorService._rotation_cache` 保留最近 4 个结果；磁盘 `factor-cache/rotation-*.json` 跨重启有效（静态仓库）。

## 6. 无监听端口与出站边界

- 主运行链路不调用 `listen()`、不建 HTTP / WebSocket server。历史行情只走 stdin/stdout；出站只有两类且均为用户主动开启：① main 的 `fetch()` 向用户配置的 LLM 地址（保存 Key 并发起对话后）；② worker 在实时开关打开后经 Python TDX 客户端连接固定 `mac_hosts` 的 TCP（`socket.connect()`，无 `listen`）。`config` 里的 hosts 不是用户输入，渲染层始终是 `connect-src 'none'`。
- 旧 `cpp_server` 与旧文档已移到 `legacy/`，`tdx_server.exe` 等构建产物已删除，没有 npm 脚本可启动旧服务。
- 开发 / 测试工具可能临时使用本机端口（`npm run dev` 的 Vite 5173、`npm run test:e2e` 的 Chromium DevTools 与本地 mock LLM）；它们不在生产启动路径中，也不承载行情服务。
- 默认测试不调用任何 `live_*`，不连接上游；真实网络冒烟脚本 `app/scripts/live-smoke.py` 需显式运行，不进入默认离线测试。
