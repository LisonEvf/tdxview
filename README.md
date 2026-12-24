<div align="center">
  <img src="app/build/icon.png" width="88" alt="TDXView icon" />
  <h1>TDXView</h1>
  <p><strong>A 股本地行情与因子研究工作台</strong></p>
<p>TradingView 风格图表 · Microsoft Qlib Alpha158 · 因子轮动 · 自动研究 · AI 因子研究 Agent 团队 · 本地回测</p>
  <p>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-22c55e?style=flat-square" alt="License: MIT" /></a>
    <img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0ea5e9?style=flat-square" alt="Platform: Windows 10/11 x64" />
    <img src="https://img.shields.io/badge/Electron-45-47848f?style=flat-square&logo=electron&logoColor=white" alt="Electron 45" />
    <img src="https://img.shields.io/badge/React-19-61dafb?style=flat-square&logo=react&logoColor=black" alt="React 19" />
    <img src="https://img.shields.io/badge/Python-3.12-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.12" />
    <img src="https://img.shields.io/badge/local--first-offline%20by%20default-8b5cf6?style=flat-square" alt="Local-first" />
  </p>
</div>

![TDXView 主工作区：图表、自选列表、截面排行榜、报价与 Alpha158 因子快照](docs/screenshots/main-workspace.png)

## 把 A 股行情与因子研究，装进一张桌面

**TDXView** 是一款本地优先的 A 股量化研究桌面应用：把看盘、画图、因子评价、因子轮动、自动研究、策略回测，以及一个能调用本地数据的 LLM 多 Agent 研究团队，收进同一个 Windows 客户端。

不用搭服务器，不用开浏览器标签页，也不用来回导出 CSV。历史行情从本机 Parquet 仓库经 DuckDB 直接读取，界面与 Python worker 通过 stdin/stdout 交换 JSON；默认离线可用，网络能力全部是显式可选。

| 5,583 只标的 | 725 个交易日 | 158 个 Alpha158 因子 | 9 个图表周期 | 4 个 LLM 角色 / 9 个只读工具 | 0 个本地服务端口 |
|:---:|:---:|:---:|:---:|:---:|:---:|
| 日线 + 240 点/日分钟线 | 2023-12-21 → 2026-12-18 | Qlib 0.9.7 原始定义 | 含最新交易日分时 | 全部读本机数据 | 生产运行不开服务器 |

## 为什么是 TDXView

- **一间桌面上的因子研究室。** 图表、因子库、因子评价、轮动、自动研究、回测不再各自为战：看到一个因子，就能看它的历史 IC、当前截面排名，再把它放进组合里验证。
- **158 个 Alpha158 因子，不用先装 Qlib。** 完整日频原始特征定义 + Qlib 表达式 + 中文说明；用 NumPy / Pandas 在本地数据上计算，不依赖 Qlib 运行时。
- **回测有「错位」，研究有闸门。** 因子轮动只用截止日之前已知的 IC；自动研究强制训练 / 验证 / 留出隔离和扣费留出回测，失败原因也留档。
- **LLM 团队负责分工和质疑，证据来自本地。** 可选接入 OpenAI 兼容模型；负责人、因子侦探、验证工程师、红队各有独立上下文与只读工具预算，每个数字都能回看是哪个角色、哪次工具调用取得的。
- **本地优先，边界透明。** 渲染进程沙箱 + `connect-src 'none'`，生产运行不监听端口；实时行情与 LLM 出站均由你主动开启。
- **可选实时行情，不污染研究。** 顶部一键切到 TDX 上游实时 overlay：当前标的、自选与图表约 15 秒刷新，失败明确回退本地快照。

## 图表工作区

从一根 K 线开始，到能画、能测、能复盘的一整套工具。

