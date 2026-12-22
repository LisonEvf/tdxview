# TDXView

**本地 A 股行情研究桌面客户端：TradingView 风格图表 + 内置 Microsoft Qlib Alpha158 因子库 + 本地因子回测。**

原来的 `opentdx` 内容已完整迁入本目录（1,789 个文件、4.53 GiB、Git 历史也在），但运行方式已彻底改变：**不再启动旧的 C++ TDX Socket 服务，也不监听任何行情端口**。历史行情由 Electron 桌面客户端经 stdio IPC 直读迁入的 Parquet 仓库。**默认为离线历史快照；点击顶部状态胶囊可开启可选的实时上游通道**（worker 通过旧 Python TDX 客户端以 TCP 连接上游；只用于查看最新报价/分时/K 线，不写回历史仓库，也不参与因子与回测）。可选的 **AI 因子研究员** 只在主动配置 LLM 后由主进程出站。

> 本项目是独立、非官方的研究工具，与 TradingView 或 Microsoft 没有隶属关系；不连接券商、不下单、不提供投资建议。可选实时行情来自第三方通达信兼容主站，可能延迟或中断，不保证交易用途。

![TDXView 主工作区：TradingView 风格图表、自选列表、Qlib 因子快照与因子速览](docs/screenshots/main-workspace.png)

## 已实现能力

