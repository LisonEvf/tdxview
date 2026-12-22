# 图表增强与预警（2026-12-22）

本轮补齐了相对 TradingView 的第一批 P0 图表能力。全部为本地功能，不新增任何监听端口；只有用户显式开启“实时行情”或主动测试系统通知之外的动作才会离开 renderer。

| 能力 | 入口 | 持久化 key |
|---|---|---|
| 指标参数可调 | 顶部“指标”菜单，启用指标后出现的数值输入框 | `tdxview.indicators.v1` |
| 指标模板（4 个内置 + 自定义） | 指标菜单 → “模板”下拉框、“保存当前”/“删除” | `tdxview.indicatorTemplates.v1` |
| 线性 / 对数 / 百分比坐标 | 工具栏坐标下拉框 | `tdxview.scaleMode.v1` |
| 不复权 / 前复权 / 后复权 | 工具栏复权下拉框 | `tdxview.adjust.v1` |
| 对比叠加 | 工具栏“对比” → 搜索第二个标的；`×` 移除 | `tdxview.compareSymbol.v1` |
| 价格 / 指标预警 | 顶栏铃铛 | `tdxview.alerts.v1` |
| 四宫格多图布局 | 工具栏布局下拉框（单图 / 四宫格） | `tdxview.chartLayout.v1`、`tdxview.gridIntervals.v1` |
| 文本 / 斐波那契 / 测量 + 对象编辑 | 图表左侧画图工具条；选中对象后右上角出现对象编辑条 | 沿用 `tdxview.drawings.v1`（按 `标的:周期`） |
| K 线回放 | 图表右下（数据源标签上方）的「回放」按钮 | 不持久化（退出或切换标的/周期即结束） |

## 1. 指标参数与模板

- 指标仍是原来的 12 个（MA×4、EMA、BOLL、VWAP、成交量、MACD、RSI、KDJ、ATR），但每个带数值参数的指标都可以在指标菜单里直接改参数：MA/EMA/RSI/ATR 周期，BOLL 周期与标准差倍数，MACD 快线/慢线/信号，KDJ 周期与 K/D 平滑。
- 参数有范围约束（周期 2–250；BOLL 倍数 0.5–5，步长 0.5；MACD slow 上限 200 等）。`sanitizeIndicatorState()` 会把越界、非法或损坏的 localStorage 值夹回范围；旧版 `{ ma5: true }` 布尔结构在首次读取时自动迁移，不丢原开关。
- 图例标签随参数变化（`RSI (14)` → `RSI (6)`，图例值标签同步为 `RSI6`）。
- 指标模板：内置 **默认（均线 + 成交量）/ 趋势跟随 / 震荡·超买超卖 / 波动率**；“保存当前”把当前启用的指标与参数快照保存为 `自定义 N`（最多 20 个），可删除。模板状态是深拷贝，修改当前状态不会污染模板。
- KDJ 的平滑参数 `k`/`d` 为新增可调项；默认 `3,3` 与旧实现完全一致（单测验证）。

实现：`app/src/lib/indicators.ts`、`app/src/components/ChartToolbar.tsx`、`TradingChart.tsx`。

## 2. 坐标模式

- 使用 `lightweight-charts` 的 `PriceScaleMode.Normal / Logarithmic / Percentage`，只作用于右侧主价格轴；副图、成交量叠层与对比叠加的独立坐标不受影响。
- 切换坐标模式**原地 applyOptions**，不重建图表，不重置当前缩放/平移视口。
- 百分比坐标是 Lightweight Charts 的语义：相对**当前可见范围**第一个值显示百分比；对数坐标要求价格为正（行情价格均为正）。
- 工具栏 `data-scale-mode` 与图表根节点同值，供 E2E 断言。

## 3. 复权（只改读取结果，不改仓库）

行情仓库 `md.bar` 只有 `adjust_type = none` 的原始行，没有 qfq/hfq 行；`fund.corporate_action` 也没有在本轮被用来算价。我们使用仓库中已验证的字段关系链式计算：