- **周期与样式**：最新交易日分时（240 根 1 分钟线、价格线 / 均价线 / 昨收虚线）+ 1分 / 5分 / 15分 / 30分 / 1时 / 日 / 周 / 月；K 线、空心 K 线、收盘线、面积图；滚轮缩放、拖拽、十字光标、OHLCV 动态图例、成交量覆盖层。
- **指标与显示**：MA5/10/20/60、EMA20、BOLL、VWAP、成交量、MACD、RSI、KDJ、ATR 共 12 个指标，参数可直接调整并持久化；4 个内置指标模板（默认 / 趋势跟随 / 震荡 / 波动率）+ 自定义模板；线性 / 对数 / 百分比坐标；不复权 / 前复权 / 后复权；同周期同复权的「对比叠加」。
- **画图与布局**：趋势线、水平线、垂直线、矩形、文本、斐波那契回撤（7 档）、测量（价差 / 涨跌幅 / 根数）；选中对象后可改色、改字、删除；单图 / 四宫格；K 线回放（逐根、播放暂停、1/2/5 根每秒、滑块跳转）。
- **榜单与提醒**：自选 + 7 个截面榜（涨幅、跌幅、涨速、5分钟涨幅、成交额、换手率、振幅，各取前 100）；`Ctrl+K` 按代码、简称或别称搜索；8 种价格 / 指标预警，边沿触发，应用内 toast + 系统通知。
- **Qlib 表达式图层**：直接在图上运行 `ROC20`、`Mean($close, 5) / $close`、`(ROC20 > 1.05) & (RSQR20 > 0.7)`；支持 30+ Qlib 算子和 158 个内置因子 ID，结果可画成**曲线 / 触发点 / 触发区间**，最多 6 个可持久化图层，未来引用会被显眼标记。
- **导出**：保存当前图表 PNG；因子截面排名导出 UTF-8 BOM CSV（Excel 直接打开中文不乱码）。

| 分时图 | Qlib 表达式图层 |
|:---:|:---:|
| ![分时图：价格线、均价线与昨收虚线](docs/screenshots/intraday-timeshare.png) | ![Qlib 表达式图层：触发区间 + 因子曲线 + 触发点](docs/screenshots/expression-layers.png) |
| 分时价格线、均价线与昨收虚线 | K 线上直接叠加因子曲线、触发点与触发区间 |

## 因子实验室

内置 **Microsoft Qlib Alpha158** 的日频原始特征定义：**158 个因子、6 个类别** —— K 线形态 9、价格结构 4、动量与超买超卖 55、趋势与回归 30、波动与相关 25、量价与成交 35。

![因子实验室：ROC20 的 RankIC、ICIR、五分组收益、累积 IC 与最新截面排名](docs/screenshots/factor-lab.png)

- 每个因子都带 Qlib 表达式、中文解释和分类；支持按 ID、标题、描述或表达式搜索。
- 因子评价一眼看完：RankIC 均值、ICIR、IC 胜率、五分组次日收益、多空日均、覆盖率、IC 累积曲线、最新截面排名，以及当前标的的因子历史曲线。
- **策略测试**把因子变成组合：做多 Top 10% / 20% / 30%，5 / 10 / 20 个交易日调仓，0–40bp 往返成本，对比等权基准，给出累计收益、年化收益、超额、最大回撤、夏普、信息比率和净值曲线。

| 策略测试 | 因子轮动 |
|:---:|:---:|
| ![策略测试：因子 ROC20 的净值曲线、指标与最新持仓](docs/screenshots/strategy-tester.png) | ![因子轮动：滚动 IC / ICIR 双图、轮动净值与每期选因子记录](docs/screenshots/factor-rotation.png) |
| 单因子横截面轮动回测与等权基准 | 滚动 IC / ICIR 与「错位」因子选择回测 |

## 因子轮动与自动研究

### 因子轮动：让「最近还好用吗」有图有数

IC / ICIR 不是常数。**因子轮动**把一组候选因子的日度 RankIC 做成滚动 IC 与滚动 ICIR 趋势图，再按每个调仓日的**截止日（cutoff）之前**的指标选因子、合成截面排名、做多头部股票并扣除成本——不让「今天的 IC」偷偷决定「过去的仓位」。调仓表中每一期都同时列出调仓日、IC cutoff、选中因子与当时的滚动指标，方便逐期复核。

### 自动研究：一轮可复现的因子实验

**自动研究**是确定性的研究引擎，不依赖 LLM：训练窗决定单因子方向并生成等权 rank 组合，验证窗做筛选与去冗余，留出窗只做最终闸门与扣费回测。训练 / 验证 / 留出之间强制 purge，避免标签窗口重叠；每项 check 的数值、阈值与通过情况都可见，所有候选（包括失败项）都会写入研究台账。相同快照 + 参数再次运行会复用结果，不重复计 trial。

