# 内置 Qlib Alpha158 因子库

TDXView 内置 Microsoft Qlib **Alpha158** 的日频原始特征定义，共 **158** 个因子。实现位于 `app/worker/qlib_alpha158.py`，不依赖 Qlib 运行时：只使用 NumPy / Pandas 在本地 Parquet 日线上计算。

参考版本：**Qlib 0.9.7**（MIT License），对应源码：

- `qlib/contrib/data/loader.py` — `Alpha158DL.get_feature_config()`
- `qlib/contrib/data/handler.py` — `Alpha158`
- `qlib/data/ops.py` 与 `qlib/data/_libs/rolling.pyx` — 滚动算子语义

## 1. 因子目录

| 分类 | 数量 | 包含的基础算子（每个 5 / 10 / 20 / 30 / 60 日窗口） |
|---|---:|---|
| K 线形态 | 9 | 固定 9 个 KBar 特征 |
| 价格结构 | 4 | `OPEN0` `HIGH0` `LOW0` `VWAP0` |
| 动量与超买超卖 | 55 | `ROC` `QTLU` `QTLD` `RANK` `RSV` `IMAX` `IMIN` `IMXD` `SUMP` `SUMN` `SUMD` |
| 趋势与回归 | 30 | `MA` `BETA` `RSQR` `RESI` `MAX` `MIN` |
| 波动与相关 | 25 | `STD` `WVMA` `VSTD` `CORR` `CORD` |
| 量价与成交 | 35 | `CNTP` `CNTN` `CNTD` `VMA` `VSUMP` `VSUMN` `VSUMD` |
| **合计** | **158** | 9 + 4 + 29 × 5 |

所有滚动窗口为 **5 / 10 / 20 / 30 / 60** 个交易日。因子 ID 形如 `ROC20`、`BETA60`、`CORR10`；KBar 与 0 滞后价格特征无窗口后缀。

### 1.1 K 线形态（9）

```
KMID   = ($close - $open) / $open
KLEN   = ($high - $low) / $open
KMID2  = ($close - $open) / ($high - $low + 1e-12)
KUP    = ($high - Greater($open, $close)) / $open
KUP2   = ($high - Greater($open, $close)) / ($high - $low + 1e-12)
KLOW   = (Less($open, $close) - $low) / $open
KLOW2  = (Less($open, $close) - $low) / ($high - $low + 1e-12)
KSFT   = (2 * $close - $high - $low) / $open
KSFT2  = (2 * $close - $high - $low) / ($high - $low + 1e-12)
```

### 1.2 价格结构（4）

`OPEN0 = $open / $close`、`HIGH0 = $high / $close`、`LOW0 = $low / $close`、`VWAP0 = $vwap / $close`。

其中 `$vwap` 取 `amount / volume`；当 `volume = 0` 时为 NaN，不做人工填充。

### 1.3 29 个滚动基础算子

下表表达式中的 `{w}` 为窗口，`Greater(a,b)` 为逐元素最大值、`Less(a,b)` 为逐元素最小值，与 Qlib 定义一致。

