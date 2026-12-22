# Qlib 表达式图层

TDXView 支持直接在图表上运行 **Qlib 风格表达式**，并把结果按三种方式叠加到当前 K 线上：**曲线**、**触发点**、**触发区间**。入口在图表工具栏：`{} 表达式` 按钮（按钮上的数字是当前可见图层数）。

![Qlib 表达式图层：触发区间 + 因子曲线 + 触发点](screenshots/expression-layers.png)

## 1. 三种显示方式

点击工具栏 `{} 表达式` → `新建表达式`，输入表达式并选择显示方式；保存前会在当前标/周期上试算，语法或计算错误会直接显示在编辑器中，不会保存成坏图层。

| 显示方式 | 行为 | 适用场景 |
|---|---|---|
| **曲线** | 新增一个副图窗格，逐根绘制表达式数值；布尔表达式绘制 0/1 阶梯线，并带独立右侧坐标轴 | `ROC20`、`Mean($close, 5) / $close`、`Std($close, 20) / $close` |
| **触发点** | 在表达式结果有限且 **> 0** 的每根 K 线下方标记圆点；布尔 `True` 视为 1 | `(ROC20 > 1.05) & (RSQR20 > 0.7)` |
| **触发区间** | 把连续触发的 K 线合并为半透明背景带（带颜色边框和区间名），缩放/平移后仍锚定在对应 K 线上 | `$close > Mean($close, 20)` |

说明：

- 触发定义统一为 **数值有限且严格大于 0**；`NaN`、`None`、小于等于 0 都不触发。因此比较/逻辑表达式（返回布尔）最直观；数值表达式也可以用来做“差值大于 0”的条件。
- 图层最多保存 **6 个**，每个图层可以独立显隐、编辑、换颜色、删除。每个表达式有独立颜色；触发点、区间和曲线可以同时存在。
- 图层定义保存在本机 `localStorage["tdxview.expressionLayers.v1"]`。切换标的、周期或重启应用后，图层会重新在当前标/周期的 K 线上计算并恢复显示。
- 切换标的/周期期间，旧结果不会错误叠加到新图上：每个计算结果都带 `symbol` / `interval` / `expression`，只有三者与当前图一致才绘制。
- 触发点渲染最多取每个图层最近 **400** 个触发点，避免极端条件拖慢图表；表达式面板中的计数仍是全部触发数。区间只绘制与当前可见范围相交的部分。
- 表达式面板会显示：当前值或触发数、区间段数、用到的因子/字段；`Ref(..., -N)` 或 `Delta(..., -N)` 会显示“未来引用”警示标签。

## 2. 表达式语法

### 2.1 原始字段

字段以 `$` 开头，大小写不敏感，当前支持：

| 字段 | 含义 |
|---|---|
| `$open` `$high` `$low` `$close` | 当前周期 K 线的开高低收 |
| `$volume` | 成交量（股，分钟线已从手换算） |
| `$amount` | 成交额；分钟线原始表中为空，结果为 NaN |
| `$vwap` | `amount / volume`；分钟线无 amount，结果为 NaN |

### 2.2 内置 Alpha158 因子 ID

可以直接把内置的 158 个 Alpha158 因子 ID 当作变量使用，例如：

```qlib
ROC20
RSQR60
(ROC20 > 1.05) & (MA20 < 1) & (RSQR20 > 0.7)
```

这是 TDXView 在 Qlib 表达式之上的扩展，方便直接复用因子库。注：这些因子按**当前图表周期**的 K 线用相同窗口公式计算；只有日线才与 Qlib 的日频定义一一对应，分钟/周/月周期会得到“同公式的周期化结果”，界面会给出提示。

### 2.3 运算

| 类别 | 写法 |
|---|---|
| 算术 | `+ - * / ** %`，一元 `-` |
| 比较 | `> >= < <= == !=`（支持链式 `0 < x < 2`） |
| 逻辑 | `&` `|` `~`；也可用 `And(a,b)`、`Or(a,b)`、`Not(a)`、`Gt(a,b)` 等函数 |
| 便捷别名 | `&&`、`||`、`and`、`or`、`not` 会按低优先级逻辑处理（`a > b && c > d` 等价于 `(a > b) and (c > d)`） |
| 条件数值 | `If(condition, a, b)`，或 Python 风格的 `a if condition else b` |
| 常量 | 数字、`True`、`False` |