| 模块 | 能力 |
|---|---|
| 行情工作区 | 自选列表 + **7 个截面榜：涨幅 / 跌幅 / 涨速 / 5分钟涨幅 / 成交额 / 换手率 / 振幅**，每榜取前 100 只；代码/简称/别称搜索（`Ctrl+K`）、红涨绿跌的 A 股配色、本地快照日期提示 |
| **实时行情（可选）** | 顶部 `本地快照` 胶囊 → `实时行情`：worker 经 TDX 上游 TCP 取最新报价、自选股批量报价、分时与各周期 K 线（15s 刷新）；`tdx:kline` / `tdx:tick-chart` / `quality=LIVE`；失败明确回退本地快照。**只读实时 overlay，不改写 Parquet、因子质量、因子轮动、自动研究或回测输入** |
| 图表 | **最新交易日分时图**（240 根 1 分钟线，价格线 + 分时均价线 + 昨收虚线）；1分 / 5分 / 15分 / 30分 / 1时 / 日 / 周 / 月；K 线、空心 K 线、收盘线、面积图；滚轮缩放、拖拽、十字光标、OHLCV 动态图例、成交量覆盖层 |
| 技术指标 | MA5/10/20/60、EMA20、BOLL(20,2)、VWAP、成交量、MACD(12,26,9)、RSI(14)、KDJ(9,3,3)、ATR(14)，主图叠加与可增减副图 |
| **图表显示增强** | 指标参数可在指标菜单内直接调整（周期、BOLL 倍数、MACD 快慢信号、KDJ 平滑）并持久化；4 个内置指标模板（默认 / 趋势跟随 / 震荡 / 波动率）+ 自定义模板；线性 / 对数 / 百分比坐标；不复权 / 前复权 / 后复权；与主图同周期同复权的「对比叠加」（区间涨跌幅 %），见 [docs/CHART_AND_ALERTS.md](docs/CHART_AND_ALERTS.md) |
| **价格与指标预警** | 顶栏铃铛：价格高于/低于、涨跌幅高于/低于、RSI 高于/低于、收盘价站上/跌破 MA 共 8 种条件；边沿触发（成立→触发一次，恢复后可再触发），15 秒本地检查；应用内 toast + Electron 系统通知 + 测试通知。仅应用运行时生效；实时模式下价格类用实时报价，指标类用本地 K 线与当前复权口径 |
| **Qlib 表达式图层** | 在图表上直接运行 Qlib 风格表达式：**因子曲线副图、K 线触发点、连续触发区间**；支持原始字段、内置 Alpha158 因子 ID 与 30+ Qlib 算子；最多 6 个可持久化图层 |
| 画图 | 趋势线、水平线、垂直线、矩形、**文本、斐波那契回撤（7 档）、测量（价差/涨跌幅/根数）**；光标点击选中对象后可在对象编辑条改颜色、编辑文字、删除（`Delete`/`Esc`）；撤销、清空；`Esc` 取消；按 `标的:周期` 持久化到本机；画线随缩放/平移锚定；损坏的本地画线数据会被清洗 |
| **多图布局** | 工具栏“布局”：单图 / 四宫格；四格同标的、各自独立周期（主图沿用全局周期，其余默认 1时 / 30分 / 日线可改），共享 K 线样式/指标/复权/坐标/对比；表达式图层只绑主图，避免跨周期混用评价；布局与周期持久化 |
| **K 线回放** | 图表右下「回放」：从历史位置逐根回放（默认切掉最近 80 根），可从滑块跳到任意一根；下一根 / 播放暂停 / 1·2·5 根每秒速度 / 退出回放；指标与成交量按回放切片重算，回放中表达式图层暂停显示。仅本地快照，切换标的/周期/复权或实时开关自动退出 |
| 细节 | 右侧报价统计、52 周区间、换手率、振幅；原始简称与展示简称区分；保存当前窗口 PNG 快照 |
| **Qlib 因子库** | **Microsoft Qlib 0.9.7 Alpha158，共 158 个日频原始因子**，六类目录、搜索、每个因子的 Qlib 表达式和中文解释 |
| 因子评价 | RankIC 均值、ICIR、IC 胜率、五分组次日收益、多空日均、覆盖率、IC 累积曲线、最新截面排名、当前标的因子历史曲线 |
| **因子轮动 · 错位回测** | 每个调仓日只使用 `dt − signalLag` 及之前的日度 RankIC；按滚动 ICIR 选前 K 个正 IC 因子，等权综合截面排名做多头部股票；画出所有候选的**滚动 IC / 滚动 ICIR 变化趋势**、轮动净值、每期选因子记录（调仓日与 IC cutoff 分开） |
| **自动研究** | 确定性自动筛选 Alpha158 候选因子，训练窗学习方向、生成等权 rank 组合；按日期切训练/验证/留出（含 purge），逐项闸门 + 留出窗扣费 Top 多头回测；`userData/factor-research` 研究台账、trial 计数、同快照幂等续跑、历史轮次详情；**不经过 LLM** |
| **AI 因子研究员（可选）** | 接入 OpenAI 兼容 LLM 的 tool-using Agent：8 个本地只读工具（因子评价、错位轮动回测、单因子回测、个股暴露、截面排行等），带工具轨迹；**参考 DSH 的模型设置**：多提供商管理、API Key 只写/更换/清除、环境变量后备、获取可用模型与切换当前模型；API Key 由你提供，只在主进程出站连接 |
| 因子导出 | 将最新截面排名导出为 UTF-8 BOM CSV（Excel 打开中文不乱码） |
| 策略测试 | 横截面因子轮动回测：Top 10/20/30%、5/10/20 日调仓、0–40bp 往返成本、等权基准、6 个指标 + 净值曲线 + 最近持仓 |
| 数据仓库 | 数据量、日期范围、Parquet/DuckDB/stdio/Electron 链路、仓库路径；一键打开数据目录 |
| **数据库 K 线聚合（DuckDB 离线）** | 物理只存基础周期（1d/待补的 5m base、分时分钟点、按需秒级逐笔）；`md.bar_all` 读取时派生 1m/3m/5s/10m/15m/30m/60m/1w/1mo/1q/1y，含午休/复权/quality 契约；UI `ohlcv` 尚未改读 `md.bar_all`；见 [docs/DATABASE_AGGREGATION.md](docs/DATABASE_AGGREGATION.md) |
| 设置与说明 | 运行边界、Qlib 版本与许可、快捷键、Electron/Chromium/Node 版本、研究免责声明 |