| 算子 | 类别 | Qlib 表达式 |
|---|---|---|
| `ROC` | 动量 | `Ref($close, {w}) / $close` |
| `MA` | 趋势 | `Mean($close, {w}) / $close` |
| `STD` | 波动 | `Std($close, {w}) / $close` |
| `BETA` | 趋势 | `Slope($close, {w}) / $close` |
| `RSQR` | 趋势 | `Rsquare($close, {w})` |
| `RESI` | 趋势 | `Resi($close, {w}) / $close` |
| `MAX` | 趋势 | `Max($high, {w}) / $close` |
| `MIN` | 趋势 | `Min($low, {w}) / $close` |
| `QTLU` | 动量 | `Quantile($close, {w}, 0.8) / $close` |
| `QTLD` | 动量 | `Quantile($close, {w}, 0.2) / $close` |
| `RANK` | 动量 | `Rank($close, {w})` |
| `RSV` | 动量 | `($close - Min($low, {w})) / (Max($high, {w}) - Min($low, {w}) + 1e-12)` |
| `IMAX` | 动量 | `IdxMax($high, {w}) / {w}` |
| `IMIN` | 动量 | `IdxMin($low, {w}) / {w}` |
| `IMXD` | 动量 | `(IdxMax($high, {w}) - IdxMin($low, {w})) / {w}` |
| `CORR` | 波动 | `Corr($close, Log($volume + 1), {w})` |
| `CORD` | 波动 | `Corr($close / Ref($close, 1), Log($volume / Ref($volume, 1) + 1), {w})` |
| `CNTP` | 量价 | `Mean($close > Ref($close, 1), {w})` |
| `CNTN` | 量价 | `Mean($close < Ref($close, 1), {w})` |
| `CNTD` | 量价 | `Mean($close > Ref($close, 1), {w}) - Mean($close < Ref($close, 1), {w})` |
| `SUMP` | 动量 | `Sum(Greater($close - Ref($close, 1), 0), {w}) / (Sum(Abs($close - Ref($close, 1)), {w}) + 1e-12)` |
| `SUMN` | 动量 | `Sum(Greater(Ref($close, 1) - $close, 0), {w}) / (Sum(Abs($close - Ref($close, 1)), {w}) + 1e-12)` |
| `SUMD` | 动量 | `(Sum(Greater($close - Ref($close, 1), 0), {w}) - Sum(Greater(Ref($close, 1) - $close, 0), {w})) / (Sum(Abs($close - Ref($close, 1)), {w}) + 1e-12)` |
| `VMA` | 量价 | `Mean($volume, {w}) / ($volume + 1e-12)` |
| `VSTD` | 波动 | `Std($volume, {w}) / ($volume + 1e-12)` |
| `WVMA` | 波动 | `Std(Abs($close / Ref($close, 1) - 1) * $volume, {w}) / (Mean(Abs($close / Ref($close, 1) - 1) * $volume, {w}) + 1e-12)` |
| `VSUMP` | 量价 | `Sum(Greater($volume - Ref($volume, 1), 0), {w}) / (Sum(Abs($volume - Ref($volume, 1)), {w}) + 1e-12)` |
| `VSUMN` | 量价 | `Sum(Greater(Ref($volume, 1) - $volume, 0), {w}) / (Sum(Abs($volume - Ref($volume, 1)), {w}) + 1e-12)` |
| `VSUMD` | 量价 | `(Sum(Greater($volume - Ref($volume, 1), 0), {w}) - Sum(Greater(Ref($volume, 1) - $volume, 0), {w})) / (Sum(Abs($volume - Ref($volume, 1)), {w}) + 1e-12)` |

`qlib_alpha158.py` 的 `FACTOR_IDS` 与 UI 的 `factor_catalog` 响应一一对应；每个因子包含 `id/base/window/title/category/description/expression`。

## 2. 与 Qlib 对齐的计算约定

| 项目 | 约定 |
|---|---|
| 时序 | 输入按 `instrument_id, trade_date` 升序；每个标的单独滚动，不跨标的混算 |
| 滚动窗口 | 与 Qlib `Rolling` 相同，`min_periods=1`（从样本第一个有效点开始累计，不强行丢前 N−1 行） |
| 标准差 | 滚动 `std` 使用 Pandas 默认 `ddof=1` |
| `BETA` | 窗口内可用数据对 `x = 0..m-1` 做 OLS，返回斜率；再除以当前收盘价 |
| `RSQR` | 同一回归的 R²；若窗口收盘价标准差 `< 2e-5`，按 Qlib 规则置 NaN |
| `RESI` | 当前收盘价减去窗口回归在末点的拟合值，再除以当前收盘价 |
| `IMAX` / `IMIN` | 窗口内最高/最低价位置，`argmax/argmin + 1`（1..N），再除以 N；平局取窗口内较早位置 |
| `RANK` | 窗口内百分位排名（Pandas `rolling(...).rank(pct=True)` 语义） |
| 分位数 | 线性插值分位数（Pandas rolling quantile 默认） |
| `CNTP/CNTN/CNTD` | 首日 `close > Ref(close,1)` 因 Ref 为 NaN 而为 NaN，之后按有效布尔值滚动均值 |
| 缺失/异常 | 输出中 ±Inf 全部置 NaN；不填 0，不截尾 |
| `RSV` / 比例类 | 分母加 `1e-12`，与 Qlib 表达式一致 |
| `VWAP0` | 日线 `amount / volume`，成交量单位按仓库原始共享单位；零成交量置 NaN |
| 复权 | 因子研究使用**后复权 HFQ** 价格（成交量反向调整、成交额不变）；仓库原始日线仍是 `adjust_type = none`，复权在读取时按除权链计算。仅用于图表的表达式按用户选择的复权方式计算 |

