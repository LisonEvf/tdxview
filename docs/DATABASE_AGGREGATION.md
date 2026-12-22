# 数据库 K 线存储优化：只存基础周期，读取时聚合全周期

**状态：已从 streamTDX 的数据库优化同步（2026-12-22）。** 本仓库原来只读 `<repo>/data`；本次同步的是数据库 schema / 视图 / 工具 / 样例秒级逐笔分区，`schema/warehouse_views.sql` 现在与 streamTDX 相同。

## 1. 存储契约

物理只保存基础事实，不再把派生周期写成物理行：

| 基础事实 | 存储 | 当前数据 |
|---|---|---:|
| 日线 `md.bar` `freq='1d'` | 物理 Parquet | 3,899,555 行 |
| 5 分钟线 `md.bar` `freq='5m'` | 物理 Parquet（待按需补） | 0 行 |
| 分时分钟点 `md.intraday_minute` | 物理 Parquet | 936,452,880 行 |
| 秒精度逐笔 `md.trade_tick` | 物理 Parquet（按请求的标的-日补） | 示例分区 4,283 行（`CN.SH.600000 / 2026-12-21`） |

由 `schema/warehouse_views.sql` 在**读取时**派生的 K 线视图：

| 读取视图 | 来源 | 口径 |
|---|---|---|
| `md.bar_1m` | `md.intraday_minute` | 分时点 → 1 分钟；`close=last_price`，open/high/low 为 NULL，`ohlc_quality='CLOSE_ONLY'`，不伪造 OHLC |
| `md.bar_3m` | `md.bar_1m` | 由 1m 聚合，保持 `CLOSE_ONLY`；按 `ref.trading_session` 锚定 |
| `md.bar_5s` | `md.trade_tick` | 秒级逐笔 → 5 秒 OHLCV，半开 `[L-5s, L)`；只用 `SECONDS_SINCE_MIDNIGHT` 且非 `AFTER_HOURS` 行 |
| `md.bar_intraday_derived` | `md.bar` `freq='5m'` | 10m/15m/30m/60m，按 `ref.trading_session` 交易时段分桶，不跨午休；当前无 5m base，所以真实行暂时为空（合成测试已通过） |
| `md.bar_daily_derived` | `md.bar` `freq='1d'` | 1w / 1mo / 1q / 1y 按日历桶聚合，不跨 `adjust_type`；`trade_date`/`bar_time` 取桶内最后实际交易日 |
| `md.bar_all` | `md.bar` + 上述全部派生视图 | 统一读取入口；请务必带 `instrument_id`/`freq`/`trade_date` 条件（无过滤全表会扫 936M 分钟点） |

聚合约定：`open=首根 open`、`high=max`、`low=min`、`close=末根 close`、`volume/amount=sum`、`bar_count=sum(bar_count)`、`is_complete=bool_and(child is_complete)`；`extra.derived_from`、`extra.bucket_start` 记录派生来源。不同 `adjust_type` 不相混。

### 5 秒与 1m/3m 的细节

- **5s**：桶 `[L-5s, L)`；开盘前竞价并入第一个 `09:30:05`，上午最后桶夹到 `11:30:00`，下午夹到 `15:00:00`（含收盘竞价）；`AFTER_HOURS` 和午休剔除。`amount=sum(price×volume_shares)`，`bar_count`=秒级 tick 行数。
- **1m**：`bar_time=minute_at+1 分钟`，一个分时点一行；**没有**真实分钟 high/low 时用 NULL + `CLOSE_ONLY`，不把最后价伪装成 OHLC。
- **3m**：在 `md.bar_1m` 上每 3 根一桶，不造 OHLC，沿用 `CLOSE_ONLY`；桶尾夹到 session 结束。
- **10m/15m/30m/60m**：必须等 `md.bar` 有 `freq='5m'` 物理行；不要用无 high/low 的分时点假装能还原真实 K 线。当前仓库 5m base 为 0 行。
- **周/月/季/年**：从 1d 计算；周按 `date_trunc('week')` / 月 `date_trunc('month')` / 季 `date_trunc('quarter')` / 年 `date_trunc('year')`。

## 2. 怎么查

从仓库根目录执行（DuckDB）：

```powershell
duckdb -c ".read schema/warehouse_views.sql" `
  -c "SELECT bar_time, open, high, low, close, volume, bar_count FROM md.bar_all WHERE instrument_id='CN.SH.600000' AND freq='60m' AND trade_date BETWEEN DATE '2026-12-01' AND DATE '2026-12-18' ORDER BY bar_time;"
