# 历史回补（UI 选择范围）

设置页的「历史回补（选择范围）」模块（空态页也有「回补历史数据」入口）用于从 TDX 上游
回补一段**历史日期范围**到 canonical Parquet 仓库。它与「收盘自动落库」互补：

| | 收盘自动落库 | 历史回补 |
|---|---|---|
| 触发 | 交易日 15:30 后自动，或手动「立即落库最新收盘日」 | 用户选择范围后手动开始 |
| 范围 | 最新一个已收盘交易日 | `start → end`，可勾选日线 / 分钟线、全市场 / 仅自选 |
| 写入 | 日线、分钟线、真实报价快照、指标、日历、缺失标的 | 历史日线、历史分钟线、日历、缺失标的；最新回补日可能生成推导快照 |
| 是否覆盖已有 | 只落最新日；已有则跳过 | **只补缺失**：已有数据的交易日不覆盖、不重复写 |

## 1. 界面

- **开始日期 / 结束日期**：`YYYY-MM-DD`；默认从 `health.asOf` 次日到今天（空仓库时为近 90 天）。
- 快捷预设：近 1 月 / 近 3 月 / 近 1 年 / 全部（最早 2014-01-01）/ asOf 之后。
- **数据范围**：`日线`（默认勾选）、`分钟线`（较慢；勾选会自动勾上日线）。
- **标的范围**：全市场 A 股，或「仅当前自选」（使用当前 `favorites` 列表）。
- 界面显示粗估工作日数 / 标的数 / 分钟线请求数；分钟线大范围会警告耗时。回补可随时
  「停止回补」（已写入的按日分区保留，下次只补剩下的缺失日期）。
- 回补完成会经 `backfill_status` 被渲染层发现，自动重新读取 `health`、刷新图表 / 榜单 /
  `asOf`，并清空因子内存缓存。

## 2. 数据契约

### 日线 `md.bar`

- 每个标的取 `stock_kline(DAILY, count=count)` 的**未复权**序列，以及一份 `adjust=QFQ` 的
  前复权序列；`count` 由 `start` 到今天的自然日估算（`days*0.8+40`，下限 60、上限 4000），
  不是只请求所选区间——这样才能拿到 `start` 之前的最后一根 bar 做前收。
- `pre_close`：默认等于前一个交易日未复权 close；若 QFQ 序列推出的
  `raw_close_D × qfq_close_{D-1} / qfq_close_D` 与前收差异超过 `max(0.005, 0.1%)`，使用该
  推导值并在 `extra.preCloseSource` 标 `QFQ_IMPLIED`，否则标 `PREV_CLOSE`。这样除权除息日的
  `pre_close/前收` 调整链仍成立；真实仓库抽样 25 只 × 约 290 个交易日，23 个除权日的推导值
  与既有 `md.bar.pre_close` 一致（个别日期可能不同，按 QFQ 上游口径）。
- 写入 `md/bar/year=<YYYY>/data_backfill_<YYYY-MM-DD>.parquet`；只写所选范围里本地**没有
  任何日线**的交易日。某标的当天无 bar（停牌/未上市）自然跳过，不补 NULL 行。
- 不写 `md.bar` 的 `turnover_pct` 之外派生字段都是原值；`up_count/down_count` 等为空。

### 分钟线 `md.intraday_minute`

- 按交易日调用 `stock_tick_chart(date=D)`，把分时点写成 240 槽（09:30–11:29 /
  13:00–14:59）的 canonical 行：`volume` 为每分钟手数（LOT），
  `volume_multiplier=100`；`last_price`/`avg_price` 来自分时点；`amount` 为空；
  240 点齐全 `quality=OK`，否则 `PARTIAL`。真实对照：`sum(volume)` 与既有
  `data_0.parquet` 一致，`avg_price` 与旧 `HistoryOrders` 来源存在小数级差异。
- 写入 `md/intraday_minute/trade_date=<D>/data_backfill.parquet`；只写本地 `v_minutes`
  没有任何行的日期。逻辑是**按日整体缺失**判定；不补某个日期里只有部分标的的情况。
- 逐标的逐日请求，大范围非常慢；建议缩小日期 / 选「仅当前自选」/ 先只回补日线。

### 参考数据与推导快照

- `ref.trading_day`：对所选范围内 `v_trading_day`（CN.SH）缺失的交易日，写一条本次的
  `data_backfill_<ts>_<id>.parquet`（每市场 3 行；`calendar_source=RUNTIME_INGEST` 同款
  结构，`source_protocol=quotation.K_Line`）。
- `ref.instrument`：用 `stock_list` 补齐仓库尚缺失的 A 股参考行，写
  `ref/instrument/runtime/data_backfill_<ts>_<id>.parquet`，已存在 symbol 不重复写。