```text
R_i = pre_close_i / close_{i-1}        (除权日：交易所除权除息参考价 / 前收盘；否则为 1)

前复权 QFQ_i = ∏_{j>i} R_j              最新一根保持原价，历史向前折算
后复权 HFQ_i = QFQ_i / QFQ_0            最早一根保持原价，之后向后放大
```

- 在本快照中，非除权日的 `pre_close` 与前一交易日 `close` 完全相等（全市场校验，阈值 1e-4 下 0 条差异），所以用 `pre_close != prev_close` 识别除权日是安全的，且同时覆盖分红、送转、配股等所有造成价格跳空的事件。
- 价格四列 `open/high/low/close` 乘因子，`volume` 除以因子，`amount` 保持原值（保持“价 × 量 = 额”的一致性）。**周/月线先对日线复权再聚合**；分钟周期按日期映射当日因子，`intraday` 的均价线与昨收线也使用同一复权口径。
- 请求新增可选参数：`ohlcv({ symbol, interval, adjust: 'none' | 'qfq' | 'hfq' })`；响应的 `meta.adjustType / adjustLabel` 会随之为 `none/未复权`、`qfq/前复权`、`hfq/后复权`。缓存键包含 adjust，三种口径互不复用。非法 adjust 抛 `ValueError`。
- Qlib 表达式评价也接受同样的 `adjust`（`evaluate_expression` 缓存键包含 adjust），因此复权图上指标、表达式图层、预警指标都看同一组复权后 K 线。
- **实时边界的明确取舍**：实时上游 TDX 数据没有复权因子，选前/后复权时自动只显示本地复权快照并给出提示（`App.tsx` / `ChartPanel.tsx`），不会把未复权实时 bar 混进复权图。实时 overlay 仍是默认关闭的独立通道。
- 局限：依赖 `pre_close` 的正确性；若个别标的除权日 `pre_close` 缺失则为 1（不复权）；不调整换手率/流通股本；不是交易所官方复权数据，仅用于本地研究展示。

验证（`app/worker/tests/test_services.py`）：

- 万华化学 `CN.SH.600309` 2025-05-30 每股派 0.73 元（前收 55.53、除权参考价 54.80、当日收 54.14）：QFQ 后 5-30 涨跌幅与 `54.14 vs 54.80` 一致（而非与 55.53 比较）。
- QFQ 最新收盘 = 原始最新收盘；HFQ 最早收盘 = 原始最早收盘；HFQ 最新价 > 原始最新价。
- QFQ 成交量按倒数缩放，且 amount 与原始一致。
- 周/月线 QFQ 最新收盘 = 日线 QFQ 最新收盘；`adjust=none` 结果不受影响。
- 表达式 `evaluate_expression(..., adjust='qfq')` 的 `adjustLabel` 为“前复权”，数值与未复权不同但最新值相同。

## 4. 对比叠加

- 工具栏“对比”打开同一个搜索框（对比模式），选择第二个标的后在图上叠加一条橙色对比线。再次点击“对比”可更换，`×` 移除；本地保存 `compareSymbol`。
- 对比线使用**同一周期、同一复权方式**的本地 `ohlcv`；按两者**第一个共同时间点**归一化，显示区间涨跌幅（%）。它使用独立隐藏 overlay 坐标（不干扰主图价格范围），图例显示 `对比 <名称> (%)` 与当前值。
- 对齐以时间键（日线日期 / 分时 epoch 秒）做 inner join：停牌、缺 bar 的日期留空，不伪造数据。
- 对比数据只取本地快照（不请求实时/未经复权的对比 bar）；加载失败在图表底部提示。当前只支持一个对比标的。

## 5. 价格与指标预警