> 用 `rd_hfq_pit_amount_v1` 口径重跑默认 `2026-12-18` 快照：**37 个候选、7 个通过自动闸门（5 个单因子 + 2 个组合）**。这只是内置自动闸门通过，不是人工验收，更不是可交易信号；该快照的留出窗已被这次自动轮次查看，不能再当独立留出。每个失败原因都留在台账里。

![自动研究：旧口径截图，37 个候选、0 个通过闸门；当前自动闸门结果见正文](docs/screenshots/auto-research.png)

<details>
<summary>看一条候选的逐项闸门与留出回测</summary>

![自动研究候选详情：分段 IC、逐项闸门与留出回测](docs/screenshots/auto-research-detail.png)

</details>

### 一键自动决策：从「挖因子」到「用因子」只点一次

自动研究页左侧新增「一键自动决策」按钮。一次触发会顺序完成：

1. **挖因子**：用当前候选池与参数运行一轮自动研究（同一快照+参数会复用既有轮次）；
2. **筛方向**：只取通过自动闸门的候选中的**正向成员**送入因子轮动；负向因子不会被偷偷翻成正向使用，没有正向成员时会明确停在「暂不启用」；
3. **用因子**：自动按同一持有期 / Top 多头比例 / 成本 / 窗口运行错位轮动，取最新调仓期（IC cutoff 滞后 2 日）实际选中的因子；
4. **给结论**：在页面顶部弹出 `use` / `cash` / `observe` / `blocked` 四类明确决策之一，并列出挖因子结果、送轮动因子、选中因子（含滚动 ICIR）、历史超额/最大回撤与下一次重算条件。

![一键自动决策：一次触发完成研究、轮动与明确结论](docs/screenshots/auto-decision.png)

它仍使用 legacy auto 研究轮次（已看过留出，不是严格 G4），只产出研究决策，不自动下单、不生成个股持仓；G0b 未 ready 与退市/停牌/历史 ST/完整交易约束缺口会直接写在决策卡上。需要严格留出时仍用 P2 批次。

### 严格研究批次（P2）：先预筛，再冻结，最后只揭一次留出

自动研究（legacy auto）看过的留出不能再用。严格面板把流程拆成不可跳过的三步：**screen（只用训练 + 验证）→ freeze（冻结候选与参数）→ reveal（只揭一次当前快照的留出）**；同一快照第二次 reveal 会被 `HOLDOUT_CONSUMED` 拒绝，所有事件追加写入带哈希链的证据台账。

![严格研究批次：预筛、冻结、留出消费警告与候选约束诊断](docs/screenshots/strict-p2.png)

- **默认统计闸门**：训练/验证 IC、ICIR、覆盖率、扣费 Top 多头超额，以及验证窗 block bootstrap 5% 下界 > 0、全体候选 HAC p 的 BH q ≤ 0.10、去冗余。DSR、CSCV PBO、短样本 CPCV 都只是诊断，不进入 gate。
- **可交易性约束**：按板块标准比例估算涨停买 / 跌停卖候选；提供 entry 受限、exit 跌停顺延、跌停再跌一档压力等影子诊断并可勾选 `requireTradability` 纳入正式 gate。当前 `G0b` 仍显示未就绪：退市历史、PIT ST、历史行业与完整交易约束缺失；规则未知的 ST/退 行在约束回测中保守剔除，默认正式 gate 不启用该可选门槛。
- **人工假设卡与失败记忆**：假设卡只能预注册，复核结论只能追加（`still_open` / `supported` / `falsified` / `inconclusive`）；到期的卡会在面板提示，可由后台 watcher 发系统通知。每轮严格批次可带 `hypothesisId` 追溯，失败/尝试记忆也回带该 ID。
- **后台提醒**：Electron 主进程只读轮询快照 `asOf`；新快照或到期假设卡可发系统通知（可在设置页分别开关），点击通知聚焦主窗口并打开自动研究面板。它不自动运行 screen/freeze/reveal，也不消费留出。

## AI 因子研究 Agent 团队（可选）

接入**任意 OpenAI 兼容 Chat Completions 服务**（内置 DeepSeek、OpenAI、Moonshot Kimi、智谱 GLM 预设，也可添加自定义或本地网关）。不配置 API Key 时，应用不会发出任何 LLM 请求。