更多截图见 [实时行情（可选 TDX 上游）](docs/screenshots/live-market.png)、[自动研究（筛选/组合/验证闸门）](docs/screenshots/auto-research.png)、[自动研究候选详情](docs/screenshots/auto-research-detail.png)、[因子轮动（滚动 IC/ICIR 与错位回测）](docs/screenshots/factor-rotation.png)、[AI 因子研究员（E2E 使用本地 mock 模型）](docs/screenshots/ai-agent.png)、[模型提供商设置（DSH 风格）](docs/screenshots/llm-provider-settings.png)、[分时图](docs/screenshots/intraday-timeshare.png)、[5分钟涨幅榜](docs/screenshots/ranking-gain5m.png)、[Qlib 表达式图层](docs/screenshots/expression-layers.png)、[表达式编辑器](docs/screenshots/expression-editor.png)、[表达式管理](docs/screenshots/expression-manager.png)、[因子实验室](docs/screenshots/factor-lab.png)、[策略测试](docs/screenshots/strategy-tester.png)、[分时 + RSI](docs/screenshots/intraday-rsi.png)。

## 快速开始

环境：Windows 10/11 x64、Node.js ≥ 22.12（当前验证为 24.19）、Python 3.12，且 Python 环境有 `duckdb`、`numpy`、`pandas`（当前验证版本 1.5.6 / 2.5.3 / 3.0.5）。

```powershell
cd C:\Users\Lison\Desktop\EvfWorkSpace\tdxview\app
npm install        # postinstall 会校验/补全 Electron 运行时
npm start          # 构建 renderer 并启动桌面客户端
```

`npm start` 完成后不再需要终端里的开发服务器；生产页面用 `file:` 协议从 `app/dist/index.html` 加载。

其他命令：

```powershell
npm run dev        # 开发：Vite 5173 + Electron（仅开发时使用本地端口）
npm run typecheck  # TypeScript strict 检查
npm run build      # 只构建 renderer
npm run test:unit  # 渲染层纯逻辑单测（指标参数/模板/预警求值，esbuild + node）
npm run test:worker
npm run test:e2e   # Electron 真实交互回归，产物在 app/.tmp/
python scripts/live-smoke.py  # 可选：真实 TDX 上游 TCP 冒烟（需网络，不进入默认测试）

# 可选：给打包版本使用；会额外复制 4.5 GiB 仓库，耗时较长
npm run dist
npm run dist:portable
```

常用环境变量：

| 变量 | 作用 |
|---|---|
| `TDXVIEW_WAREHOUSE_ROOT` | 指定另一套同结构 Parquet 仓库 |
| `TDXVIEW_PYTHON` | 指定 Python 解释器（默认 `python` / `.venv` / 打包 worker exe） |
| `TDXVIEW_DEV_URL` | 仅开发：加载 Vite URL |
| `TDXVIEW_CACHE_DIR` | worker 派生结果缓存目录（主进程同时会传 `userData/factor-cache`） |
| `TDXVIEW_E2E_OUT` | E2E 截图与结果输出目录 |
| `TDXVIEW_E2E_LIVE` | 设为 `1` 时 E2E 额外点击实时开关并验证真实上游；默认不联网 |

## 架构：本地直读优先，可选实时上游 TCP

```text
React 19 + TypeScript + lightweight-charts（沙箱渲染进程，CSP connect-src 'none'）
        │ contextBridge：window.tdxview.request(method, params)
        ▼
Electron main（白名单 IPC、窗口/对话框/保存、管理子进程）
        │ stdin/stdout JSON Lines（不是网络、不开端口）
        ▼
Python worker：data_service.py / qlib_alpha158.py / factor_service.py / live_service.py
        │ DuckDB read_parquet（只读历史）      │ opt-in 时出站 TDX TCP
        ▼                                      ▼
data/warehouse/2026_12_parquet（约 4.49 GiB canonical Parquet）
                                              上游 TDX 行情主站（:7709，旧二进制协议，不是 HTTP）

Electron main ──（仅 AI 研究：用户保存 API Key 后，HTTPS 出站）──▶ 用户配置的 OpenAI 兼容 LLM
```

