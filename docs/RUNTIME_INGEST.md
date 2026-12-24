# 收盘自动落库（运行时增量）

TDXView 的历史研究路径默认只读本地 Parquet。**运行时落库**是另一个显式开关：
没有历史仓库时应用也能启动，并在你开启后于交易日收盘（15:30）之后把**最新一个已收盘交易日**
写入同一个 canonical 仓库。它不是回补工具：从第一次采集开始只能逐日向前累积。
要补历史日期范围，用设置页的「历史回补（选择范围）」，见 [BACKFILL.md](BACKFILL.md)。

```text
TDXView 渲染层（空态 / 设置页）
  │  ingest_status / ingest_configure / ingest_run（IPC 白名单）
  ▼
Python worker — IngestService（后台线程）
  │  出站 TCP → TDX 上游（opentdx，与实时 overlay 相同主机）
  ▼
md.bar / md.intraday_minute / md.quote_snapshot / md.quote_metric
ref.instrument / ref.trading_day
  │  临时文件 → os.replace → DataService.refresh()
  ▼
DuckDB 视图重建 · health.asOf 前进 · 新快照可立即查询
```

## 1. 空仓库也能启动

- 缺少整个仓库目录、目录为空、或只缺部分数据集时，`DataService` 仍可启动；不存在目录会被创建。
- 没有任何 Parquet 文件的数据集使用 canonical schema 建一个**带类型的零行视图**
  （`app/worker/warehouse_schema.py`，由 `schema/warehouse_fields.csv` 生成）。
- `health()` 新增 `hasHistory`；空仓库时 `asOf` 为 `null`、各类计数为 0。
- 渲染层看到 `hasHistory=false` 时进入空态页：不再发起 quote / factor / 回测请求，也不挂载
  实时图表；页面显示仓库路径、落库进度、「立即落库最新收盘日」按钮与「打开设置」入口。
  设置中可开启「收盘自动落库」。落库完成并自动重载后恢复正常工作区与实时 overlay。
- 一旦落库完成并刷新 health，界面自动重新载入图表与榜单。

> 只靠运行时累积，仓库存的是从首个采集日开始的样本；要立刻做因子评价、轮动与回测，
> 仍然需要先放置完整仓库或使用离线回补。`asOf` 前进后，旧的因子结果不会自动变可信。

## 2. 开关与调度

- **默认关闭**，不发送任何上游请求。设置保存在 `userData/ingestion/state.json`；
  设置页 →「收盘自动落库」复选框写 `ingest_configure {enabled}`。
- 开启后 worker 的调度线程每 30 秒检查一次（`pollSeconds`）；手动按钮调用
  `ingest_run`，可选 `date`（`YYYY-MM-DD`）。
- 仅在**交易日 15:30 之后**才会自动尝试（`CLOSE_READY`）。周末也允许检查，用于
  补上关机期间错过的最近一个交易日；节假日探测到 `latest <= asOf` 会跳过。
- 每次自动尝试最多 3 次/自然日；失败后默认至少间隔 10 分钟重试。
- 目标决策：若存在未完成的 pending 标记 → 继续该日期；否则取上游 000001 日线的
  最新交易日；若 `latest <= asOf` → 跳过「已是最新交易日」；否则落该日。
- 手动指定未来日期、或在 15:30 前指定「今天」会被拒绝；盘中不落库。
- 手动 `date` 早于上游最新交易日时，只落该日可回取的历史日线/分钟线、交易日历与缺失的参考标的；
  **不写 `quote_snapshot` / `quote_metric`**——简单报价接口只有最新时点，不能拿来冒充旧日期。
  pending 重试若跨了交易日也按同一规则处理；等下一轮再落最新日的报价。

## 3. 每次写入什么

| 数据集 | 来源 | 说明 |
|---|---|---|
| `md.bar` | `stock_kline(DAILY, count=4)`，取目标日 | 全市场 A 股代码前缀过滤：SH 60/68、SZ 00/30、BJ 43/83/87/92；`freq='1d'`、未复权；`pre_close` 优先取同日收盘报价，否则取上一根日线 |
| `md.intraday_minute` | `stock_tick_chart(date=目标日)` | 240 点/交易日：`point_index` 按 09:30–11:29 / 13:00–14:59；上游 `vol` 是每分钟手数，写 `volume` + `volume_multiplier=100`，`last_price` / `avg_price` 来自分时点；不足 240 点标 `PARTIAL` |
| `md.quote_snapshot` | `stock_quotes`（每批 ≤80 只） | 收盘价、开高低、昨收、成交量/额、换手、内外盘；简单报价只有 1 档买卖，`bid2..5/ask2..5` 为空 |
| `md.quote_metric` | 同一批报价里的短换手/活跃度/涨速等 | 7 个指标：`SHORT_TURNOVER`（用 turnover %）、`ACTIVITY`、`RISE_SPEED`、`OPENING_RUSH`、`VOL_RISE_SPEED`、`AMOUNT_2M`、`OPEN_AMOUNT`；缺失的指标不写 |
| `ref.instrument` | `stock_list`（仅 A 股前缀） | **只写仓库里还缺少的 symbol**，写入 `ref/instrument/runtime/…`，避免 join 重复 |
| `ref.trading_day` | 由日线存在推定开市 | 每市场一行（CN.SH/SZ/BJ），`calendar_source=RUNTIME_INGEST` |

