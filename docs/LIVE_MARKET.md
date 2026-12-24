# 实时行情（可选）

历史仓库继续作为因子与回测的唯一来源。顶部状态胶囊提供了一个**默认关闭、显式开启**的实时行情 overlay。

```text
renderer（CSP connect-src 'none'，不能直接联网）
  │ window.tdxview.request('live_quote' | 'live_quotes' | 'live_ohlcv' | 'live_status')
  ▼
Electron main（既有 tdx:request 白名单，不新增本地监听端口）
  ▼ stdin/stdout JSONL
Python worker — live_service.LiveService
  │ 懒加载 app/worker/opentdx（Python TDX 客户端，MIT）
  ▼ socket().connect()
TDX 上游行情主站（TDX 私有二进制 TCP 协议，默认 MAC 主站列表 :7709；不是 HTTP）

历史查询路径不变：worker → DuckDB → data/warehouse/2026_12_parquet
```

## 1. 怎么开、怎么关

1. 顶部数据状态胶囊默认显示 `本地快照 · 2026-12-18`。点击后显示 `实时连接中`，成功后变为 `实时行情 · HH:MM:SS`。
2. 开启后：
   - 当前标的报价切换到上游最新报价（右侧详情显示「实时」）；
   - 当前标的图表改用上游 `live_ohlcv`（source tag 显示 `tdx:kline` 或 `tdx:tick-chart`，尾部标「实时」）；
   - 左侧「自选」列表整批刷新（单次最多 50 只）；
   - 报价 / 自选 / 图表约每 15 秒刷新一次，窗口不可见时不刷新；
   - 分时图固定横轴为 240 个交易分钟（09:30–11:29 + 13:00–14:59）；盘中只到当前分钟时，剩余时段留空，不把半天分时线横向拉满。
3. 再次点击关闭实时 overlay，回到本地快照并恢复本地报价与图表。开关状态存在 `localStorage["tdxview.liveMode.v1"]`，首次启动默认关闭，不会自动连接上游。
4. 上游不可用（无网络、握手超时、返回空）时：顶部胶囊显示 `实时不可用` 并保留本地快照；当前标的 overlay 被移除并回到本地快照；图表若已有实时数据则提示可能已过期，不会把旧快照伪装成实时行情。

![实时行情：开启后顶部显示「实时行情」，自选、报价与图表由实时 overlay 更新](screenshots/live-market.png)

![实时分时固定 4 小时宽度：午休时仍保留 13:00–14:59 的空白时段](screenshots/live-intraday-4h.png)

## 2. 实时通道覆盖什么、不覆盖什么

| 区域 | 实时开关打开时 | 说明 |
|---|---|---|
| 当前标的报价 / 交易统计 | **是** — `live_quote` | 现价、涨跌、今开 / 高 / 低、昨收、成交量、成交额、换手率、振幅；52 周区间等本地富集字段保留并只作参考 |
| `自选` 列表 | **是** — `live_quotes` | 对 favorites 整批报价，保持原顺序 |
| 图表 OHLCV | **是** — `live_ohlcv` | `intraday` 来自 tick chart；`1m/5m/15m/30m/1D/1W/1M` 来自 stock_kline；`1h` 由 30m 两根合并 |
| 7 个截面排行榜、搜索 / 股票池 | 否 — 本地 `asOf` 快照 | 页脚仍标「本地快照」 |
| 技术指标、Qlib 表达式图层 | 覆盖在实时 K 线上显示 | 表达式求值仍由本地快照生成；新到的实时 bar 可能没有表达式值 |
| 因子快照 / 因子实验室 / 因子轮动 / 自动研究 / 策略回测 | 否 — 本地快照 | 右侧因子卡会注明因子值来自本地快照 |
| 历史仓库 / `asOf` | 不变 | 不写回 Parquet、不生成 finalized 快照、不改变 `health.asOf` |

**这是显示型实时通道，不是历史数据摄取。** 要把实时数据用于因子标签，必须等收盘、取得完整日线、按仓库 schema 校验并生成新的 finalized `asOf` 快照。设置页中另一个显式开关「收盘自动落库」（见 [RUNTIME_INGEST.md](RUNTIME_INGEST.md)）会在 15:30 后完成这一步：它直接拉取已收盘的日线/分钟线/收盘快照，不读取实时 overlay 的盘中数据。

## 3. 上游、协议与安全边界