它不是单个聊天机器人，而是一个 **LLM 多 Agent 团队**：研究负责人先分派任务 → 因子侦探检索 158 个 Alpha158 与已登记自研因子 → 验证工程师用本地工具查 IC/ICIR、回测和轮动 → 反方审稿人检查口径、过拟合与证据缺口 → 负责人综合成“结论 / 团队依据 / 风险与限制 / 你现在应该做什么”。每个角色有独立上下文、工具子集与调用预算，界面逐角色展示工具参数、结果摘要和判决。

团队有 **9 个本地只读工具**——`search_factors`、`get_factor_detail`、`run_factor_rotation`、`run_factor_backtest`、`get_symbol_factor_snapshot`、`get_factor_series`、`get_universe_ranking`、`search_symbols`、`get_research_state`——先取证，再回答。所有行情、因子与回测计算仍在本机 worker 完成。

- 多提供商管理：每个提供商独立保存 Base URL、模型列表与 API Key；支持获取可用模型（`GET /models`）、测试连接与切换当前模型。
- API Key 只写不回显：界面只显示脱敏预览，系统 `safeStorage` 可用时加密保存；Key 由主进程使用，不进入渲染层、不写日志。网络请求只从 Electron main 发往你配置的服务。
- 工具只有只读能力：没有 shell、文件系统、任意 HTTP 或下单工具。你的问题与工具返回摘要会发给所选 LLM 服务商，请不要在提问里放入敏感信息。

| AI 因子研究 Agent 团队 | 模型提供商设置 |
|:---:|:---:|
| ![AI 因子研究 Agent 团队：负责人分派、侦探检索、验证取证、红队审查](docs/screenshots/ai-agent.png) | ![模型提供商设置：多提供商、只写 Key、模型发现与切换](docs/screenshots/llm-provider-settings.png) |
| 多角色协作，逐角色展示工具证据与红队判决 | 多提供商、只写 API Key 与模型发现 |

## 可选实时行情

顶部状态胶囊默认显示 **本地快照**。点一下切换到**实时行情**：Python worker 通过 TDX 上游 TCP 取当前标的报价、自选股批量报价、分时与各周期 K 线，约每 15 秒刷新；失败时明确显示并回退本地快照。

实时行情是**只读显示 overlay**：不写回 Parquet，不改变 `asOf`，不进入因子快照、因子轮动、自动研究或回测输入；7 个截面榜与搜索仍使用本地快照。它只是「想瞄一眼最新盘面」时的可选项，不是历史数据的替代品。

![实时行情：可选 TDX 上游 TCP，自选、报价与图表由实时 overlay 更新](docs/screenshots/live-market.png)

<details>
<summary>实时分时：午休时仍固定 4 小时横轴</summary>

![实时分时固定 240 个交易分钟宽度](docs/screenshots/live-intraday-4h.png)

</details>

<details>
<summary>更多界面截图：表达式编辑、5 分钟涨幅榜与指标菜单</summary>

| 表达式编辑器 | 表达式图层管理 |
|:---:|:---:|
| ![表达式编辑器：输入表达式并实时校验](docs/screenshots/expression-editor.png) | ![表达式图层管理：最多 6 个可持久化图层](docs/screenshots/expression-manager.png) |
| 保存前先试算并校验语法 | 每个图层独立显隐、改色、编辑、删除 |

| 5 分钟涨幅榜 | 指标菜单 |
|:---:|:---:|
| ![5 分钟涨幅榜：分时图上的表达式图层与左侧 5 分钟涨幅排行](docs/screenshots/ranking-gain5m.png) | ![指标菜单：在 12 个指标中勾选主图与副图指标](docs/screenshots/intraday-rsi.png) |
| 涨幅、涨速与 5 分钟涨幅，各取前 100 只 | 在指标菜单里勾选均线、RSI 等主图 / 副图指标 |

</details>

## 快速开始

**环境**：Windows 10/11 x64 · Node.js ≥ 22.12 · Python 3.12，且 Python 环境有 `duckdb`、`numpy`、`pandas`。

**准备行情仓库（完整历史约 4.5 GiB，不随 Git 分发）。** 默认放在 `data/warehouse/2026_12_parquet/`，也可以用环境变量指向另一套同结构仓库：

```powershell
$env:TDXVIEW_WAREHOUSE_ROOT = "D:\tdxdata\2026_12_parquet"
```