- 顶部铃铛打开预警面板。条件共 8 种：价格高于/低于、涨跌幅高于/低于、RSI(period) 高于/低于、收盘价站上/跌破 MA(period)。指标型条件可选周期（1m…月线）与指标周期。
- **边沿触发**：`evaluateAlert()` 是纯函数；`false → true` 时触发一次并写入 `lastTriggeredAt` / `triggerCount`；条件回到 false 后再次成立会再触发；`enabled=false` 的规则跳过；数据缺失（报价/bar 未取到）返回 null，**不会**误触发也不清状态。重新启用规则会重置上一次状态（重新武装）。
- 检查节奏：预警 effect 在规则变化 / live 模式变化 / 复权方式变化时立即检查一次，此后每 **15 秒**检查一次（仅应用运行时、页面可见时）。不是服务端监控：关闭应用后不会继续盯盘。
- 数据来源：价格/涨跌幅预警在实时模式用 `live_quotes` 的叠加报价，否则用本地 `quotes` 快照；指标预警始终用本地 `ohlcv`（当前 `interval` 与当前 `adjust`），不读实时的未经复权 K 线。因此离线快照是静态的，只有实时模式（或重新载入数据）才会产生新触发。
- 通知：触发时应用内 toast + Electron 主进程 `notify:show` → `new Notification({title, body}).show()`；`Notification.isSupported()` 不成立或调用失败时返回 `{shown:false}` 并降级为应用内提示。面板有“发送测试通知”。IPC payload 在主进程截断为 title 120 字 / body 500 字。
- 规则最多 50 条；`sanitizeAlertRules()` 容忍 localStorage 损坏/未知字段（丢弃非法 symbol/kind，夹取周期，修整计数）。每条规则绑定添加时的当前标的，不随主图切换而改变。
- 不在本轮范围：多条件组合（AND/OR）、指标交叉事件、订单/持仓联动、声音提醒、邮件/webhook、后台常驻监控。

实现：`app/src/lib/alerts.ts`、`app/src/components/AlertModal.tsx`、`App.tsx`（引擎 effect）、`TopBar.tsx`（铃铛）、`electron/main.cjs` + `preload.cjs`（通知 IPC）、`types.ts`（`notify.show` 类型）。

## 5.5 四宫格多图布局

- 工具栏新增「布局」下拉：**单图 / 四宫格**。四宫格把同一个当前标的放进 4 个独立 `ChartPanel`：主图（左上）使用顶部周期按钮的全局 `interval`，其余 3 格各有自己的周期下拉（默认 `1h / 30m / 1D`，可选分时…月线 9 个周期），并持久化到 `tdxview.gridIntervals.v1`。
- 四格共享：当前标的、K 线样式、复权、坐标模式、指标参数/模板、对比叠加、实时开关；**表达式图层只绑定主图**（一个图层 id 同时只有一个 `symbol+interval` 评价，非主图不显示图层与图例，避免显示过期曲线）。主图切换周期会按原有 evaluation 流程重新评价。
- 每格都是完整 `ChartPanel`（有独立十字光标、缩放、指标副图与画图工具条）；画线存储仍按 `标的:周期`，主图与其他同周期的格共享同一份持久化记录。
- 布局用 CSS Grid 填满原 `.chart-stage`（2×2，1px 分隔线）。四格加载分别由 ChartPanel 自己请求 `ohlcv`；E2E 等待 4 个 `.chart-grid-cell` 都出现 `.chart-legend` 且无 `.chart-loading`。
- 局限：四格只能看同一标的（不同周期），不做独立标的、拖拽分栏、2×1/3×2 布局、每格独立指标。回到单图后保留原有主图周期。实现：`app/src/components/ChartGrid.tsx`、`App.tsx`、`styles.css`。

## 5.6 画图工具补齐

画图工具从 4 个扩到 7 个：趋势线、水平线、垂直线、矩形、**文本**、**斐波那契**、**测量**。

