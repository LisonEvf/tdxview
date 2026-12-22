# 实时行情：可选 TDX 上游 TCP 通道

**状态：v1 已实现（2026-12-22）。** 历史仓库继续作为因子与回测的唯一来源；顶部状态胶囊增加了一个**默认关闭、显式开启**的实时行情 overlay。

```text
renderer（CSP connect-src 'none'，不能直接联网）
  │ window.tdxview.request('live_quote' | 'live_quotes' | 'live_ohlcv' | 'live_status')
  ▼
Electron main（既有 tdx:request 白名单，未新增本地监听端口）
  ▼ stdin/stdout JSONL
Python worker — live_service.LiveService
  │ 懒加载 app/worker/opentdx（停用前旧 Python TDX 客户端，MIT，从 Git 历史恢复）
  ▼ socket().connect()
TDX 上游行情主站（TDX 私有二进制 TCP 协议，默认 MAC 主站列表 :7709；不是 HTTP）

historical paths: worker → DuckDB → data/warehouse/2026_12_parquet（不改变）
```

## 1. 怎么开、怎么关

1. 顶部数据状态胶囊默认显示 `本地快照 · 2026-12-18`；它现在是一个带 `aria-pressed` 的按钮。
2. 点击 → 变为 `实时连接中` → 成功后显示 `实时行情 · HH:MM:SS`。
   - 当前标的报价切换到上游最新报价（`rs-header-sub`、`rs-quote-note` 会显示“实时”）；
   - 当前标的图表改用上游 `live_ohlcv`（source tag 显示 `tdx:kline` 或 `tdx:tick-chart`，尾部 `实时`）；
   - 左侧 `自选` 列表整批刷新（单次最多 50 只）；
   - 报价/自选/图表每约 15 秒刷新一次（窗口不可见时不刷新）。
   - 分时图固定横轴为 240 个交易分钟（09:30–11:29 + 13:00–14:59）。实时分时只到当前分钟时，图表用 Lightweight Charts 的空白时间点补齐剩余时段，不再把半天的分时线横拉满整幅；在 `data-visible-bars` 上可读到 240。
3. 再次点击 → 关闭实时 overlay，回到本地快照并恢复本地报价/图表。
4. 开关状态存在 `localStorage["tdxview.liveMode.v1"]`；**首次启动默认关闭**，不会自动连接上游。
5. 上游不可用（无网络、握手超时、返回空）时：
   - 顶部胶囊显示 `实时不可用`（红点）并保留本地快照；
   - 选中标的的实时 overlay 被移除，回到本地快照；
   - 图表若已有实时数据，刷新失败会显示“实时刷新失败，当前图表可能已过期”；初次请求失败则继续显示本地快照并提示“仍显示本地快照”；
   - 不会把过期快照伪装成实时行情。
6. `E2E` 没有设置 `TDXVIEW_E2E_LIVE=1` 时完全不触碰上游；默认结果的 HTTP 资源数仍为 0。

![实时行情：开启后顶部显示“实时行情”，自选股、报价、5 分钟图与 52 周区间等由实时 overlay 更新（E2E 使用真实 TDX 上游）](screenshots/live-market.png)

![实时分时固定 4 小时宽度：午休时实时分时只有上午 120 根，右侧仍保留 13:00–14:59 的空白时段（2026-12-22 12:15 E2E）](screenshots/live-intraday-4h.png)

## 2. 实时通道覆盖什么、不覆盖什么