**没有仓库也能启动。** 应用会进入「本地还没有历史行情」空态；可在设置里开启「收盘自动落库」
或点击「立即落库最新收盘日」，从最新收盘日开始逐日累积（不会回补历史）。要立刻做因子评价
与回测，可打开设置页的「历史回补（选择范围）」：选起止日期、日线 / 分钟线、全市场 / 仅自选，
只补缺失日期；也可以直接放置一份完整仓库。详见 [docs/RUNTIME_INGEST.md](docs/RUNTIME_INGEST.md)
与 [docs/BACKFILL.md](docs/BACKFILL.md)。

仓库目录、字段与聚合视图见 [docs/DATA.md](docs/DATA.md) 与 [schema/](schema/)。

```powershell
git clone https://github.com/LisonEvf/tdxview.git
cd tdxview\app
npm install
npm start
```

`npm start` 会构建 renderer 并启动桌面客户端，不需要常驻开发服务器。`npm run dev` 用于开发时的 Vite 热更新；`TDXVIEW_PYTHON` 可指定 Python 解释器，`TDXVIEW_CACHE_DIR` 可指定派生缓存目录。

| 命令 | 作用 |
|---|---|
| `npm run dev` | Vite + Electron 开发模式 |
| `npm run typecheck` | TypeScript strict 检查 |
| `npm run test:unit` | 渲染层纯逻辑测试 |
| `npm run test:worker` | Python worker 测试 |
| `npm run test:e2e` | Electron 端到端回归 |
| `npm run dist:portable` | 打包 Windows portable（会一并复制数据仓库） |

## 数据、架构与安全

随仓库分发的基准快照最新交易日为 **2026-12-18**；界面右上角的「本地快照 · 2026-12-18」就是数据截至日。
显式开启「收盘自动落库」后，worker 会在收盘后把最新一个已收盘交易日写入同一个仓库，`asOf` 随之前进。

| 数据 | 规模 |
|---|---:|
| 日线 `md.bar` | 3,899,555 行 · 5,583 只标的 · 725 个交易日 |
| 分钟线 `md.intraday_minute` | 936,452,880 行 · 240 点 / 交易日 |
| 区间 | 2023-12-21 → 2026-12-18 |
| 最新交易日快照 `md.quote_snapshot` | 5,587 行 |
| 仓库体积 | 约 4.49 GiB canonical Parquet |

```text
React 19 + TypeScript + lightweight-charts（沙箱渲染进程）
        │  contextBridge：window.tdxview.*
        ▼
Electron main — 白名单 IPC · 窗口 / 对话框 / worker 生命周期 · 可选 LLM 代理
        │  stdin / stdout JSON Lines（不是网络，不开端口）
        ▼
Python worker — DuckDB read_parquet · Qlib Alpha158 · 因子评价 · 回测 · 自动研究 · 可选收盘落库
        │
        ▼
data/warehouse/2026_12_parquet（历史仓库；默认查询只读，显式开启收盘落库后按日追加）
```

- 渲染进程 `sandbox: true`、`contextIsolation: true`、`nodeIntegration: false`；生产 CSP 为 `connect-src 'none'`，页面没有直接联网能力。
- 生产运行不启动 HTTP / TCP 服务、不监听端口；历史查询只走 stdin/stdout JSON Lines。
- 可选出站只有这几类：**实时行情**（worker 直连 TDX 上游 TCP，只显示）、**收盘自动落库 / 历史回补**（worker 主动拉取最新已收盘交易日或用户选定的历史范围并写入本地仓库）与 **AI 研究**（主进程访问你配置的 OpenAI 兼容服务）。全部默认关闭，只有你主动开启 / 发起后才会发生。
- 历史仓库默认只读。只有显式开启「收盘自动落库」或点击「立即落库最新收盘日」时，worker 才会写 canonical Parquet（按日原子替换、校验后刷新视图）；其余可写内容仅限本机 `userData` 下的因子缓存、研究台账、LLM 配置，以及渲染层 `localStorage` 和你主动保存的 PNG / CSV。

更多进程、协议与安全细节见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 文档