- 不启动旧 C++ 服务；旧 `legacy/cpp_server` 保持归档。实时通道复用 `app/worker/opentdx/`（MIT 的 Python TDX 客户端），直接使用与旧服务相同的 TDX 上游 TCP 二进制协议。
- 上游地址在 `app/worker/opentdx/const.py` 的 `mac_hosts`（当前 3 个 MAC 行情主站，端口 7709）。服务端断开时客户端会重连 / 重登一次。实时通道是 **outbound TCP client**，不创建监听 socket。
- 渲染层没有新网络能力：CSP 仍是 `connect-src 'none'`；Socket 在 Python worker 进程内，每一次实时请求都由用户打开实时开关触发。
- 上游响应由 vendor client 的解析器解析；worker 只把必要的数值 / 时间字段重新组装成现有 `SymbolItem` 与 `OhlcvResponse`，不把原始对象或套接字回传渲染层。标的只允许 `CN.(SH|SZ|BJ).NNNNNN`，批量最多 50 只，周期走白名单。
- 实时路径不需要额外 Python 第三方依赖。

## 4. 字段与单位约定

- `live_quote` 返回与 `quote` 相同的 `SymbolItem` 字段子集，另加 `live: true`、`source: "tdx-upstream"`、`transport: "tdx-tcp"`、`fetchedAt`。
  - `change = price − prevClose`，`changePct = price / prevClose − 1`，`amplitudePct = (high − low) / prevClose`；
  - 上游 `vol` 已换算为**股**，`amount` 为元，`turnover` 为百分比；
  - `tradeDate` 不由实时报价推断；实时视图时间显示取 `fetchedAt`，日线 / 分时的 `meta.tradeDate` 来自最后一根 bar 的日期。
- `live_ohlcv` 返回现有 `OhlcvResponse` 形状，`meta.quality = "LIVE"`、`source = "tdx-upstream"`、`sourceTable = "tdx:kline" | "tdx:tick-chart"`。最后一段 bar 可能处于盘中未完成状态，界面标为「实时」。
- `intraday`：使用分钟的 price / avg / vol；上游 tick 的成交量单位是**手**，这里 ×100 换算为股；`average` 使用上游累计均价；`prevClose` 取上游日线倒数第二根收盘，`tradeDate` 取最后一根日线日期。
- 多分钟 K 线：上游的分钟 bar 时间戳是周期结束标签，`live_ohlcv` 对 `1m/5m/15m/30m` 分别平移 1/5/15/30 分钟回周期起始，与本地坐标一致；日 / 周 / 月不平移。
- 午休时 TDX 会临时把最后一根上午 bar 标成 13:00；`live_ohlcv` 在平移前先把该标签还原为 11:30，避免出现未来 bar。
- `1h` 由 `MIN_30` 每两根合并到 09:30 / 10:30 / 13:00 / 14:00 的 1 小时桶（规避旧客户端 1h 未完成 bar 的时间异常）；未完成的小时桶只含已有部分。
- `limit` 可选，范围 1..2000；默认日线等取 800 根，分时取当天的全部分钟点。
- 时间戳沿用本地约定：分钟 `time` 是「Asia/Shanghai 墙上时间当作 UTC 的 epoch 秒」，由现有图表 formatter 显示本地时间；`wallTime` 提供可读时间。

## 5. Worker 方法

| method | params | 返回 |
|---|---|---|
| `live_status` | — | `{available, connected, source:"tdx-upstream", transport:"tdx-tcp", host, port, checkedAt}`；失败为 `available:false` 并带 `error` |
| `live_quote` | `{symbol}` | 一个带 `live:true` 的 `SymbolItem`；上游无返回时 `LookupError`；连接失败 `LIVE_UNAVAILABLE` |
| `live_quotes` | `{symbols: string[]}` | `{items, missing, fetchedAt, source}`（最多 50 个不重复合法标的） |
| `live_ohlcv` | `{symbol, interval, limit?}` | `OhlcvResponse`；支持 `intraday` 与 `1m`…`1M`；`quality:"LIVE"` |

## 6. 已知限制

- 实时是**显示型**：不写回仓库、不生成收盘 finalized 快照、不触发自动研究，也不会每天自动刷新因子。
- 只对当前标的和「自选」做实时批量；7 个截面排行榜、搜索、自选之外的股票池仍是本地日期快照。
- 上游是第三方通达信兼容主站，可达性 / 延迟不受本项目控制，可能因网络、维护或协议变化失败；失败时只回退本地快照并明确标记，不保证交易级实时性。
- 未覆盖逐笔、盘口深度、实时涨速 / 5 分钟榜、公告等协议字段，只覆盖现有图表与自选所需的最小字段。
- 实时 K 线的最后 bar 为未完成盘中数据（`quality:"LIVE"`）；不要把它当作 `asOf` 快照用于因子 / 回测。
- 刷新节奏约 15 秒，不是 tick 级推送；午休与盘后价格不变是正常行为。