- **不监听任何 HTTP/TCP/UDP 端口**；历史行情请求通过主进程写子进程 stdin、读 stdout 完成。实时模式由 worker 主动连接 TDX 上游 TCP（只出站）；页面没有直连网络能力。
- 渲染进程 `sandbox: true`、`contextIsolation: true`、`nodeIntegration: false`；预加载脚本只暴露白名单函数。
- 生产 CSP 为 `connect-src 'none'`；E2E 实测页面 `file:` 协议、`performance` 中 HTTP 资源数为 0。
- 旧 C++ 服务器不参与运行，已归档到 [legacy/](legacy/README.md)。实时通道复用的是 Git 历史中停用前的旧 Python TDX 客户端（已 vendor 到 `app/worker/opentdx`，MIT），由 worker 直接连接上游 TCP，不启动独立服务、不监听端口。
- **实时行情只做显示 overlay**：查询/显示最新报价、自选股和图表；不改写 Parquet、不进入因子标签/轮动/自动研究/回测。其余榜单仍为 `asOf` 本地快照。实现、边界与冒烟方法见 [docs/LIVE_MARKET.md](docs/LIVE_MARKET.md)。
- 开发命令 `npm run dev` 的 Vite 端口与 `npm run test:e2e` 的临时 CDP 端口只服务于开发/测试，不属于产品服务。
- **可选 LLM 出站**：`AI 研究 → 管理模型提供商` 中由用户主动保存 Base URL / API Key / 模型后，只有主进程向该提供商发请求。渲染进程仍是 `connect-src 'none'`，没有直接网络能力；市场数据不会被单独上传（只随用户问题与工具结果进入 LLM 上下文）。不配置 Key 时不会发起 LLM 请求（实时开关是另一条独立、默认关闭的上游通道）。详见 [docs/AGENT_AND_ROTATION.md](docs/AGENT_AND_ROTATION.md)。

完整说明见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 实时行情（可选）

顶部状态胶囊默认是 `本地快照`；点击后变 `实时行情`。它由 worker 内的旧 Python TDX 客户端直接连上游二进制 TCP（默认 MAC 主站 :7709），**不是 HTTP，也没有本地监听服务**。

- 当前标的报价、`自选` 列表、当前图表（分时与各 K 线周期）每约 15 秒刷新；
- 图表 source tag 显示 `tdx:kline` / `tdx:tick-chart` 和 `实时`；右侧报价与因子卡会注明实时/本地边界；
- 失败会显示 `实时不可用` 并回退本地快照；再次点击切回离线；
- **不写回 Parquet**：7 个截面榜、搜索、因子快照、轮动、自动研究和回测仍只用本地 `asOf` 快照，实时盘中 bar 不进入因子标签；
- 默认关闭、默认 E2E 不联网；真实上游冒烟 `python scripts/live-smoke.py`，可选 UI E2E 设 `TDXVIEW_E2E_LIVE=1`。

![实时行情：可选 TDX 上游 TCP，自选股/报价/5 分钟图实时（E2E 实测）](docs/screenshots/live-market.png)

详细传输、字段单位、覆盖边界和冒烟结果见 [docs/LIVE_MARKET.md](docs/LIVE_MARKET.md)。

## 内置 Qlib Alpha158 因子库

实现位于 [app/worker/qlib_alpha158.py](app/worker/qlib_alpha158.py)，依据 **Microsoft Qlib 0.9.7** 的 `Alpha158DL` / `Alpha158` 定义（MIT），不依赖 Qlib 运行时。

| 分类 | 数量 | 基础算子（每个 5 / 10 / 20 / 30 / 60 日窗口） |
|---|---:|---|
| K 线形态 | 9 | KMID, KLEN, KMID2, KUP, KUP2, KLOW, KLOW2, KSFT, KSFT2 |
| 价格结构 | 4 | OPEN0, HIGH0, LOW0, VWAP0 |
| 动量与超买超卖 | 55 | ROC, QTLU, QTLD, RANK, RSV, IMAX, IMIN, IMXD, SUMP, SUMN, SUMD |
| 趋势与回归 | 30 | MA, BETA, RSQR, RESI, MAX, MIN |
| 波动与相关 | 25 | STD, WVMA, VSTD, CORR, CORD |
| 量价与成交 | 35 | CNTP, CNTN, CNTD, VMA, VSUMP, VSUMN, VSUMD |
| **合计** | **158** | |