**原始特征层**：TDXView 的因子值是 Qlib Alpha158 的 raw features，不在这里做 `CSZScoreNorm` / `CSRankNorm` / 去极值；横截面排名和分位数由评价服务按日单独计算并明确标注。

## 3. 标签

与 Qlib Alpha158 默认日频标签一致：

```
LABEL0 = Ref($close, -2) / Ref($close, -1) - 1
       = close[t+2] / close[t+1] - 1
```

- 在 t 日收盘后知道因子值，用 t+1 日收盘到 t+2 日收盘的收益作为标签；
- 回测的 `horizon` 日收益使用 `close[t+1+h] / close[t+1] - 1`，不含因子当天的价格变化，避免用当天收盘价建仓的前视问题；
- 日期按市场交易日历对齐；停牌/缺行导致 `t+1` 或 `t+1+h` 没有 bar 时标签为 NaN，不按该股自己的下一行顺延；
- 因子值、标签与回测均使用后复权 close；HFQ 前缀稳定，截短未来数据不会改变历史因子值或调整价格；
- 因子值的计算不使用未来数据；当前仓库缺少的退市、停牌、涨跌停、ST 等数据仍不参与处理。

## 4. 因子评价

### 4.1 样本池

- 使用**历史 PIT 动态样本池**：每个交易日按**当日**成交额取前 N 只 A 股，在 `factor_detail` / `backtest` / `factor_rotation` / `research_round` 中由 `universeSize` 控制（30–1000，默认 300）。不再用最新成交额倒推历史。
- 先在所有曾入池标的的完整历史上算复权价、因子和标签，再只取当日入池行进行横截面评价，避免“出池后没有未来价格”的截断错误。
- 这是一项改进后的研究样本假设，但仍不是无偏：仓库仅含当前上市标的，**退市历史缺失**；行业、市值、ST/涨跌停与交易约束尚未建模。结果仍只能作为本地研究。
- 周/月/分钟等其他周期不参与当前因子评价；因子按日频计算。

### 4.2 指标定义

- **RankIC**：每个有效交易日上，因子值与前向标签的 Spearman 秩相关系数。有效截面要求至少 20 只标的。
- **RankIC 均值**：有效交易日 RankIC 的算术平均。
- **ICIR**：`RankIC 均值 / RankIC 样本标准差`（未年化；与 Qlib 研究常用的 `ICIR = mean / std` 口径一致）。
- **IC 胜率**：RankIC > 0 的交易日占比。
- **五分组**：每个交易日按因子值从小到大等频分为 Q1–Q5，统计每组 LABEL0 的等权均值；报告跨交易日均值。
- **多空日均**：`Q5 平均标签收益 − Q1 平均标签收益`，未扣交易成本。
- **最新覆盖率**：最新截面有有限因子值的样本 / 样本池总数。

### 4.3 单标的快照

右侧详情栏的“Qlib Alpha158 因子快照”默认显示 8 个代表因子：

`ROC20`（动量）、`MA20`（均线偏离）、`BETA20`（趋势斜率）、`RSQR20`（趋势拟合度）、`STD20`（价格波动）、`CORR20`（量价相关）、`SUMP20`（上涨强度）、`VMA20`（成交量均线）。

- 最新值：该标的最近一个有效交易日的后复权因子值；
- `zscore`：最新值相对该标的自身最近 250 个有效交易日的标准化距离；
- 历史分位：最新值在该窗口内的百分位；
- “偏高 / 中性 / 偏低”只是对 z-score（≥1 / −1..1 / ≤−1）的描述，不是买卖评级。

## 5. 策略测试口径

`strategy_backtest` / UI“策略测试”实现的是**横截面因子轮动**，不是完整交易系统：

1. 调仓日按因子值从高到低排序；
2. 做多前 `topPct`（10% / 20% / 30%）的标的，等权；
3. 每 `horizon`（5 / 10 / 20 个交易日）调仓一次；
4. 使用次日收盘建仓、持有 h 日后收盘退出；
5. 每次调仓扣 `costBps`（0 / 10 / 20 / 40 bp）的往返成本假设；
6. 基准为同一样本池、同一持有期的等权组合（不扣成本）。