| 区域 | 实时开关打开时 | 说明 |
|---|---|---|
| 当前标的报价/交易统计 | **是** — `live_quote` | 现价、涨跌、今开/高/低、昨收、成交量、成交额、换手率、振幅；52 周区间等本地富集字段保留并只作参考 |
| `自选` 列表 | **是** — `live_quotes` | 对 `favorites` 整批报价，保持原顺序 |
| 图表 OHLCV | **是** — `live_ohlcv` | `intraday` 来自 `stock_tick_chart`；`1m/5m/15m/30m/1D/1W/1M` 来自 `stock_kline`；`1h` 由 30m 两根合并 |
| 7 个截面排行榜、搜索/股票池 | 否 — 本地 `asOf` 快照 | 页脚仍标“本地快照”；没有为榜单伪装实时 |
| 技术指标、Qlib 表达式图层 | 覆盖在实时 K 线上显示，但表达式求值仍由本地快照生成 | 新到的实时 bar 可能没有表达式值；不把实时输入写回表达式缓存 |
| 因子快照 / 因子实验室 / 因子轮动 / 自动研究 / 策略回测 | 否 — 本地快照 | 右侧因子卡会显示“因子值仍来自本地快照 2026-12-18 · 实时行情不改写因子/回测输入” |
| 历史仓库 / `asOf` | 不变 | 不写回 Parquet、不生成 finalized 快照、不改变 `health.asOf` |

**这是显示型实时通道，不是历史数据摄取。** 要把实时数据用于因子标签，必须先等收盘、取得完整日线、按仓库 schema 校验并生成新的 finalized `asOf` 快照；该收盘落库/调度还没有实现。

## 3. 上游、协议与安全边界

- **没有启动旧 C++ 服务**。旧 `legacy/cpp_server` 仍然是归档；现在的实时通道复用 `app/worker/opentdx/`（源自从 Git 历史 `7c7dab4^` 恢复的旧 `opentdx` Python package 0.2.4，MIT）。它直接使用与旧 C++ 服务相同的 TDX 上游 TCP 二进制协议。
- 上游地址在 `app/worker/opentdx/const.py` 的 `mac_hosts`（当前 3 个 MAC 行情主站，端口 7709）。服务端断开时客户端会重连/重登一次。实时通道是 **outbound TCP client**，不创建监听 socket；Electron main 的 `tdx:request` 白名单新增 `live_status`、`live_quote`、`live_quotes`、`live_ohlcv`。
- 渲染层没有新网络能力：CSP 仍是 `connect-src 'none'`，Web 资源检查仍应为 0 个 HTTP 请求。Socket 在 Python worker 进程内（不再是旧 C++ 服务里），每一次实时请求都由用户打开实时开关触发。
- 上游二进制响应由 vendor client 的解析器解析；worker 只把必要的数值/时间字段重新组装成现有 `SymbolItem` 与 `OhlcvResponse`，不把原始上游对象或套接字对象回传渲染层。标的只允许 `CN.(SH|SZ|BJ).NNNNNN`，实时批量最多 50 只，OHLCV 周期走白名单。
- 无新增 Python 第三方依赖用于实时路径（导入 `TdxClient` 不需要 `httpx`）。

## 4. 字段与单位细节

- `live_quote` 返回与 `quote` 相同的 `SymbolItem` 字段子集，再加 `live: true`、`source: "tdx-upstream"`、`transport: "tdx-tcp"`、`fetchedAt`（本机 ISO 时间）。
  - `change = price − prevClose`，`changePct = price / prevClose − 1`；`amplitudePct = (high − low) / prevClose`；
  - 上游 `vol` 已换算为**股**，`amount` 为元，`turnover` 为百分比；
  - **`tradeDate` 不由实时报价推断**（避免周末/节假日误标）；实时视图的时间显示取 `fetchedAt`，日线/分时的 `meta.tradeDate` 来自 `stock_kline` 最后一根 bar 的日期。
- `live_ohlcv` 返回现有 `OhlcvResponse` 形状，`meta.quality = "LIVE"`、`source = "tdx-upstream"`、`sourceTable = "tdx:kline" | "tdx:tick-chart"`。最后一段 bar 可能处于盘中未完成状态；界面标为“实时”，不会标成 finalized 历史。
- `intraday`：
  - `stock_tick_chart` 返回分钟时间/价格/累计均价/分钟成交量；**上游 tick 的成交量单位是手**，这里 ×100 换成股，与本地 1 分钟图的成交量柱一致；
  - `average` 使用上游 `avg`（不是本地估算的 `last_price×vol`）；`prevClose` 用 `stock_kline(daily,count=2)` 的倒数第二根收盘，`tradeDate` 取最后一根日线日期。
