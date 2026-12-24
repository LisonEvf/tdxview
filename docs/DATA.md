# 本地行情仓库

TDXView 的历史行情由本机 canonical Parquet 仓库提供，查询时通过 DuckDB `read_parquet` 只读访问。
唯一的运行时写入者是显式开启的「收盘自动落库」（见 [RUNTIME_INGEST.md](RUNTIME_INGEST.md)）：

```text
data/warehouse/2026_12_parquet/
```

随仓库分发的基准快照最新交易日为 **2026-12-18**；界面上的「本地快照 · 2026-12-18」表示数据截至日。默认不连接上游。可选实时 overlay 通过 worker 出站连接 TDX 上游 TCP，只用于显示，不写回仓库，也不参与因子与回测，详见 [LIVE_MARKET.md](LIVE_MARKET.md)。另一个独立开关「收盘自动落库」会在 15:30 后写入最新一个已收盘交易日（日线/分钟线/快照/日历/新增标的），每次一个交易日，不会补历史。

> 完整仓库约 4.5 GiB，不随 Git 分发。可以把兼容仓库放到默认路径，或通过 `TDXVIEW_WAREHOUSE_ROOT` 指向它。
> 没有仓库也能启动：数据集缺失时用 canonical schema 建零行视图（`health.hasHistory=false`），界面进入空态，
> 可开启收盘自动落库从最新收盘日开始累积。只靠运行时落库只有采集日起的样本，不能替代完整历史。

路径解析优先级：`TDXVIEW_WAREHOUSE_ROOT` → 开发目录 `../data/warehouse/2026_12_parquet` → 打包资源目录 → 可执行文件相邻目录 → 当前 / 上级目录的 `data/warehouse/2026_12_parquet`。

## 1. 数据概览

| 项目 | 数量 |
|---|---:|
| 日线 `md.bar` 记录 | 3,899,555 |
| 日线覆盖标的 | 5,583 |
| 日线区间 | 2023-12-21 → 2026-12-18 |
| 交易日 | 725 |
| 分钟线记录 `md.intraday_minute` | 936,452,880 |
| 分钟线覆盖标的 | 5,583 |
| 分钟线每日点数 | 240（09:30–11:29、13:00–14:59） |
| 最新交易日快照 `md.quote_snapshot` | 5,587 |
| `md.quote_metric` | 44,696 行（8 个指标 × 5,587） |
| 秒精度逐笔样例 `md.trade_tick`（`CN.SH.600000 / 2026-12-21`） | 4,283 |
| `ref.instrument` | 53,531 行（BJ 399 / SH 28,125 / SZ 25,007） |
| `ref.trading_day` | 2,175 行（725 × 3 个市场） |
| 仓库元数据中的表数 | 56 |

## 2. 客户端实际使用的数据集

| 视图 / 文件 | 用途 |
|---|---|
| `md.bar/**/*.parquet` | 日线 OHLCV、周 / 月聚合、全部 Qlib Alpha158 因子与回测（物理 `freq` 目前只有 `1d`） |
| `md.intraday_minute/**/*.parquet` | 1m / 5m / 15m / 30m / 1h 分钟 K 线的聚合来源 |
| `md.trade_tick/**/*.parquet` | 秒精度逐笔样例（4,283 行，按需补；供 `md.bar_5s` 视图） |
| `md.quote_snapshot/**/*.parquet` | 最新报价、涨跌幅、成交额、52 周统计、自选与榜单 |
| `md.quote_metric/**/*.parquet` | `SHORT_TURNOVER` 等附加指标（换手率来源） |
| `ref.instrument/**/*.parquet` | 标的 code、name、市场归属 |
| `ref.trading_day/**/*.parquet` | 交易日数量统计 |

仓库中的其他表（公司行动、财务、F10、ops 抓取记录等）原样保留，客户端尚未全部展示。

## 3. 字段与处理约定

### 3.1 日线 `md.bar`

- 当前物理只包含 `freq = '1d'`、`adjust_type = 'none'`；数据库契约允许物理 base `5m`（当前 0 行，按需补）。`DataService.v_bars` 固定过滤 `freq='1d'`，避免未来补入的 5m 行混进日线 / 因子。
- 典型字段：`instrument_id`（如 `CN.SH.600519`）、`trade_date`、`open/high/low/close`、`pre_close`、`volume`、`amount`、`turnover_pct`、`float_shares`。
- 当前仓库的 `turnover_pct`、`float_shares` 等列大量为空；换手率优先使用 `md.quote_metric.SHORT_TURNOVER`。为空的字段不伪造填充。
- 周 / 月线是客户端按日线聚合的派生结果：开盘取周期首日、最高 / 最低取区间极值、收盘取最后一日、成交量 / 额求和，时间标注取周期内最后一个真实交易日。月线以自然月为周期，周线以周五结束的 ISO 周为周期。
- 界面提供不复权 / 前复权 / 后复权读取结果；复权在读取时由 `pre_close` 关系计算，不修改仓库，见 [CHART_AND_ALERTS.md](CHART_AND_ALERTS.md)。

### 3.2 分钟线 `md.intraday_minute`

- `volume_unit = 'LOT'`（部分行有 `volume_multiplier`），TDXView 在返回前执行 `volume × volume_multiplier`，把「手」换算为「股」。
- 分钟表 `amount` 当前为空；分钟图的成交量使用换算后的 volume，不用它伪造成交额。
- 聚合按 A 股交易时段分桶：上午 09:30–11:29 为槽位 0–119，下午 13:00–14:59 为槽位 120–239，再按 N 分钟分组，午休不算进 K 线。
- 为控制单次查询成本，各分钟周期只读取最近若干交易日：1m 约 8 日、5m 约 30、15m 约 70、30m 约 150、1h 约 240；界面显示实际根数。
- worker 输出的时间为「上海墙上时间编码成 UTC epoch」的数字，前端使用同一 UTC 约定显示，跨时区一致。