**优先级注意（与 Qlib/Python 相同）**：`&`、`|` 的优先级高于比较运算，所以使用 `&`/`|` 时请给每个比较加括号：

```qlib
($close > Mean($close, 20)) & ($volume > Mean($volume, 5))     # 正确
$close > Mean($close, 20) & $volume > Mean($volume, 5)        # 会被解析成链式比较，不符合预期
```

使用 Qlib 函数式写法 `And(Gt(...), Gt(...))`，或使用便捷别名 `&&`/`||`，则不需要额外括号。

### 2.4 支持的 Qlib 算子

**一元 / 二元：** `Abs`、`Sign`、`Log`、`Power`、`Greater`、`Less`、`Gt`、`Ge`、`Lt`、`Le`、`Eq`、`Ne`、`And`、`Or`、`Not`、`If`。
也有算术别名函数 `Add`、`Sub`、`Mul`、`Div`；但通常直接写 `+ - * /` 更简洁。

**滚动 / 时间序列：**

| 算子 | 语义 |
|---|---|
| `Ref(x, n)` | 取 n 期前（`n>0` 过去；`n<0` 未来，会标记未来引用；`n=0` 取首个值并按 Qlib 语义铺满） |
| `Mean/Sum/Std/Var/Skew/Kurt/Max/Min/Med` | 滚动统计，`min_periods=1` |
| `Quantile(x, n, q)` | 滚动 q 分位（`0 ≤ q ≤ 1`） |
| `Rank(x, n)` | 滚动百分位排名 |
| `Count(x, n)` | 窗口内非 NaN 个数 |
| `IdxMax/IdxMin(x, n)` | 窗口内最大值/最小值位置（1..n） |
| `Delta(x, n)` | `x - Ref(x, n)` |
| `Slope/Rsquare/Resi(x, n)` | 窗口内线性回归的斜率 / R² / 末端残差（与 Alpha158 的 BETA/RSQR/RESI 同口径） |
| `WMA(x, n)`、`EMA(x, n)` | 线性加权均线；EMA 的 `n` 可为窗口或 (0,1) 的 alpha |
| `Corr(x, y, n)`、`Cov(x, y, n)` | 滚动相关/协方差 |
| `Mad(x, n)` | 滚动平均绝对离差 |

窗口参数必须是常量正整数（也支持 Qlib 的 `n=0` 扩展窗口；EMA 支持 `0<n<1` 作为 alpha）。`Skew` 的窗口需 ≥3、`Kurt` 需 ≥4。滚动窗口统一采用 Qlib 的 `min_periods=1` 语义；函数表达式的结果与 `qlib_alpha158.py` 中对应因子（如 `Mean($close,20)/$close` 对 `MA20`、`Slope($close,20)/$close` 对 `BETA20`）有逐值单测对照。

### 2.5 示例

```qlib
# 曲线
ROC20
Mean($close, 5) / $close
Std($close, 20) / $close
Corr($close, Log($volume + 1), 20)

# 触发点 / 触发区间
$close > Mean($close, 20)
(ROC20 > 1.05) & (RSQR20 > 0.7)
($close > Mean($close, 20)) & ($volume > Mean($volume, 20))
(ROC20 > 1.05) & (MA20 < 1)
RSV20 > 0.8

# 未来引用（会显示警示标签，只应用于研究）
Ref($close, -1) > $close
```

## 3. 面板操作与持久化