- `factor_catalog` 返回每个因子的 `id / window / expression / title / description`；Qlib 表达式可直接在因子实验室看到。
- 滚动算子沿用 Qlib 的 `min_periods=1`、`std ddof=1`、线性回归斜率/R²/残差、`Rsquare` 近常数窗口置 NaN 等语义。
- 标签为 Qlib Alpha158 默认日频标签：`Ref($close,-2)/Ref($close,-1)-1`；因子值不使用未来数据（有单测覆盖）。
- 原始特征不做截面标准化；评价时每个交易日单独做 Spearman RankIC 与等频五分组。
- 评价样本池是**最新交易日成交额前 300 只**的固定池；这是透明的建模假设，历史评价/回测有幸存者偏差。日线未复权，未建模停牌、涨跌停、ST 等交易约束。
- 回测使用次日收盘建仓、持有 h 日、按组合每次调仓扣固定 bp 成本；完整口径在界面、接口响应的 `method` 中同时返回。

逐项公式、计算约定和限制见 [docs/FACTOR_LIBRARY.md](docs/FACTOR_LIBRARY.md)。

### 在图中运行 Qlib 表达式

工具栏的 `{} 表达式` 支持直接输入 Qlib 风格表达式，并在当前周期 K 线上显示为「曲线 / 触发点 / 触发区间」。字段用 `$close`、`$volume` 等；也可以直接引用内置 Alpha158 因子 ID：

```qlib
Mean($close, 5) / $close                          # 曲线副图
(ROC20 > 1.05) & (RSQR20 > 0.7)                   # 触发点
$close > Mean($close, 20)                         # 触发区间（连续触发背景带）
```

触发统一为「结果有限且 > 0」。支持 Qlib 的 `Mean / Std / Ref / Corr / Slope / Rsquare / Quantile / If` 等 30+ 个算子，并显式标记 `Ref(...,-1)` 之类的未来引用。`&`/`|` 与 Qlib/Python 一样优先于比较，因此需要给每个比较加括号（或用 `And(...)` / `&&`）。完整语法、示例与限制见 [docs/EXPRESSIONS.md](docs/EXPRESSIONS.md)。

### 分时图与扩展截面排行

点击时间周期栏的 **`分时`**：后端从 `md.intraday_minute` 取当前标的**最新交易日**的 240 根 1 分钟线，绘制白/浅色价格线、黄色**分时均价线**和灰色**昨收虚线**，并保留分时成交量柱。均价线按累计 `last_price × 成交量 / 累计成交量` 估算（分钟原始表没有成交额字段，响应 `meta.averageMethod` 会明确说明）；昨收取上一交易日日线收盘价。分时图会使用专用模板，均线/MACD 等通用指标在分时周期不绘制，切回分钟/日线周期后恢复；表达式图层仍可在分时图上使用。

![分时图：价格线、分时均价线与昨收虚线](docs/screenshots/intraday-timeshare.png)

左侧列表扩展到 8 个截面榜单，每榜取前 100 只：

| 榜单 | 排序指标 / 定义 |
|---|---|
| 自选、涨幅、跌幅 | 自选最新快照；日涨跌幅降序 / 升序 |
| 成交额 | 最新交易日成交额（`v_universe.amount`）降序 |
| 换手率 | 最新交易日换手率降序（优先 `SHORT_TURNOVER`，否则报价换手率） |
| 振幅 | `(最高 − 最低) / 昨收 × 100` 降序 |
| **涨速** | 最新交易日最后一根 1 分钟线相对上一分钟的价格变化百分比（`最新价 / 1 分钟前 − 1`） |
| **5分钟涨幅** | 最新交易日最后一根 1 分钟线相对 5 分钟前（倒数第 6 根）的累计价格变化百分比 |

两个分钟级指标从最新交易日全部 5,583 只标的的分钟线计算，worker 首次计算后在本进程缓存；快照截止 2026-12-18，分钟指标截止 **14:59**，不是实时行情。榜单列头会随榜单切换（涨速 / 5分涨幅 / 成交额 / 换手率 / 振幅），每行也保留最新价和涨跌幅。接口 `universe(sort=...)` 新增 `speed_desc`、`gain5m_desc`、`turnover_desc`、`amplitude_desc`。

### 因子轮动：IC / ICIR 变化与“错位”回测

主导航进入 **`因子轮动`**。面板对候选因子计算**日度 RankIC 的滚动均值（滚动 IC）**和**滚动 IC 均值 ÷ 标准差（滚动 ICIR，未年化）**，并把它们画成两条共享时间轴的多因子趋势图；可点击图例显示/隐藏任意因子。