指标：区间累计收益、年化收益（按 252 个交易日）、相对基准累计超额、最大回撤、夏普（无风险利率 0）、年化波动、胜率、跑赢基准比例、信息比率。UI 和接口响应会同时返回完整方法说明和限制提示。

**限制（必须与结果一起阅读）**：样本池已改为历史 PIT 每日成交额前 N、价格已后复权；但仓库仅含当前上市标的（退市缺失），未剔除停牌、ST、上市未满窗口、涨跌停买不进/卖不出，未做行业/市值控制；成本采用固定 bp 假设，不含冲击成本、滑点、印花税变化与融券约束；不保证样本外有效。因子与回测只做本地研究，不构成任何投资建议。

## 6. 如何扩展

- 自研因子：用 worker `custom_factor_register` 登记 `OF_...@version`（含公式、假设、先验方向、horizon），经校验后直接以该 `factorKey` 传给 `factor_detail` / `backtest` / `factor_rotation` / `factor_research_round`；定义存于 userData 的 `custom-factors/registry.json`。它不在 158 个 Alpha158 目录里，使用 full-window warmup；不可变版本冲突会被拒绝。完整流程见 [FACTOR_MINING_MANUAL.md](FACTOR_MINING_MANUAL.md)。
- 新算子：在 `qlib_alpha158.py` 的 `_BASE_ORDER` / `_BASE_META` / `compute_factor()` 中增加；
- 新窗口：调整 `WINDOWS` 会自动扩展目录和表达式，UI 分类数量会更新（当前默认 158 个是固定的 Alpha158 定义）；
- 新评价方法：优先在 `FactorService.factor_detail()` 中新增字段，前端只消费显式返回的数据；
- 自定义 Python 依赖：目前无需 `pyqlib`；若需要加载 Qlib 训练好的模型，应另建适配层，不要把 `qlib.init()` 放进 worker 启动路径。

## 7. 在图中运行 Qlib 表达式

因子库同时提供通用的 Qlib 风格表达式求值器（`app/worker/qlib_expression.py`）。在图表工具栏点击 `{} 表达式`，可以：

- 直接引用 Alpha158 因子 ID（例如 `ROC20`、`RSQR20`）或写原始字段/算子（例如 `Mean($close, 5) / $close`）；
- 把结果画成**副图曲线**、K 线上的**触发点**或连续触发的**背景区间**；
- 在编辑器保存前验证表达式；`Ref($close, -1)` 等未来引用会被醒目提示。

触发定义、支持字段、30+ 算子、语法优先级和限制详见 [EXPRESSIONS.md](EXPRESSIONS.md)。表达式图层按当前图表周期逐根计算；Alpha158 因子 ID 在非日线周期的结果属于“同公式周期化”，日线才与 Qlib 的日频定义一致。

## 8. 滚动 IC / ICIR 与因子轮动

单点 RankIC/ICIR 会随时间变化。主导航的 `因子轮动` 对一组候选因子计算日度 RankIC 的滚动均值（滚动 IC）与滚动均值/标准差（滚动 ICIR，未年化），并运行带 `signalLag`（默认且最少 2 个交易日）的因子选择回测：每个调仓日只用 IC cutoff 及之前的滚动指标，选正滚动 IC 的前 K 个因子，等权合成当日百分位排名，做多头部比例股票；没有正 IC 因子时当期现金。界面画出所有候选的滚动 IC/ICIR 曲线、轮动净值和每期选因子记录。完整公式、参数、输出与局限见 [AGENT_AND_ROTATION.md](AGENT_AND_ROTATION.md)。

`AI 研究` 可让可选 LLM 通过只读 local tools 调用 `factor_detail` / `factor_rotation` 等来比较因子、解释 IC/IR 变化并设计验证步骤；LLM 配置与安全边界也在 [AGENT_AND_ROTATION.md](AGENT_AND_ROTATION.md)。

`自动研究` 则把候选筛选、等权 rank 组合与训练/验证/留出闸门做成确定性研究循环（不需要 LLM，带 trial 台账）；实现与限制见 [AUTO_RESEARCH.md](AUTO_RESEARCH.md)。