```

当前真实数据下可以立即验证：

```sql
SELECT freq, count(*) FROM md.bar_all
WHERE instrument_id='CN.SH.600000' AND trade_date BETWEEN DATE '2026-12-10' AND DATE '2026-12-18'
GROUP BY freq ORDER BY 1;
-- 1d / 1m / 1w / 1mo / 1q / 1y；另有 2026-12-21 的 5s 示例分区（该日期无 1d）
```

工作台当前仍由 `DataService` 从 `md.intraday_minute` 在 Pandas 中聚合 UI 的 `1m/5m/15m/30m/1h` 和从 `md.bar` 聚合 `1W/1M`；本轮同步的是**数据库层**（视图/只读验证工具/秒级逐笔样例），没有把 UI 的 `ohlcv` 路径切到 `md.bar_all`（streamTDX 那边也同样尚未把在线 `/api/v1/klines` 切过去）。这次还给 `DataService.v_bars` 加了 `freq='1d'` 过滤，避免以后按需补 5m 进 `md.bar` 时把 5m 混进日线/因子。

## 3. 秒精度逐笔按需入库

`schema` 里的 `md.trade_tick` **不是**在 1m/5m 之上聚合的；它是额外的秒精度事实表。`tools/ingest_second_ticks.py` 在 TDXView 里已改为使用本地 `live_service.LiveService`（不再依赖 streamTDX HTTP 的 `/api/v1/documents/...`）：

```powershell
# 只查询/打印，不落盘
python tools\ingest_second_ticks.py CN.SH.600000 --date 2026-12-21 --dry-run

# 写入/替换该标的当天的 canonical md.trade_tick 分区
python tools\ingest_second_ticks.py CN.SH.600000 --date 2026-12-21
```

它分页读取 MAC `SymbolTransaction`（0x122F，`time_sec` 秒粒度）并只写该日的 `mac.SymbolTransaction` 分区：重跑是按 `instrument_id + trade_date + source_protocol` 替换，不会累计重复。与 streamTDX 版本相比仅替换了数据抓取入口为 TDXView worker 的旧 TDX Python 客户端，规范字段、排序与输出 schema 保持一致。

当前仓库已同步 streamTDX 的示例分区：`CN.SH.600000 / 2026-12-21`，4,283 行 → `md.bar_5s` 2,746 根。实际用适配后的 ingest 工具向临时 root 拉取该日 5 页/4,283 行，与样例的 4,283 行 `instrument_id/market_key/trade_date/event_at/event_time_raw/time_basis/seq_in_day/seq_basis/row_ordinal/price/volume/volume_unit/volume_multiplier/volume_shares/side/side_raw/trade_count/source_protocol/quality/extra` 核心字段逐行一致（`batch_id/observed_at` 因重新抓取而不同）。记录见 [docs/test-artifacts/ingest-second-ticks-check.json](test-artifacts/ingest-second-ticks-check.json)。

## 4. 验证

```powershell
python tools\verify_bar_aggregation.py
```

本次在 TDXView 仓库实测通过：

- `md.bar` 物理只有 `1d`（3,899,555 行）；
- `md.bar_all` 对 `CN.SH.600000` 可见 `1d,1m,3m,5s,1w,1mo,1q,1y`；
- 1m=240 行/日，close=last_price、open/high/low=NULL、`CLOSE_ONLY`；3m=80 行/日，CLOSE_ONLY 保持；
- 5s=2,746 根：首 `09:30:05` / 末 `15:00:00`，首量 361,300，午休 0 根；
- 1w=155 / 1mo=37 / 1q=13 / 1y=4 桶，和独立聚合的 OHLCV/bar_count/is_complete 全量一致；
- 合成 48 根 5m → 10m/15m/30m/60m：数量 24/16/8/4，午休不跨桶，OHLCV/bar_count 正确；
- 合成秒级逐笔 → 5s：半开桶、竞价折叠/收盘夹取、盘后排除、amount 正确。

结果存档 [docs/test-artifacts/warehouse-aggregation.txt](test-artifacts/warehouse-aggregation.txt)。工具还支持 `--root` 指向另一套同结构仓库。

## 5. 本轮同步的文件

- `schema/warehouse_views.sql`：新增 306 行视图（`md.trade_tick`、`md.bar_5s`、`md.bar_1m`、`md.bar_3m`、`md.bar_intraday_derived`、`md.bar_daily_derived`、`md.bar_all`）
- `schema/warehouse_tables.csv`：`md.trade_tick` 行数 4,283（原为 0）
- `tools/verify_bar_aggregation.py`（从 streamTDX 同步）、`tools/ingest_second_ticks.py`（抓取入口改为 TDXView `LiveService`）
- `data/warehouse/2026_12_parquet/md/trade_tick/year=2026/month=12/trade_date=2026-12-21/data_0.parquet`（69,306 bytes 示例）
- `app/worker/data_service.py`：`v_bars` 固定 `freq='1d'`，防止未来 5m base 混入日线

**明确没有自动做的事**：5m base 回填、按 5m 派生 10m/15m/30m/60m 的在线请求触发、UI 周期扩展、把 UI `ohlcv` 接入 `md.bar_all`。当前 `10m/15m/30m/60m` 视图逻辑已就绪但真实数据为空，直到 5m base 写入 `md.bar`。