错位回测不是“拿今天看好的因子去解释过去”。每个调仓日 `dt` 只使用 **`cutoff = dt − signalLag` 及之前**的 IC 数据（默认错位 2 个交易日，强制 ≥2；因为 Alpha158 的 `close[t+2]/close[t+1]−1` 标签 t+2 才可知）：

1. 用每个候选因子截至 cutoff 的最近 `rollingWindow`（默认 40）个日度 IC 计算滚动 IC / ICIR；
2. 只保留滚动 IC > 0 的候选，按滚动 ICIR 选前 `topKFactors`（默认 3）个；
3. 把所选因子的当日截面百分位排名等权平均，做多综合分最高的 `topPct`（默认 20%）股票，持有 `horizon`（默认 5）日；
4. 每期扣 `costBps`（默认 20bp）成本；若没有正 IC 因子则当期现金；同一样本池等权为基准。

结果包含 9 个指标卡、滚动 IC/ICIR 图、轮动净值 vs 基准、48 期（默认区间）调仓表（每行明确 `调仓日` 与 `IC cutoff`、选中的因子及其当时滚动 IC/ICIR）。**局限**：固定最新成交额前 300 只样本池（幸存者偏差）、未复权、未建模停牌/涨跌停/ST，候选集、窗口、参数均为人工选择；参数搜索本身也会过拟合，历史结果不代表未来。完整口径和参数见 [docs/AGENT_AND_ROTATION.md](docs/AGENT_AND_ROTATION.md)。

![因子轮动：各候选因子的滚动 IC / ICIR 与错位轮动回测](docs/screenshots/factor-rotation.png)

### 自动研究：筛选 → 组合 → 验证 → 台账

主导航进入 **`自动研究`**。首次打开会自动跑一轮默认研究（本机约 20 秒）；这是确定性引擎，**不依赖 LLM**。

- **候选**：默认 26 个跨类别 Alpha158 因子（可填自定义 ID，最多 40 个）；训练窗决定单因子方向（正向/反向），并按训练 IC/ICIR 预筛
- **组合**：从训练窗筛选出的前几个低相关因子里生成等权 rank 组合（pair + 一个 triple）；用训练窗相关阈值约束成员；组合验证窗 RankIC 必须高于最佳成员
- **时间切分**：训练 120 日 / purge 6 日 / 验证 54 日 / purge 6 日 / 留出 54 日（默认 240 日窗口、horizon 5）。purge = `horizon+1`；**留出窗不参与方向或候选生成**
- **硬闸门**：训练与验证 IC/ICIR、留出 IC、覆盖率、单因子相关性去冗余、组合优于最佳成员、**留出窗扣费 Top 多头相对等权基准的超额 > 0**；逐项检查都保存在候选详情里
- **留出回测**：每 `horizon` 日调仓，做多模型分数 Top `topPct`，扣 `costBps`，与同窗等权基准比较；显示组合收益、基准、超额、回撤、夏普、换手
- **台账与幂等**：研究轮次、全部候选（含失败）、逐项 check、留出回测、累计 trial 存在 `userData/factor-research/`；相同快照 + 参数重复运行只复用（`reused`），不重复计 trial。换参数/因子集或等新数据才产生新一轮
- **默认结果不将就**：当前 2026-12-18 快照默认一轮 37 个候选（26 单因子 + 11 组合），**0 个通过**。例如 `CORD20` 通过了统计 IC 闸门，但留出窗扣费 Top-20% 多头回测相对等权基准为 -3.74%，因此最后一项闸门拒绝。拒绝理由保留在台账里
- **当前边界**：首版只扫默认 26 个候选（非全 158），尚未实现 DSR/Newey-West/多重检验显著性、跨轮冠军边际 IC、表达式 GP 挖掘、新数据自动触发与自动晋级；`validated` 只是研究候选，不会自动进入轮动/策略池

![自动研究：默认一轮，37 个候选、0 个通过闸门](docs/screenshots/auto-research.png)

![自动研究：候选详情、逐项闸门与留出回测](docs/screenshots/auto-research-detail.png)