- 多分钟 K 线：**上游的分钟 bar 时间戳是周期结束标签**（例如 10:45–10:50 的 bar 标为 10:50），本地分钟聚合以分钟起点为 `time`。`live_ohlcv` 对 `1m/5m/15m/30m` 分别平移 1/5/15/30 分钟回周期起始，确保实时与本地坐标一致。日/周/月不平移。
- **午休占位标签**：TDX 在午休时会临时把最后一根上午 bar 标成 13:00（完成后的交易日从未出现过 13:00 分钟 bar）。`live_ohlcv` 在时间平移前先把该标签还原为 11:30；实测 12:12 时 `1m/5m/15m/30m/1h` 的最后一根分别落在 11:29/11:25/11:15/11:00/10:30，不会出现 12:55 这样的未来 bar。
- `1h`：旧客户端的 `MIN_60` 未完成 bar 时间不可靠（实测 10:5x 时返回 13:00）；因此 `live_ohlcv(1h)` 改取 `MIN_30` 并每两根按当天顺序合并到 09:30 / 10:30 / 13:00 / 14:00 开头的 1 小时桶（先对 30m 时间平移）。未完成的一小时桶同样只含已有部分，`meta.note` 明示来源。默认请求 1600 根 30m 以得到约 800 根 1h。
- `limit` 可选，范围 1..2000；默认日线等取 800 根，分时取上游当天的全部分钟点。
- 时间戳沿用本地约定：分钟 `time` 是 **Asia/Shanghai wall-clock 当作 UTC 的 epoch 秒**，由现有图表 formatter 显示本地时间；`wallTime` 提供可读时间。

## 5. Worker 方法

| method | params | 返回 |
|---|---|---|
| `live_status` | — | `{available, connected, source:"tdx-upstream", transport:"tdx-tcp", host, port, checkedAt}`；失败为 `available:false` 并带 `error`（不抛异常） |
| `live_quote` | `{symbol}` | 一个带 `live:true` 的 `SymbolItem`；上游无返回时 `LookupError`；连接失败 `LIVE_UNAVAILABLE` |
| `live_quotes` | `{symbols: string[]}` | `{items, missing, fetchedAt, source}`（最多 50 个不重复合法标的） |
| `live_ohlcv` | `{symbol, interval, limit?}` | `OhlcvResponse`；interval 支持 `intraday` 及 `1m`…`1M`；`quality:"LIVE"` |

`LiveService` 允许注入 `client_factory` / `name_lookup` 以便离线单测；默认连接 vendor 的 `TdxClient.q_client()`。连接失败后重连一次；成功后复用同一个 TCP 连接，vendor 客户端的心跳线程保持连接。Worker 退出时 `live.close()` 关闭连接。

## 6. 验证

- **离线单测** `worker.tests.test_live_service`（8 项，不联网）：报价字段/涨跌/振幅/来源、批量报告 missing 与参数校验、分时映射与成交量单位、日线/1 分钟周期与时间平移、1h 从 30m 合并、午休占位标签还原、断线重连一次、失败结构化返回 `LIVE_UNAVAILABLE` 与 status。全量 worker 测试 46 项。
- **真实网络冒烟**（需网络，不进入默认测试）：

  ```powershell
  cd app
  python scripts/live-smoke.py --json-out .tmp\live-smoke.json
  ```

  启动真实 worker，经同一 JSONL 接口调用 `live_status → live_quote → live_ohlcv(1D) → live_ohlcv(intraday) → live_ohlcv(1h)`，验证 host/port、最新价、`quality:LIVE`、`source:tdx-upstream` 与 1h 合并结果；结果存档 [docs/test-artifacts/live-smoke.json](test-artifacts/live-smoke.json)。