- **文本**：点击图表落点后弹出 `.drawing-text-input`（自动聚焦，最多 80 字），Enter / Esc / 失焦结束；空内容会显示默认「文本」。文本、颜色存进 drawing 的 `text` / `color` 字段。
- **斐波那契回撤**：两点锚定，按 `p2 + (p1 − p2) × level` 画 7 档（0 / 23.6 / 38.2 / 50 / 61.8 / 78.6 / 100%），每档标注百分比与价格；50% 与 61.8% 高亮实线、0/100 实线，其余虚线。`.fib-line` × 7、`.fib-label`。
- **测量**：两点锚定，绘制半透明区间 + 标签 `价差 (±%) · N 根`（`N` 为锚点 logical 索引差，价格取两点 price；方向从第一个锚点到第二个），正红负绿沿用 A 股配色。`.measure-label`。
- **对象编辑**：光标工具下，画线带有不可见加宽命中区（悬停/点击时 `pointer-events` 生效，绘制工具激活时禁用，避免挡住新画线）。点击对象 → 右上角 `.drawing-editor`：类型标签、7 个颜色圆点、文本对象的「编辑文字」、删除、×；选中对象锚点显示白色控制点；`Delete`/`Backspace` 删除选中、`Esc`/× 取消选择。对象编辑的色板/删除/文字编辑都写回 `onDrawingsChange`，即时持久化。
- **存储健壮性**：`sanitizeDrawingStore()` 校验 `标的:周期` 键、id、类型、锚点数、有限数值和颜色；非法条目丢弃，旧版 4 种画线原样保留，text 截断 80 字；每个 key 最多 140 条。`ChartPanel.loadDrawingStore` 已改用它，避免损坏 localStorage 导致图表崩溃。
- 尚未做：拖拽锚点移动/缩放对象、复制粘贴、锁定/隐藏、对数坐标锚定以外的吸附（磁吸）、对象列表面板、文字字号/字体。

## 5.7 K 线回放

- 图表右下角的 **回放** 按钮进入回放：默认把最近 80 根 K 线切掉，停在 `总根数 − 80` 的位置（0-based index），从当前标的/周期已加载的本地 K 线逐根往前播。画图、指标（MA/BOLL/RSI 等按当前切片的 bars 重新计算）随切片同步变化。
- `.replay-bar` 控件：`回放 i / N` 显示、`range` 滑块（可跳到任意一根）、`下一根`、`播放/暂停`、速度（1 / 2 / 5 根每秒）、`退出回放`。播放到最后一根自动停；到达末尾后「下一根 / 播放」禁用。
- 实现方式是 `ChartPanel` 对 `data.bars` 做 `slice(0, replayAt + 1)` 后交给 `TradingChart`，因此指标、图例、十字光标、成交量都只看到回放位置及之前的数据，无未来函数泄漏。`data.bars.length` 变化会让所有基于 `barCount` 校验的表达式图层自动隐藏，避免把全量评价画到切片上；回放中 `legend-expressions` 被隐藏（`replayMode`）。
- 边界：回放**仅本地快照**，实时模式点回放会提示先关闭实时；切换标的、周期、复权、实时开关或重载数据都会退出回放；不持久化回放进度；回放步骤会重建图表（每根约重建一次），不是 TradingView 那种无重建的原生 bar replay。表达式图层在回放中暂停显示（评价仍按完整区间）；对比叠加按切片的时间轴映射，只画到当前回放位置。

## 6. 测试

```powershell
cd app
npm run typecheck
npm run test:unit      # 新增：纯 TS 逻辑（指标参数/模板/预警求值/画图存储）15 条
npm run test:worker    # 新增 2 条复权测试（共 21 条 test_services 用例）
npm run test:e2e       # 新增步骤见下；应 E2E_SUCCESS 且 errors=0、HTTP resources=0
```