操作、切分与闸门口径见 [docs/AUTO_RESEARCH.md](docs/AUTO_RESEARCH.md)；整体架构思路与 P2–P4 路线见 [docs/AUTO_FACTOR_RESEARCH.md](docs/AUTO_FACTOR_RESEARCH.md)。

### AI 因子研究员：LLM Agent

主导航进入 **`AI 研究`**，右侧「模型连接」会显示当前提供商与模型；点击 **`管理模型提供商`** 打开模型设置（参考 DSH 的模型页）：

- 已预置 **DeepSeek**（`deepseek-chat` / `deepseek-reasoner`）；点 `添加模型提供商` 可从预设添加 **OpenAI、Moonshot Kimi、智谱 GLM**，或添加**自定义 OpenAI 兼容 API**；
- 可修改显示名称、Base URL、API Key 环境变量、模型列表（每行/逗号一个），`Provider ID` 创建后不可改；
- **API Key 只写不回显**：已保存时只显示 DSH 风格脱敏预览（如 `sk-ab…9xyz`），可 `更换 API Key` / `清除 API Key`；系统 `safeStorage` 可用时加密，不可用时明确提示本机文件保存。没有保存 Key 时可用指定的环境变量后备（如 `DEEPSEEK_API_KEY`）；
- `获取可用模型` 会 `GET {Base URL}/models`（Bearer Key）并列出可选项，也可手动填写模型 ID；`测试连接` 发一条极短消息验证地址/Key/模型；
- 保存后在右侧下拉框按提供商选择当前模型；模型切换下一次请求生效。每个提供商最多 50 个模型，配置保存在 `userData/llm-config.json`。旧的单 Base URL/Model/Key 配置在首次读取时自动迁移为 DeepSeek 提供商资料；
- 当前协议支持 **OpenAI Chat Completions**；Anthropic Messages、OpenAI Responses、Gemini 原生协议暂未支持。Provider ID 需为小写字母/数字/`._-`；`Base URL` 仅允许 HTTPS，或本机的 HTTP localhost/127.0.0.1。

配置好后在底部直接提问。典型问题：“最近 120 日哪些因子的 IC / ICIR 比较稳定？”“比较 ROC20、RSQR20、STD20 的滚动 ICIR 变化并跑错位轮动回测”“帮我筛 3 因子候选组合并说明限制”。

Agent 会让模型调用 8 个**本地只读工具**：搜索因子、因子历史评价、错位轮动回测、单因子回测、个股因子快照、个股因子序列、截面排行、股票搜索；每个工具调用和结果摘要都显示在对话里，最多 7 轮。LLM 只通过 **Electron 主进程** 访问你配置的服务；渲染层 CSP 仍禁止直连；市场数据、因子与回测计算都在本机 worker。**API Key 由用户提供并只保存在本机**（系统安全存储可用时加密；不回传渲染层、不写入日志），如果未配置 Key 不会发起外部请求。当前对话不落盘，非流式，工具结果会随对话发给所选 LLM 服务商。

![AI 因子研究员：通过本地 search_factors 工具取证后给出结论（E2E 使用本机 mock 模型验证）](docs/screenshots/ai-agent.png)

![模型提供商设置：多提供商、只写 Key、模型列表与当前模型切换（E2E 使用本地 mock 提供商）](docs/screenshots/llm-provider-settings.png)

实现、8 个工具的 schema、Agent 安全边界与错位公式见 [docs/AGENT_AND_ROTATION.md](docs/AGENT_AND_ROTATION.md)。

想把因子研究从“问一句、查一次”升级成持续性自动选因子/组合/挖掘的研究循环：已实现的确定性首版见 [docs/AUTO_RESEARCH.md](docs/AUTO_RESEARCH.md)；总体架构思路与 P2–P4 路线见 [docs/AUTO_FACTOR_RESEARCH.md](docs/AUTO_FACTOR_RESEARCH.md)。

## 迁入的数据

| 数据 | 数量 |
|---|---:|
| 日线 `md.bar`（2023-12-21 → 2026-12-18，5,583 标的） | 3,899,555 |
| 分钟线 `md.intraday_minute`（同一区间，5,583 标的，240 点/日） | 936,452,880 |
| 秒精度逐笔 `md.trade_tick` 示例（`CN.SH.600000 / 2026-12-21`） | 4,283 |
| 交易日 | 725 |
| 最新日快照 `md.quote_snapshot`（2026-12-18） | 5,587 |
| 仓库元数据表数 | 56 |