1. 点击工具栏 `{} 表达式`。
2. 空白时点击 `新建表达式`；已有图层时点击底部的 `新建表达式`。
3. 输入图层名称（可省略，默认“表达式 N”）、表达式，选择示例、显示方式和颜色。
4. 点击 `验证并添加`：先通过 `evaluate_expression` 在当前标的上试算；成功后保存并自动生成图层。
5. 图层列表里：
   - 眼睛按钮：显示/隐藏（隐藏的图层不绘制，但定义保留）；
   - 铅笔：重新编辑名称、表达式、显示方式、颜色；保存修改也会重新验证；
   - 垃圾桶：删除；
   - 状态行：显示 `计算中…`、`最新 …`、`N 个触发点`、`N 个触发点 · M 段区间`，或验证/计算错误；
   - `未来引用` 标签：表示表达式中存在负的 Ref/Delta 偏移。

图层定义写入 `localStorage["tdxview.expressionLayers.v1"]`，不会上传到任何服务器。最多 6 个图层；删除或改名只影响本机。

## 4. Worker 接口

`evaluate_expression` 已加入 Electron 主进程白名单与 worker 分发：

```json
{"method":"evaluate_expression","params":{"symbol":"CN.SH.600519","interval":"1D","expression":"(ROC20 > 1.05) & (RSQR20 > 0.7)"}}
```

成功返回（节选）：

```json
{
  "symbol":"CN.SH.600519", "interval":"1D", "expression":"...",
  "barCount":725, "isBoolean":true,
  "values":[0,0,0,1,...], "triggers":[40,53,...], "ranges":[{"from":40,"to":45}],
  "count":144, "rangeCount":28, "lastValue":0.0, "lastTruthy":false,
  "lookahead":false,
  "usedFields":[], "usedFactors":["ROC20","RSQR20"], "usedOperators":["And","Gt"],
  "warnings":[],
  "note":"表达式基于当前图表周期的 K 线计算；触发定义为结果有限且 > 0（布尔 True = 1）。"
}
```

`values` 与同一标的/周期的 OHLCV `bars` 按下标对齐（`barCount` 相等），布尔值以 0.0/1.0 返回。`triggers`、`ranges` 都是 bars 的下标（0-based）。`evaluate_expression` 在 worker 内用最近 32 个结果做 LRU 缓存，但缓存键包含 symbol/interval/expression，且不会绕开当前周期检查。

解析与计算实现在 [app/worker/qlib_expression.py](../app/worker/qlib_expression.py)，服务包装在 [app/worker/factor_service.py](../app/worker/factor_service.py) 的 `evaluate_expression()`；UI 在 [ExpressionMenu.tsx](../app/src/components/ExpressionMenu.tsx) 与 [TradingChart.tsx](../app/src/components/TradingChart.tsx)。

## 5. 安全、范围与已知限制

- 解析使用 Python `ast.parse` + 手写 AST 求值；**不使用 `eval/exec`**，不允许属性访问、下标、lambda、推导式、关键字参数、import、文件或网络访问。未知字段、未知算子、未知标识符、超长表达式（>1000 字符）或过多语法节点（>600）会直接报错。
- 只对当前图表的单标的 bars 计算；不支持跨标的变量、数据下载、自定义函数定义、赋值、循环、字符串操作、`$close@5min` 跨周期字段等。
- 支持的是 Qlib 表达式的一个**透明子集**，不是完整 Qlib 表达式运行时的逐字节等价实现；`qlib_alpha158.py` 和 `qlib_expression.py` 有对照测试（46 项 worker 测试）。
- 分钟线的原始 `amount` 为空，因此 `$amount` / `$vwap` 及依赖它们的表达式的对应值会是 NaN，并给出 warning；分钟 `$volume` 已按手→股换算。
- 内置 Alpha158 因子 ID 用在非日线周期时是“同公式周期化”结果，界面的响应 `warnings` 和状态提示会明确说明。
- `Ref(x, -n)`、`Delta(x, -n)` 使用未来数据会显示未来引用警示，但本功能不阻止研究用途；不要把它们直接当作交易信号。
- 触发点、区间和曲线只是**可视图层**，不参与策略回测，也不会发出交易指令；不构成投资建议。

## 6. 相关截图

- [表达式编辑器](screenshots/expression-editor.png)
- [表达式图层管理](screenshots/expression-manager.png)
- [主工作区](screenshots/main-workspace.png)