`scripts/unit-tests.cjs` 用 Vite 自带的 esbuild 把 `src/lib/indicators.ts` / `src/lib/alerts.ts` / `src/lib/drawings.ts` 打成 CJS 后在 Node 中断言，不依赖 Electron。覆盖：旧布尔指标状态迁移、参数夹取、标签联动、RSI/BOLL/KDJ 参数化、模板深拷贝、8 种预警条件、缺失数据、sanitizer、规则构造、文本/斐波那契/测量工厂、斐波那契 7 档、画图存储损坏数据清洗与旧数据兼容。

`scripts/e2e-smoke.cjs` 新增（均走真实渲染进程）：

1. **坐标**：把 `.tb-scale-select` 依次设为 log / percent / linear，检查 `.trading-chart[data-scale-mode]`。
2. **复权**：切 `qfq` 等 `.legend-tag` 变“前复权”且数据重载完成，截图 `e2e-23-qfq.png`，切回 none。
3. **指标参数**：打开指标菜单把 RSI period 从 14 改 6 → 图例出现 `RSI6`、localStorage 持久化；切“趋势跟随”模板 → 出现 EMA20/DIF 且 RSI 消失；切“默认”；“保存当前”生成自定义模板（选项 6 个）。
4. **对比叠加**：点“对比”→ 搜“贵州茅台”→ 选它 → 图例出现“对比 贵州茅台 (%)”，`data-compare=CN.SH.600519`，主图/标题仍为宁德时代；`×` 清除。截图 `e2e-24-compare.png`。
5. **预警**：点铃铛 → 阈值改成 1（必成立）→ 添加 → 行进入 `data-alert-state="met"`、toast 出现“预警”、localStorage 记录 `lastState=true / triggerCount=1`、铃铛 badge=1；点“发送测试通知”有反馈；调用 `window.tdxview.notify.show(...)` 返回 `{shown:true,supported:true}`。截图 `e2e-25-alerts.png`。
6. **重载持久化**：reload 后坐标=linear、复权=none、铃铛 badge=1、预警 1 条、自定义模板 1 个、`rsienabled=false`、compare 为空；表达式图层仍恢复。
7. **四宫格**：切布局=四宫格 → 4 个 `.chart-grid-cell`、四份 `.chart-legend`、四格都加载完；`exprLegends` 为 `[3,0,0,0]`（表达式只绑主图）；把图 2 的周期改成周线后 `data-interval=1W` 且图例显示“周线”，`gridIntervals` 持久化；切回单图恢复。截图 `e2e-26-quad-layout.png`。
8. **新画图工具**：文本工具点击 → `.drawing-text-input` 输入「关键支撑」→ Enter → `.drawing-text` 出现并写入 localStorage；斐波那契两点 → 7 条 `.fib-line` 且标签含 `61.8%`；测量两点 → `.measure-label` 含 `%` 和 `根`；点击测量对象 → `.drawing-editor` 标签“测量” → 点 `#ef5350` 色板 → localStorage 颜色更新 → 删除；再点击文本 → 编辑文字 → 改为「关键压力」。截图 `e2e-27-text-fib.png`、`e2e-28-measure.png`、`e2e-29-object-editor.png`。
9. **K 线回放**：点 `.replay-launch` → `.replay-bar` 出现、`data-replay=on`、图例日期早于回放前（确认切片生效）；`.replay-label` 的 index 前进一根；速度切到 200ms 后播放、暂停后索引不再前进；滑块拖到 max → 显示 `N / N` 且“下一根/播放”禁用；退出 → `data-replay=off`、`.legend-date` 恢复原值。截图 `e2e-30-replay.png`。

上一次完整结果：`E2E_SUCCESS`，`errors: []`，`resources: []`，新字段 `qfqInfo` / `indicatorParamInfo` / `templateInfo` / `compareInfo` / `alertInfo` / `notificationInfo` / `persistedUi` 均在 `.tmp/e2e-result.json`。

## 7. 未完成（后续轮次）

- 条件化策略脚本（Pine 式）、逐笔/盘口、新闻财报等 P1