最新快照截止 **2026-12-18**，不是实时行情。数据事实、字段空值处理、换手率来源（`SHORT_TURNOVER`）、别称显示、分钟量由手换算为股等细节见 [docs/DATA.md](docs/DATA.md)。

## 目录

```text
tdxview/
├─ app/                         # 新桌面客户端（本次新增的主体）
│  ├─ electron/                 # main.cjs / preload.cjs：窗口、IPC、worker 生命周期
│  ├─ worker/                   # Python：data_service / qlib_alpha158 / qlib_expression / factor_service
│  │  └─ tests/                 # 48 个因子、表达式、轮动、自动研究、复权、实时映射、数据与协议测试
│  ├─ src/                      # React + TypeScript 界面与 lightweight-charts 封装
│  ├─ scripts/                  # ensure-electron.cjs、e2e-smoke.cjs
│  ├─ build/icon.{png,ico}      # 应用图标
│  └─ package.json
├─ data/warehouse/2026_12_parquet/  # 原样迁入的约 4.49 GiB 行情仓库（gitignore）
├─ docs/                        # 架构、因子库、数据、测试文档 + 截图
├─ schema/                      # canonical 仓库字段字典/表摘要/视图 SQL
├─ tools/                       # 仓库离线维护与只读校验
└─ legacy/                      # 原 cpp_server、旧 doc、旧协议 schema、回填脚本（归档）
```

## 验证

```powershell
cd app
npm run typecheck       # 通过
npm run test:unit       # 15 项渲染层纯逻辑测试通过（指标参数/模板/预警求值/画图存储）
npm run test:worker     # 48 项全部通过（约 15s，含 qfq/hfq 复权与表达式复权测试）
npm run test:e2e        # 通过；0 个未捕获异常，0 个 HTTP 资源；含坐标/复权/指标参数/对比/预警/四宫格/新画图工具新步骤
cd ..
python tools\verify_bar_aggregation.py   # 数据库聚合视图验证（见 docs/DATABASE_AGGREGATION.md）
```

E2E 实际打开生产 renderer，走完：搜索“宁德时代”并切换 → 5 分钟线 → 指标菜单勾选 RSI 副图 → 用真实鼠标事件画趋势线 → 打开因子实验室（ROC20 / RSQR20）→ 从排名点击“新疆火炬” → **添加并验证 Qlib 表达式图层（曲线 + 触发点 + 触发区间）** → 运行策略回测 → 打开数据页 → 打开设置 → **切到最新交易日分时图（价格线 + 分时均价 + 昨收）→ 验证 7 个扩展截面榜单及排序 → 切回 5 分钟** → **打开因子轮动：默认 16 因子、48 期调仓、16 个图例与滚动 IC/ICIR 图** → **用本机 mock OpenAI 兼容服务编辑 DeepSeek 提供商、测试连接、走通工具调用（search_factors）与最终回答；再添加自定义提供商、发现 2 个模型并切换、删除、更换并清除 Key** → **打开自动研究：默认 37 个候选（26 单因子 + 11 组合）、训练/验证/留出切分、0 个通过闸门，展开逐项 check 与留出回测；再次运行复用同一轮、累计 trial 仍为 37** → 刷新后确认表达式图层持久化。可选 live E2E 还检查实时分时固定 240 时段宽度。详细覆盖与最后结果见 [docs/TESTING.md](docs/TESTING.md)。

已验证的数据层性能示例（本机）：`health` 约 1s，单标的日线 725 根约 0.1s，30 天 1 分钟线约 0.35–0.6s，因子详情首次约 2–4s（落盘缓存后 <0.1s），回测命中缓存约 0.15s。

## 许可与声明

- 本项目代码沿用仓库根目录的 MIT License；第三方与 Qlib Alpha158 定义见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- TDXView 是离线研究客户端，不连接券商、不发送订单，不提供投资建议。因子 IC、分组收益与回测只描述历史样本，不代表未来收益。
- `lightweight-charts` 为 TradingView, Inc. 的 Apache-2.0 开源库；本项目与其无隶属或背书关系。