### 3.3 报价与名称

- `quote_snapshot.name` 可能为空，`ref.instrument.name` 提供简称。TDX 的四字简称有时带除权前缀并截断（如 `XD贵州茅`）；界面显示别称（`600519 → 贵州茅台` 等常见标的），并保留「原始简称」。
- 搜索同时匹配代码、原始简称与别称，搜「茅台」也能找到 `600519`。
- 涨跌额优先取快照 `change`，否则 `last_price − pre_close`；涨跌幅取 `change_pct`；振幅 = `(high − low) / pre_close × 100%`。缺失值为 `null`，前端显示 `—`。
- 自选列表的 `quotes` 是轻量批量快照；右侧详情 `quote` 才读取最近 365 天日线计算 `week52High / week52Low`。

### 3.4 因子样本池

- 自研/Alpha158 的因子研究统一使用 **历史 PIT 动态样本池**（`dataVersion=rd_hfq_pit_amount_v1`）：每个交易日按**当日**成交额取前 N 只，默认 **300**；不再用最新成交额倒推历史样本。成员资格由 `DataService.load_research_panel()` 生成，`factor_universe()` 仅保留为最新快照查询接口。
- 研究价格使用**后复权（HFQ）**：沿用现有除权链，OHLC 乘后复权因子、成交量反向缩放、成交额不变；由于 HFQ 是前缀稳定的，删掉未来数据不会改变历史复权价。`DataService.load_research_panel()` 先在完整历史上算复权价与标签，再只取当日入池行做横截面评价。
- 仓库只含当前上市标的，退市历史缺失；仍未建模停牌、涨跌停、ST、行业与市值控制，因此幸存者偏差**未完全消除**。界面与接口必须保留这些警告，不能把 PIT 样本池说成“无偏”。完整规则见 [FACTOR_MINING_MANUAL.md](FACTOR_MINING_MANUAL.md) 与 `FactorService._sample()`。

### 3.5 读取时聚合视图

`schema/warehouse_views.sql` 在基础表上定义了一组读取时派生的 K 线视图，物理只保存基础事实，不把派生周期写成物理行：

| 视图 | 来源 / 用途 |
|---|---|
| `md.bar_1m`、`md.bar_3m` | 分时点 → 1m / 3m；原始分钟数据没有真实 OHLC 时使用 `CLOSE_ONLY`，不伪造 high / low |
| `md.bar_5s` | 秒级逐笔 `md.trade_tick` → 5 秒 OHLCV |
| `md.bar_intraday_derived` | `md.bar` 的 `5m` base → 10m / 15m / 30m / 60m（当前 5m base 为 0 行，需先补数据） |
| `md.bar_daily_derived` | 日线 → 周 / 月 / 季 / 年 |
| `md.bar_all` | 统一读取入口；查询时请带 `instrument_id` / `freq` / `trade_date` 条件 |

工作台的 `ohlcv` 查询目前使用 worker 自己的 Pandas 聚合（分钟周期来自 `md.intraday_minute`，周 / 月来自 `md.bar`），`md.bar_all` 是给离线 DuckDB 查询的统一入口。视图的完整定义见 [schema/warehouse_views.sql](../schema/warehouse_views.sql)；可用 `python tools/verify_bar_aggregation.py` 做只读校验。

## 4. 更新与校验

- 替换仓库后重启应用即可；`health`、区间端点与因子缓存键会自动使用新的 `asOf`。
- 运行时落库成功后 worker 会自动重建视图、清空 health / 查询缓存，新 `asOf` 被界面读到后重载数据；
  因子缓存键包含 `asOf`/`dailyBars`，不会复用旧快照的结果。`ops/runtime_ingest/completed-<date>.json`
  记录已落库日期，`pending-<date>.json` 表示未完成、下次重试会覆盖同名按日分区。
- 派生因子缓存在 `userData/factor-cache`。如果修改了同一天的数据但 `asOf` 未变，请清空该目录，或用 `TDXVIEW_CACHE_DIR` 指向新的空目录。
- 离线维护工具：`python tools/warehouse_admin.py check`、`python tools/verify_history_orders_canonical.py --sample 1000`、`python tools/verify_bar_aggregation.py`、`python tools/ingest_second_ticks.py CN.SH.600000 --date 2026-12-21`。
- 旧的 C++ Socket 服务、回填与校验脚本归档在 `legacy/`，不参与运行。实时 overlay 使用 `app/worker/opentdx` 的 Python TDX 客户端直接连接上游；它不把实时 bar 写入仓库，因此仅开实时时 `asOf` 不会变成今天。新收盘数据可由显式开启的「收盘自动落库」（worker 内的 `IngestService`）写入：收盘后拉取最新已收盘交易日，按 canonical schema 校验并原子写入按日分区，然后刷新视图/`asOf`。

## 5. 仓库限制

- 不包含 Level-2 盘口或推送式实时行情；默认报价是截至日快照。可选实时模式约 15 秒轮询（当前标的、自选与图表），不是逐笔 / 交易级实时，其他榜单仍保留本地快照日期。
- 仓库不保存复权因子或除权调整序列；界面的前 / 后复权由读取时计算，公司行动表保留但未用于直接调整日线。
- 缺失字段（如 PE、量比、总市值）没有引入外部数据源，界面以 `—` 表示。
- 分钟线表的质量字段可能为 `PARTIAL`，这是源仓库采集时的质量标记，TDXView 不修改它。