- **推导收盘快照**：仅当所选日线的**最新回补日**比现有 `v_quotes` 最大日期更新时，才用该日
  日线生成 `md/quote_snapshot/trade_date=<D>/data_backfill.parquet`，以便最新截面榜/搜索
  不落后于 `asOf`。它明确标记：
  - `quote_at_basis = DERIVED_EOD`
  - `source_protocol = derived.md.bar`
  - `quality = DERIVED`
  - `extra = {"ingest":"tdx-backfill","derivedFrom":"md.bar",...}`
  - `quote_at = D 15:00`（无逐笔时点含义）；`open/high/low/last_price/prev_close/volume/
    amount/turnover_pct/float_shares/change/change_pct` 由日线推导；买卖盘口、PE、总股本、
    内外盘为空。
- **不做的事**：不伪造历史真实报价快照（简单 TDX 报价只有最新时点）；不补 `quote_metric`；
  不写 `md.intraday_minute_meta` 等旧表；不更新 `ops.dataset_manifest` / `ops.schema_version`
  （同运行时落库，应用不依赖；离线 `warehouse_admin check` 可能提示 manifest 漂移）。
- `v_turnover` 以 `max(v_quotes.trade_date)` 为准，避免历史日线推导快照后混入旧日期指标；
  该日无 quote_metric 时，换手率回退到快照自身 `turnover_pct`。

## 3. 幂等、失败与并发

- 已有日期判定来自当前 DuckDB 视图（`v_bars` / `v_minutes` / `v_trading_day`）。只拉缺失日期
  并在写入前按日期切分，因此与既有回填文件不会重复。
- 文件名对日线 / 分钟线按日期固定：`data_backfill_<date>.parquet` / `data_backfill.parquet`；
  重复失败重试覆盖同一日文件。日历 / 标的文件带本次 run 的随机后缀，只在缺失时创建。
- 进程中途失败或停止：已 `os.replace` 的日期会保留；退出前（`finally`）如有已发布文件会
  刷新视图与因子缓存。下次回补重新计算缺失日期，只补剩下的。
- 与收盘自动落库共用同一把**非阻塞 writer lock**：回补运行时，自动落库 / 手动落库会跳过
  或被拒绝（`INGEST_BUSY` / `BACKFILL_BUSY`），反之亦然；不会同时写仓库。
- 日线缓冲放在系统临时目录的磁盘 DuckDB 表中，全部拉完后按日期 `COPY ... TO` 再原子
  `os.replace`；分钟线按日逐个 `_ParquetBuilder` 写入（一轮只持有一个交易日的缓冲）。

## 4. 协议方法

| 方法 | 参数 | 说明 |
|---|---|---|
| `backfill_status` | — | `running / cancelling / phase / progress{done,total,unit,currentDate} / job / lastRun / limits / asOf` |
| `backfill_start` | `{start, end, datasets?: ["daily","minute"], symbols?: ["CN.SH.600000", ...]}` | 校验范围后启动后台线程；已有 writer 时 `BACKFILL_BUSY`；参数错误为 `INVALID_ARGUMENT` |
| `backfill_cancel` | — | 下一次检查点停止；已写入的按日数据保留 |

`phase`：`idle → planning → daily → minute → writing → done | skipped | error | cancelled`。

## 5. 已知边界

- 最早日期 `2014-01-01`；上游实际可提供的历史从约 2014-08 开始（TDX 000001 探测），早于此
  的日期不在 `bench_dates` 中。单次日线 `count` 上限 4000。
- 之前日期选定后若上游没有数据、上游限流、网络中断，会按失败计数报告；日线全无数据时直接
  失败，分钟线全无数据时直接失败。部分标的失败不会回滚已取到的行（会留下计数提示）。
- 只按「交易日整体是否存在」判断缺失；不会把某日缺失的部分 symbol 补齐，也不会覆盖已有
  的部分数据（这部分应由后续回补/重建处理）。
- 推导快照是每只股票 EOD 聚合，不是盘口快照；只能保证最新截面在 `asOf` 之后可用，不能让
  历史日期的 `quote` 变成真实历史报价。
- 分钟线全市场 × 多月的请求量极大（约 `交易日 × 标的` 次），可能数小时；界面有粗估与告警，
  未设置硬上限。回补过程可停止。
- 打包 `portable` 仓库在临时目录，落库/回补不持久化，需要 `TDXVIEW_WAREHOUSE_ROOT` 指向
  可写目录。

## 6. 测试

```powershell
cd app
python -m unittest worker.tests.test_backfill -v
python -m unittest worker.tests.test_ingest -v
npm run typecheck
npm run test:unit
```

`tests/test_backfill.py` 用离线假上游覆盖：区间日线回补（含 QFQ 推导除权前收）、仅补缺失、
两段区间叠加、日线后补分钟线、日线+分钟线一次回补、推导快照 provenance、writer lock 与
参数校验、因子缓存失效。真实上游小样本冒烟（2 只 × 2026-09-18..30，日线+分钟线 3 秒完成）
与既有仓库逐值核对：close/volume 一致，除权日 `pre_close` 一致，分钟 `point_index`/
`last_price`/`volume` 一致。