- **可选 UI E2E**（需网络）：

  ```powershell
  cd app
  $env:TDXVIEW_E2E_LIVE = "1"
  npm run test:e2e
  ```

  在原有 20 张截图之外再截 `e2e-21-live-upstream.png` 和 `e2e-22-live-intraday-4h.png`；断言：状态胶囊 `aria-pressed=true`、`data-live-state="live"`、报价为实时、自选股 `data-live="true"` ≥5、图表 source 是 `tdx:*` 且 `实时`、右侧显示实时备注、切到分时后 `.tv-chart-mount[data-visible-bars="240"]`（实时当时 120 根）、再点一次回到本地。本次实测：`603080` 报价 36.31（2026-12-22 12:15:12 本地时间），图表 `tdx:kline · 800 根 · 实时`，分时 `tdx:tick-chart · 120 根 · 实时`、240 个可见时段，12 只自选 live。存档 [docs/test-artifacts/e2e-live-result.json](test-artifacts/e2e-live-result.json)。
- **默认 E2E**（未设 `TDXVIEW_E2E_LIVE`）：仍是本地离线路径，0 未捕获异常，0 个 renderer HTTP 资源；实时方法不被调用。

## 7. 已知限制

- 实时是**显示型**只是当前实现：不写回仓库、不生成收盘 finalized 快照、不触发自动研究，不会每天自动刷新因子。
- 只对当前标的和 `自选` 列表做实时批量；7 个截面排行榜、搜索、其它自选外的股票池还是本地日期快照。
- 上游是第三方通达信兼容主站：可达性/延迟不受本项目控制；可能因为网络、主站维护或协议变化失败。失败时只回退本地快照并明确标记，不保证交易级实时性。
- 未做逐笔、盘口深度、实时涨速/5分钟榜、公告等其它协议字段；只覆盖现有图表与自选所需的最小字段。
- 实时 K 线的最后 bar 为未完成盘中数据（与本地 finalized 数据不同），`quality:"LIVE"`；不要把它当作 `asOf` 快照给因子/回测。
- vendor 的旧 Python 客户端只用于实时查询；它包含的其它市场/HTTP 客户端不在本功能路径的 UI/worker 白名单中，也没有新 API 暴露。
- **尚待下一阶段**：收盘后拉全天数据、校验并写入 canonical Parquet（新的 `asOf`）；增量日线更新与 finalized 校验；对全市场的实时排行/搜索；实时状态独立健康面板。

## 8. 数据更新及时性实测（2026-12-22 12:12，午休）

脚本 `app/scripts/live-freshness.py` 使用与 worker 相同的 `LiveService` 连真实上游，间隔 15.0 秒采样两次，结果存档 [docs/test-artifacts/live-freshness.json](test-artifacts/live-freshness.json)。

- 首次连接（`status`）约 574 ms；暖请求 `live_quote` 约 15 ms、`live_ohlcv(intraday)` 约 29 ms、`live_ohlcv(5m)` 约 14 ms（首轮报价有一次 426 ms 的冷调用）。连接复用后，每次 15 秒轮询的抓取开销远低于轮询间隔。
- 两次 `fetchedAt` 从 `12:12:24` 推进到 `12:12:40`，证明 15 秒轮询实际在刷新；但午休时价格/行情不变：分时仍是 120 根、最后一分钟 `11:29`，5m 最后 `11:25`（已修正午休 13:00 占位标签），`live_quote` 仍为 36.31。
- 盘中及时性参考同一通道 10:54:26 的 `live-smoke`：当时 `intradayLastTime = 10:54`，与抓取时钟同一分钟；界面每 15 秒取数一次，因此新的分钟点最迟在下一个 15 秒轮询出现（再加上毫秒级网络耗时），实际延迟受 15 秒刷新节奏限制，并非 tick 级推送。
- 注意：午休无成交，`intradayAdvanced=false` 是正确行为，不代表不刷新；页面上的 `fetchedAt` 仍会每 15 秒前进。盘后（15:00 后）同样应停留在收盘 bar。
