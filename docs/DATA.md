# 本地行情仓库

TDXView 的历史行情直接读取完整迁入的 canonical Parquet 仓库：

```
data/warehouse/2026_12_parquet/
```

数据为**静态本地快照**，最新交易日为 **2026-12-18**；界面上的“本地快照 · 2026-12-18”表示快照截止日。默认不连接上游。点击顶部数据状态胶囊可开启**可选实时 overlay**（worker 通过 old Python TDX TCP client 出站访问上游；不是 HTTP、不监听端口、最多 50 只批量）；实时行情不写回仓库，仅当前标的/自选/图表显示，不参与因子/回测。详见 [LIVE_MARKET.md](LIVE_MARKET.md)。

## 1. 迁移时的数据量

源目录 `C:\Users\Lison\Desktop\EvfWorkSpace\opentdx` 共有 1,789 个文件、4.53 GiB（含 Git、源码、数据、文档）。完整复制到 `tdxview` 后，行情仓库没有被抽样、过滤或重写。

| 项目 | 数量 |
|---|---:|
| canonical Parquet 记录 — 日线 `md.bar` | 3,899,555 |
| 日线覆盖标的 | 5,583 |
| 日线区间 | 2023-12-21 → 2026-12-18 |
| 交易日 | 725 |
| 分钟线记录 `md.intraday_minute` | 936,452,880 |
| 分钟线覆盖标的 | 5,583 |
| 分钟线区间 | 2023-12-21 → 2026-12-18 |
| 分钟线每日点数 | 240（09:30–11:29、13:00–14:59） |
| 最新交易日快照 `md.quote_snapshot` | 5,587 |
| 最新交易日快照字段统计 | 上涨 1,631 / 下跌 3,727 / 平盘 229 |
| `md.quote_metric` | 44,696 行（8 个指标 × 5,587） |
| 秒精度逐笔示例 `md.trade_tick`（`CN.SH.600000 / 2026-12-21`，2026-12-22 同步） | 4,283 |
| `ref.instrument` | 53,531 行（BJ 399 / SH 28,125 / SZ 25,007） |
| `ref.trading_day` | 2,175 行（725 × 3 个市场） |
| 仓库元数据中的表数 | 56 |

## 2. 客户端实际使用的数据集

| 视图 / 文件 | 用途 |
|---|---|
| `md/bar/**/*.parquet` | 日线 OHLCV、周/月聚合、全部 Qlib Alpha158 因子和回测（当前物理 `freq` 只有 `1d`） |
| `md/intraday_minute/**/*.parquet` | 客户端实际用于 1m/5m/15m/30m/1h 分钟 K 线的聚合 |
| `md/trade_tick/**/*.parquet` | 秒精度逐笔样例（4,283 行，按需补；供 `md.bar_5s` 视图） |
| `md/quote_snapshot/**/*.parquet` | 最新报价、涨跌幅、成交额、52 周统计来源之一、自选/榜单 |
| `md/quote_metric/**/*.parquet` | `SHORT_TURNOVER` 等附加指标（换手率的来源） |
| `ref/instrument/**/*.parquet` | 标的 code、name、市场归属 |
| `ref/trading_day/**/*.parquet` | 交易日数量统计 |

仓库中的其他表（公司行动、财务、F10、ops 抓取记录等）原样保留，当前客户端未全部展示。

## 3. 字段事实与处理约定

### 3.1 日线 `md.bar`

- 当前物理只包含 `freq = '1d'`、`adjust_type = 'none'`；数据库契约允许物理 base `5m`（当前 0 行，按需补）。TDXView 所有价格与因子均为**未复权**，界面显式标“未复权”。`DataService.v_bars` 现已固定 `freq='1d'`，将来补 5m 行不会混入日线/因子。
- 典型字段：`instrument_id`（如 `CN.SH.600519`）、`trade_date`、`open/high/low/close`、`pre_close`、`volume`、`amount`、`turnover_pct`、`float_shares`。
- 当前仓库的 `turnover_pct`、`float_shares` 等列大量为空；因此换手率优先使用 `md.quote_metric.SHORT_TURNOVER`（`v_turnover.short_turnover`），它是最新快照的辅助指标。为空的字段没有伪造填充。
- 周/月线是客户端按日线聚合的派生结果：开盘取周期首日、最高/最低取区间极值、收盘取最后一日、成交量/额求和，时间标注取周期内最后一个真实交易日。月线以自然月为周期，周线以周五结束的 ISO 周为周期。

### 3.2 分钟线 `md.intraday_minute`

- `volume_unit = 'LOT'`（部分行会给出 `volume_multiplier`），TDXView 在返回前执行 `volume × volume_multiplier`，把“手”换算为“股”。
- 分钟表的 `amount` 当前为空；分钟图的成交量直接使用换算后的 volume，未用它伪造成交额。
- 聚合方式使用 A 股交易时段：上午 09:30–11:29 为槽位 0–119，下午 13:00–14:59 为槽位 120–239，然后按 N 分钟取整分组。这样不会把午休时间算进 K 线，也不会产生 11:30/13:00 的孤立异常柱。
- 为了控制单次查询成本，不同分钟周期只读取最近若干交易日：1m ≈ 8 个交易日、5m ≈ 30、15m ≈ 70、30m ≈ 150、1h ≈ 240。实际返回数量会因周末/节假日略多，界面会显示根数。
- 时间在 worker 输出为“上海墙上时间编码成 UTC epoch”的数字（例如 `2026-12-18 09:30` → 该日 09:30 UTC 的 epoch），前端使用同一 UTC 约定显示，确保不因时区/DST 产生错位。