写入的文件名按日期确定，重跑同一天会覆盖而不是追加：

```text
md/bar/year=<YYYY>/data_runtime_<YYYY-MM-DD>.parquet
md/intraday_minute/trade_date=<YYYY-MM-DD>/data_runtime.parquet
md/quote_snapshot/trade_date=<YYYY-MM-DD>/data_runtime.parquet
md/quote_metric/trade_date=<YYYY-MM-DD>/data_runtime.parquet
ref/trading_day/data_runtime_<YYYY-MM-DD>.parquet
ref/instrument/runtime/data_runtime_<YYYY-MM-DD>.parquet
```

### 原子性、断点与幂等

- 落库开始前写 `warehouse/ops/runtime_ingest/pending-<date>.json`；成功写完所有分区并通过
  `health.asOf == 目标日` 校验后写 `completed-<date>.json` 并删除 pending。
- 每个 Parquet 先写同目录临时文件再 `os.replace`。中途失败/关机留下 pending，下次自动
  或手动会重新落该日（覆盖同名文件，不会产生重复行）。
- 已有本地快照里的交易日（没有 pending 标记）视为已完成，不重复落库；也可通过
  `completed-<date>.json` 判定。
- 写完后 `DataService.refresh()` 重建全部视图、清空 health / quote / adjust / momentum
  缓存；`asOf` 前进后因子缓存键（含 asOf/dailyBars）自然换新，不返回旧结果。

## 4. 边界与已知限制

- **不是回补。** 一次落一个交易日；不补历史缺口，不重建更早的分钟/日线。
- 全市场逐只请求日线与分时（5,500+ 只 × 两次），一个交易日通常需要数分钟；界面保持可
  用并可查看进度，失败会重试。上游限流、断线或停牌会留下 `missingDaily/minutes` 计数或
  少量缺失。
- 简单报价缺少市值、PE、行业等字段；这些列留空，不伪造。日线仅当日行情的 OHLC 来自
  `stock_kline`；`up_count/down_count` 等字段为空。
- 新快照只影响 `asOf` 之后；涨停/ST/退市等 G0b 数据缺口仍然存在。
- 运行时落库不更新 `ops.dataset_manifest` / `ops.schema_version` 等离线维护台账；应用
  `health`/`asOf` 不依赖它们。停机后可用 `tools/warehouse_admin.py` 的维护命令重建 manifest；
  在此之前其一致性检查会提示文件数/行数漂移。
- 打包版把仓库放在 `resources/` 下；`portable` 每次解包到临时目录，运行时落库不会持久化。
  需要持久化请用 `TDXVIEW_WAREHOUSE_ROOT` 指向可写目录（例如 `D:\tdxdata\2026_12_parquet`）。
- 落库的开关与实时 overlay 独立：实时是一段内存显示，不写仓库；落库只写**已收盘**数据，
  不会把盘中 overlay 当作 finalized 数据。

## 5. 协议方法

| 方法 | 参数 | 返回 |
|---|---|---|
| `ingest_status` | — | 开关、running、phase、progress、targetDate、lastRun、history、schedule、hasHistory/asOf |
| `ingest_configure` | `{enabled: boolean}` | 同上（持久化到 userData） |
| `ingest_run` | `{date?: "YYYY-MM-DD"}` | 立即启动后台任务并返回状态；已有任务时 `INGEST_BUSY` |

`phase`：`idle → probing → universe → daily → minutes → quotes → writing → done | skipped | error`。
`progress` 在 daily / minutes / quotes 阶段给出 `done/total`。

历史范围回补是另一组方法（`backfill_status` / `backfill_start` / `backfill_cancel`），与
`ingest_*` 共用 writer lock；详见 [BACKFILL.md](BACKFILL.md)。

## 6. 测试

```powershell
cd app
python -m unittest worker.tests.test_ingest -v
python -m unittest worker.tests.test_services -v
npm run typecheck
npm run test:unit
```

`test_ingest.py` 用可注入的假 `opentdx` 客户端覆盖：空仓库启动、单日全链路落库与视图刷新、
自动目标解析、收盘前拒绝、失败 pending/重试恢复、设置持久化、自动调度触发与分钟索引/单位。
真上游冒烟可用 `docs/RUNTIME_INGEST.md` 所述方法，只对子集股票试跑并写入临时仓库。