| 文档 | 内容 |
|---|---|
| [架构与安全边界](docs/ARCHITECTURE.md) | 进程、stdio 协议、方法表、IPC 与网络边界 |
| [本地行情仓库](docs/DATA.md) | 数据规模、字段约定、复权与聚合、更新与校验 |
| [内置 Qlib Alpha158 因子库](docs/FACTOR_LIBRARY.md) | 158 个因子的公式、评价口径与策略测试定义 |
| [Qlib 表达式图层](docs/EXPRESSIONS.md) | 语法、30+ 算子、三种叠加方式与限制 |
| [图表工作区、画图与预警](docs/CHART_AND_ALERTS.md) | 指标、坐标、复权、对比、画图、四宫格、回放与预警 |
| [因子轮动与 AI 因子研究 Agent 团队](docs/AGENT_AND_ROTATION.md) | 滚动 IC / ICIR、错位回测、4 个 LLM 角色与 9 个只读工具、模型设置 |
| [自动研究](docs/AUTO_RESEARCH.md) | 时间切分、候选生成、硬闸门、留出回测与研究台账 |
| [严格研究批次 P2](docs/factor_mining/P2_STRICT_RESEARCH.md) | screen/freeze/reveal、统计闸门、证据台账、G0b、约束诊断与假设卡 |
| [自研因子挖掘指导手册](docs/FACTOR_MINING_MANUAL.md) | 因子挖掘方法论、G0–G5 验收、信号契约、规范守则与首批候选假设 |
| [实时行情（可选）](docs/LIVE_MARKET.md) | 开关、覆盖范围、协议、字段与已知限制 |
| [收盘自动落库（运行时）](docs/RUNTIME_INGEST.md) | 空仓库启动、收盘调度、写入的数据集、断点与边界 |
| [历史回补（选择范围）](docs/BACKFILL.md) | 日期范围 / 日线分钟线 / 全市场或自选、推导快照、幂等与耗时 |
| [导航盘点与收敛](docs/NAVIGATION.md) | 去重前后的入口清单、单一导航注册表与复测断言 |

## 边界与风险

- **它不是实时交易终端。** 默认只有截至快照日的历史数据；可选实时行情只用于显示，不写回仓库，也不参与因子和回测。显式开启的收盘自动落库只写已收盘的最新交易日，每次一个交易日；历史缺口要在设置页「历史回补（选择范围）」里手动选择范围补齐。上游为第三方通达信兼容主站，可能延迟或中断。
- **所有结果都是历史研究。** 因子评价与回测已改用每日成交额前 N 只的历史 PIT 动态样本池与后复权 HFQ 价格（`dataVersion=rd_hfq_pit_amount_v1`）；但仓库只含当前上市标的，退市历史缺失，停牌、历史 ST、历史行业与市值控制仍不完整。涨跌停目前只有板块标准比例近似诊断与可选约束 gate（默认关闭），ST/IPO 规则未知行在约束回测中保守剔除，不能当作 G0b 已补齐。成本为固定 bp 假设、不含冲击成本与容量约束；候选因子、窗口与参数由人选择，存在过拟合风险。历史结果不代表未来收益。
- **自动研究不是自动赚钱。** `validated` 只是自动闸门通过，不是人工研究候选；它不会自动进入轮动 / 策略池，更不会自动下单。当前默认快照的自动闸门通过与全部失败原因都可在台账中查看。
- **AI 输出需要复核。** 模型可能犯错，请以工具结果和原始数据为准；第三方 LLM 服务商如何处理输入取决于其政策，不要把敏感信息写进提问。
- **本项目不连接券商、不下单、不提供投资建议。** 与 TradingView、Microsoft 均无隶属或背书关系。行情仓库需自行准备，不随 Git 分发。

## 许可与致谢

- 项目代码以 **MIT License** 发布，见 [LICENSE](LICENSE)。
- 因子定义参考 **Microsoft Qlib 0.9.7**（MIT）的 Alpha158；本项目独立地用 NumPy / Pandas 重新实现，不打包 Qlib 运行时。详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 图表基于 `lightweight-charts`（Apache-2.0，TradingView, Inc.）；本项目为独立非官方项目。
- 其余依赖与许可信息见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

<div align="center">
  <strong>TDXView</strong> —— 把行情、因子与验证，留在你的桌面。<br />
  如果它对你的研究有帮助，欢迎点一个 ⭐ Star，或推荐给同样做 A 股研究的朋友。
</div>