### 3.3 报价与名称

- 最新快照 `quote_snapshot` 的 `name` 列可能为空；`ref.instrument.name` 提供简称。TDX 的四字简称有时带除权前缀并截断（`600519` 的原始简称是 `XD贵州茅`），TDXView 在 `data_service.py` 中维护了一个很小的 `DISPLAY_ALIASES` 映射，仅用于 UI 显示（`600519 → 贵州茅台` 等 20 个常见标的）；原始简称仍在右侧详情中显示（显示为“原始简称”）。
- 搜索会同时匹配代码、原始简称和别称，因此搜“茅台”也能找到 `600519`。
- 涨跌额优先取快照 `change`，否则 `last_price − pre_close`；涨跌幅取 `change_pct`；振幅 = `(high − low) / pre_close × 100%`。缺失值为 `null`，前端显示 `—`。
- 自选列表的 `quotes` 是轻量批量快照，不附加 52 周统计；右侧详情 `quote` 才读取最近 365 天日线计算 `week52High/week52Low`。

### 3.4 因子样本池

- `factor_universe(size)` 取最新快照 `amount DESC` 的前 N 只，默认 **300**。`amount` 为 null 的标的会被排到最后。
- 因为样本池基于**最新**成交额而不是每个历史时点的成交额，历史 IC / 回测都包含幸存者偏差。所有接口响应和 UI 都会带相同口径说明。

### 3.5 全周期聚合视图（2026-12-22 同步 streamTDX）

- `schema/warehouse_views.sql` 现在包含 `md.bar_1m`（分时点→1m，CLOSE_ONLY）、`md.bar_3m`（1m→3m，CLOSE_ONLY）、`md.trade_tick`/`md.bar_5s`（秒级逐笔→5s）、`md.bar_intraday_derived`（5m→10m/15m/30m/60m，交易时段锚定）、`md.bar_daily_derived`（1d→1w/1mo/1q/1y）以及统一读取入口 `md.bar_all`。完整契约与验证见 [DATABASE_AGGREGATION.md](DATABASE_AGGREGATION.md)。
- **只存基础事实，读取时聚合**：不写派生周期物理行。`md.bar` base 目前仍只有 1d；5m 为 0，所以 `md.bar_intraday_derived` 真实分支为空（合成验证通过）。`md.bar_1m/3m/5s` 和日线派生当前有真实/样例行。
- 当前 UI 的 `ohlcv` 仍走 `DataService` 自己的 Pandas 聚合（1m/5m/15m/30m/1h 来自 `md.intraday_minute`，1W/1M 来自 `md.bar`）；本轮同步的是数据库层，`md.bar_all` 尚未接入 UI/worker。其它 `DataService` 查询仍只读 1d 日线。
- `tools/ingest_second_ticks.py` 改为经 TDXView 的 `LiveService` 直连上游拉取 MAC 秒级逐笔，按 `instrument_id+date` 写入/替换 `md.trade_tick` 分区；`--dry-run` 只验收不写。已验证 `CN.SH.600000 / 2026-12-21` 抓取 4,283 行与同步过来的样例核心字段逐行一致。
- 离线验证：`python tools/verify_bar_aggregation.py`；2026-12-22 在 tdxview 仓库通过（1m=240 行/日、3m=80 行/日、5s=2,746 根，1w/1mo/1q/1y 全量一致）。结果存档 `docs/test-artifacts/warehouse-aggregation.txt`。

## 4. 更新数据

- 仓库路径优先级：环境变量 `TDXVIEW_WAREHOUSE_ROOT` → 开发目录 → 打包资源目录 → 可执行文件相邻目录。
- 替换仓库后重启应用即可；`health`、区间端点、因子缓存键会自动使用新的 `asOf`。
- 派生因子缓存在 `userData/factor-cache`。如修改了同一天的数据但 `asOf` 未变，请手动清空该目录（或设置 `TDXVIEW_CACHE_DIR` 指向新的空目录）。
- 离线维护工具：`python tools/warehouse_admin.py check`、`python tools/verify_history_orders_canonical.py --sample 1000`、`python tools/verify_bar_aggregation.py`、`python tools/ingest_second_ticks.py CN.SH.600000 --date 2026-12-21`。
- 旧的 C++ Socket 服务、时序回填和上游校验脚本在 `legacy/`，TDXView 不构建/启动它们。实时 overlay 使用 `app/worker/opentdx` 的旧 Python TDX 客户端（从 Git 历史恢复，MIT）直接连上游；它不把实时 bar 写入仓库，因此当前 `asOf` 不会自动变成今天。新收盘数据要另行拉取、校验、生成 finalized 快照后替换仓库（尚未实现自动流程）。

## 5. 仓库限制

- 无逐笔成交、Level-2 盘口或推送式实时行情；默认报价是截止日快照。可选的实时模式约 15 秒轮询上游（当前标的、自选与图表），不是逐笔/交易级实时；其它榜单仍保留本地快照日期。
- 没有复权因子、除权调整序列；公司行动表保留但未用于调整日线。
- 快照缺少的字段（例如 PE、量比、总市值）没有引入外部数据源，界面用 `—` 表示。
- 分钟线表的数据质量字段可能为 `PARTIAL`，这是源仓库采集时的质量标记，TDXView 不修改它。
