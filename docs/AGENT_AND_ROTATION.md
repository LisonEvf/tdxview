# 因子轮动（错位回测）与 AI 因子研究员

这两项功能回答两个问题：

1. **因子的 IC / ICIR 不是常数**：过去好用不代表下一期好用。工具栏/主导航的 `因子轮动` 用滚动 IC、滚动 ICIR 和“错位”因子选择回测，把这种变化画出来。
2. **LLM 怎样参与因子研究而不只聊天**：`AI 研究` 是一个可配置的 tool-using Agent，只能调用本地只读因子工具，拿真实结果来比较、筛选、提出验证方案。

> 两者都只使用本地历史快照（可选实时 overlay 不参与它们），不连接券商、不下单，也不构成未来收益承诺或投资建议。实时行情的范围见 [LIVE_MARKET.md](LIVE_MARKET.md)。

---

## 1. 因子轮动：IC / ICIR 随时间变化

### 1.1 定义

- **日度 RankIC**：每个交易日、固定样本池内，因子值与 Qlib Alpha158 次日标签 `close[t+2]/close[t+1]−1` 的 Spearman 截面相关。
- **滚动 IC**：过去 `rollingWindow` 个日度 IC 观测的算术均值（窗口默认 40 日，`min_periods = rollingWindow`）。
- **滚动 ICIR**：同一窗口的 IC 均值 ÷ IC 样本标准差（ddof=1，**未年化**）。它是“近期因子预测是否稳定”的滚动指标，不是对未来 ICIR 的预测。
- 面板同时画出所有候选因子的滚动 IC 与滚动 ICIR；默认显示选中次数最多的 5 个，可点击图例任意显隐，或“只看被选中 / 显示全部”。

### 1.2 “错位”到底错在哪里

Alpha158 的日度标签是 `close[t+2]/close[t+1]−1`，在 t 日收盘时还不知道；**日期为 t 的 IC 最早到 t+2 收盘才知道**。因此：

- 每个调仓日 `dt` 只允许使用截止到 `cutoff = dt − signalLag` 个交易日的 IC 观测；
- `signalLag` 默认 **2 个交易日**，后端强制最小为 2，不能设 0/1；
- 面板的调仓记录同时显示 `调仓日` 与 `IC cutoff`，二者分开，便于审查；
- 滚动指标在 cutoff 日之后（包括 dt 当天）的变化**不会影响**当次的因子选择。

`signalLag` 可以调大（3/5/10 日）做更保守的“错位版本”。

### 1.3 每期如何选择因子与股票

对每个调仓日 `dt`：

1. 对每个候选因子，取 `≤ cutoff` 的最近 `rollingWindow` 个日度 IC，算滚动 IC 与滚动 ICIR；
2. **只保留滚动 IC > 0 的候选**，按滚动 ICIR 从高到低排序，取前 `topKFactors` 个（默认 3）；
3. 如果没有任何候选滚动 IC > 0 → **当期现金**（收益 0，不扣组合成本），会记录在 `cashRebalanceCount`；
4. 对选中的每个因子，在 dt 当天计算固定样本池内的截面百分位排名（0–1），等权平均成综合分；
5. 做多综合分最高的 `topPct`（默认 20%）股票，等权，持有 `horizon`（默认 5）个交易日；
6. 执行口径与现有单因子回测一致：信号日下一收盘价建仓、持有 horizon 日后收盘退出，收益 `close[t+h+1]/close[t+1]−1`；每次有效调仓扣 `costBps` 双边成本（默认 20bp）。现金期不收费；
7. 基准为同一样本池、同一持有期的等权组合（不计成本）。

默认候选是跨类别的 16 个因子：

```
ROC20, RSQR20, BETA20, STD20, CORR20, VSUMP20, VSUMD20, CNTP20,
QTLU20, RSV20, RANK20, MA20, WVMA20, VSTD20, KMID, KLEN
```

可改成最多 24 个任意 Alpha158 因子 ID。各参数的范围、单位、默认值都在面板的 `factor_rotation` 响应中返回。

### 1.4 参数与输出

| 参数 | 默认 | 说明 |
|---|---:|---|
| `factors` | 上述 16 个 | 候选因子 ID（≤24） |
| `horizon` | 5 | 持有/调仓周期，可选 1/5/10/20/40 个交易日 |
| `topPct` | 0.2 | 做多综合分头部比例，可选 0.1/0.2/0.3/0.5 |
| `costBps` | 20 | 每次有效调仓扣减的双边成本（bp） |
| `universeSize` | 300 | 固定为最新交易日成交额前 300 只（可传 30–1000，默认面板 300） |
| `rollingWindow` | 40 | 滚动 IC / ICIR 的 IC 观测窗口（10–120） |
| `topKFactors` | 3 | 每期选择的因子数（1–5） |
| `signalLag` | 2 | IC 信息错位的交易日数（≥2，≤20） |
| `window` | 240 | 回测最近多少个有效交易日（60–500） |

成功响应（摘要）：

```json
{
  "params": {"factors":["..."],"horizon":5,"topPct":0.2,"costBps":20,
    "rollingWindow":40,"topKFactors":3,"signalLag":2,"window":240,
    "startDate":"2025-12-15","endDate":"2026-12-04",
    "rebalanceCount":48,"activeRebalanceCount":48,"cashRebalanceCount":0,"factorSwitchCount":41},
  "metrics": {"totalReturn":0.365,"benchmarkTotalReturn":0.3228,"excessTotalReturn":0.0422,
    "annualizedReturn":0.3864,"maxDrawdown":-0.3624,"sharpe":0.987,
    "informationRatio":0.3217,"winRate":0.604,"beatBenchmarkRate":0.542},
  "equityCurve":[{"date":"...","equity":1.0,"benchmark":1.0}],
  "periods":[{"date":"...","cutoffDate":"...","selectedFactors":[
     {"factor":"MA20","rollingIc":0.143,"rollingIcir":0.689}],
     "active":true,"selectedCount":60,"netReturn":0.0639,"benchmarkReturn":0.0353}],
  "rolling": {"window":40,"dates":["..."],
     "factors":[{"id":"MA20","ic":[],"icir":[],"latestIc":0.143,"latestIcir":0.689,
        "meanIc":0.07,"meanIcir":0.4,"timesSelected":25}]},
  "factorUsage": {"MA20":25},
  "durationMs": 7396,
  "method": {"selection":"...","whyCutoff":"...","portfolio":"...","warning":"..."}
}
```

字段：`ic`、`icir` 是对齐到 `rolling.dates` 的数组（缺数据的位置为 null）；`periods[].selectedFactors` 保存当次选中的因子及其在 cutoff 的滚动 IC/ICIR；`factorUsage` 是每只因子在有效调仓期被选中的次数。

### 1.5 界面

主导航点击 **`因子轮动`**：

1. 首次打开会自动用默认参数计算（worker 首次约 8–20 秒；相同参数后续命中缓存，任务在 worker 内以内存 + 磁盘缓存保存）；
2. 顶部参数区可改候选因子、周期、持有比例、滚动窗口、topK、错位天数、区间、成本，再点 `运行错位回测`；
3. 结果区包括 9 个指标卡、滚动 IC / 滚动 ICIR 双图、错位轮动净值 vs 等权基准、调仓记录表（调仓日、IC cutoff、选中因子及当时滚动 IC/ICIR）、完整方法说明；
4. 调仓表倒序显示，最新一期在最上方；每行保存 cutoff 与所选因子，可复核是否用了未来信息。

### 1.6 必须一起阅读的局限

- **样本固定**：固定使用“最新交易日成交额前 300 只”，不是每个历史日期当时可投资的前 300 只；这是明显的幸存者偏差与回看选择偏差。
- **未复权、未剔除 ST/停牌/涨跌停**：Alpha158 日线来自 `md.bar`，`adjust_type=none`。
- **候选因子集合、窗口、参数都是人选的**：调参本身会过拟合。错位只去掉了“选因子时直接看未来 IC”的路径，并不消除其他偏差。
- **ICIR 未年化**；滚动 ICIR 高不代表下一期一定继续有效；滚动 IC 为负的因子在该策略中会被跳过（不能赚“反向因子”的钱）。
- **成本是简化假设**（每期固定 bp 双边）；没有冲击成本、滑点、冲击非线性、资金容量约束。
- 回测区间、持有周期等指标只在历史样本内计算；不构成投资建议。

### 1.7 和单因子回测 / 因子详情的关系

- `因子详情`（因子库）：固定单因子的最近 120 日 RankIC、ICIR、五分组、完整日度 IC 曲线与最新截面；适合判断一个因子“最近表现怎样”。
- `因子轮动`：把这些指标变成滚动时间序列，并在每个调仓日只用过去信息选因子；适合问题“这个因子以前好用但现在是否还值得留”“换因子/组合是否改善”。
- `策略测试`（策略）：单因子静态轮动回测；不适合回答“因子好坏随时间切换、需要动态选择”的问题。

源码：[factor_service.py](../app/worker/factor_service.py) 的 `factor_rotation()`、[FactorRotationModal.tsx](../app/src/components/FactorRotationModal.tsx)。

---

## 2. AI 因子研究员：LLM Agent 工程

### 2.1 是什么

`AI 研究` 是一个 **Renderer 内的 Agent 循环**，不是把模型输出当作数据来源。整体数据流：

```
用户问题
  → Renderer AgentModal 组织 messages + 8 个工具 schema
  → Electron main（llm:chat）→ 出站 HTTPS → 用户配置的 OpenAI 兼容 LLM
  ← 工具调用（tool_calls）
  → Renderer executeAgentTool → window.tdxview.request → 主进程 → Python stdio worker → DuckDB/Parquet
  ← 紧凑 JSON 工具结果
  → 作为 role=tool 消息回传给 LLM …（最多 7 轮）
  ← 最终中文回答（展示来源工具/结果摘要）
```

- 只有用户主动在 `AI 研究 → 模型连接 → 管理模型提供商` 保存某个提供商的 API Key（或配置环境变量）并选中模型、发起对话后，才会由 **Electron 主进程** 向该提供商的 Base URL 发出请求。
- 行情、因子、回测仍全部由本地 worker 计算，Agent 的 8 个工具也只读取本地 `asOf` 快照。worker 的**可选实时 overlay**（顶部 `本地快照` → `实时行情`，TDX 上游 TCP）与 LLM 无关，Agent 不调用 `live_*`；默认离线，仅用户开启实时模式后 worker 才向上游出站。LLM 只看到用户问题和工具返回的摘要数据（以及系统提示）。
- 渲染进程 CSP 仍是 `connect-src 'none'`，渲染层没有任意网络能力；所有 LLM 网络调用都集中在主进程 `callLlm()`。
- 默认不配置 API Key 时，本功能保持未配置状态，不会发起任何外部请求。

### 2.2 模型配置：参考 DSH 的模型设置

参考 DSH 模型页把“提供商资料 / 凭据 / 模型列表 / 当前模型”拆开管理，而不是只有一个全局 Base URL + Model。入口：**`AI 研究` → 右侧 `模型连接` → `管理模型提供商`**（原生 `<dialog>`，支持 Esc / 点击遮罩关闭，焦点由浏览器管理）。

![模型提供商设置：多提供商、只写 Key、模型列表与当前模型切换](screenshots/llm-provider-settings.png)

#### 提供商与模型

| 字段 | 说明 |
|---|---|
| 显示名称 | 用户可改，例如“公司网关 / Kimi” |
| Provider ID | 小写字母开头，1–32 位 `a-z 0-9 . _ -`；**创建后不可改**；请求/凭据/当前模型引用都用它 |
| Base URL | OpenAI 兼容根地址，如 `https://api.deepseek.com`、`https://api.openai.com/v1`；可粘贴到 `/chat/completions`，后端会自动去掉该后缀；仅允许 HTTPS 或 localhost/127.0.0.1 HTTP；URL 禁止内嵌账号密码 |
| API 协议 | 当前客户端只实现 **OpenAI Chat Completions**（界面只读）。DSH 的 OpenAI Responses / Anthropic Messages / Gemini 原生协议尚未加入适配层；这些服务可经支持 OpenAI Chat 的网关接入 |
| API Key 环境变量 | 可选后备，如 `DEEPSEEK_API_KEY`；主进程从当前环境读取，界面只显示是否检测到，不显示值 |
| 模型列表 | 每行/逗号一个模型 ID，单个提供商最多 50 个；可手动填写或 `获取可用模型` |

- 首次运行/无配置：预置 **DeepSeek** 提供商（`id=deepseek`，`https://api.deepseek.com`，模型 `deepseek-chat` / `deepseek-reasoner`），当前模型 `deepseek-chat`，**没有 API Key**。
- `添加模型提供商`：内置预设 **OpenAI、Moonshot Kimi、智谱 GLM**，或 **自定义 OpenAI 兼容 API**；预设仅预填 ID/名称/Base URL/环境变量，模型需发现或手填；`custom` 由用户填写全部字段。也可添加多个自定义提供商（如本地 Ollama、公司网关）。
- `获取可用模型`：向已保存提供商的 `GET {Base URL}/models` 发带 Bearer 的请求，兼容 `data[]` / `models[]` / 根数组，最多取 200 个合法 ID；返回项在界面以复选框显示，`加入所选模型` 先写入草稿，点 `保存提供商` 后才生效。**不会自动覆盖**原有模型列表；端点不支持发现时仍可手填。
- 当前模型：在“模型列表”下方的模型胶囊点击切换，或在 `AI 研究` 右侧的 `切换模型（按提供商分组）` 下拉框选择（切换提供商+模型一步完成）。选择会持久化，**下一次请求生效**；切换失败（模型不在列表）会显示错误。删除当前提供商、或修改模型列表导致当前模型不存在时，回退到第一个提供商/模型。
- 提供商刚添加但没有模型时可以保存并通过 `获取可用模型` 找模型，但选择模型/测试/对话前需要有模型。
- 任一模型不支持 `tools` 函数调用时，provider 的错误会显示在状态区，不会静默降级。

#### 凭据（只写）

- `llm:get-config` 只返回公开视图：`hasStoredKey`、`hasEnvKey`、`keySource`（`stored` / `env` / `none`）、`keyMasked`、`secureStorage`，**不返回 Key**。有保存 Key 时显示 DSH 风格脱敏预览（≥17 字符显示前 5 与后 4，如 `sk-ab…9xyz`；较短则全为圆点）。
- 有已保存 Key 时，界面默认只显示预览以及 `更换 API Key` / `清除 API Key` 按钮；点更换才出现密码输入框（可临时点眼睛显示当前输入；`aria-pressed` 表示显示状态）；清空输入或取消更换保留旧 Key；清除后需 `保存提供商` 才生效。**再次保存其他字段不会改动旧 Key**（只有显式提交新的非空 Key 或 `clearKey` 才变更）。
- 凭据优先规则：**已保存 Key > `apiKeyEnv` 指定的环境变量 > 无可发布凭据**。清除了保存 Key 后，如果环境变量仍有值，界面/凭据状态会显示 `env`，仍可使用。
- 存储：`userData/llm-config.json`（v2）。每个提供商的 Key 在系统 `safeStorage` 可用时加密后存；不可用时存为本机 base64 并由界面提示。Key 不写日志、不进 localStorage、不通过 IPC 返回渲染层；目前没有 Keychain 等额外存储。
- 旧版 `llm-config.json`（单 `baseUrl/model/key` 对象）在首次读取时自动迁移成 DeepSeek 提供商，原来的 Base URL、Model、Key 保留；原配置字段不再使用。当前构建没有预置任何 API Key，需你填写或设置环境变量。

存储结构示意（`key` 已是加密或 base64 字符串，不是明文）：

```json
{
  "version": 2,
  "activeProviderId": "deepseek",
  "activeModel": "deepseek-chat",
  "providers": [
    {
      "id": "deepseek", "name": "DeepSeek",
      "baseUrl": "https://api.deepseek.com", "protocol": "openai-completions",
      "apiKeyEnv": "DEEPSEEK_API_KEY",
      "models": ["deepseek-chat", "deepseek-reasoner"],
      "key": "<encrypted-or-base64>", "protected": true
    }
  ]
}
```

#### 测试与连接

- `测试连接`（模型提供商编辑区）或右侧 `模型连接` 的 `测试连接`：向当前/该提供商的 `Base URL + /chat/completions` POST 一条“只回复 OK，不要解释。”、`temperature: 0`，无 tools 的短请求；显示 `连接成功 · providerId / model · 延迟 · 回复`。用于验证地址、Key、模型与出站网络，不代表模型支持工具调用。
- 模型发现无需先选择当前模型，但需要提供商已保存且可用凭据（已保存 Key 或环境变量）。
- Base URL 的输入默认示例是 `https://api.deepseek.com`；任意 OpenAI 兼容的 `/chat/completions` 服务都可以，**不限定 DeepSeek**，只要支持 `tools` 函数调用。
- API Key 是你与 LLM 服务商之间的凭据；应用不提供、不代理、不销售 LLM 服务。

### 2.3 8 个只读工具

| 工具名 | 作用 |
|---|---|
| `search_factors` | 在 158 个 Alpha158 因子中按 ID/中文标题/描述/表达式搜索，返回精简元数据 |
| `get_factor_detail` | 单因子完整历史评价摘要（RankIC、ICIR、五分组、覆盖率、最近 IC、最新截面前列） |
| `run_factor_rotation` | **错位因子轮动回测**：滚动 IC/ICIR 摘要、净值指标、最近调仓选择记录 |
| `run_factor_backtest` | 单因子静态轮动回测（做多因子值最高比例） |
| `get_symbol_factor_snapshot` | 指定 A 股最新因子快照（值、zscore、百分位、覆盖率） |
| `get_factor_series` | 指定股票、因子的最近日度序列与统计 |
| `get_universe_ranking` | 本地截面排行（涨跌 / 成交额 / 涨速 / 5分钟涨幅 / 换手 / 振幅） |
| `search_symbols` | 按代码/名称/别名解析 `CN.SH.600519` 形式的 symbol |

没有 shell、文件系统、浏览器、任意 HTTP 请求或写数据库/下单工具。工具失败会作为带 `error` 的 tool 结果回给模型（不会崩溃整轮对话）；未知工具名被拒绝。工具执行在渲染层，worker 仍做所有参数/周期/排序白名单校验。

### 2.4 Agent 循环与界面

- 系统提示：要求所有数字/事实来自工具结果、先取证再给结论、偏好用 `run_factor_rotation` 回答 IC/IR 变化与选择、报告区间/参数/成本/风险；明确日期与样本偏差边界。
- 每用户提问最多 **7 轮**模型调用；每轮可返回多个 `tool_calls`，顺序执行。
- 右侧工具列表会显示每个工具的 execute 状态（running / done / error）、摘要、可展开的参数/结果；最终回答显示在对话中。
- 首次打开有 4 个示例问题；可一键填入输入框。`Enter` 发送，`Shift+Enter` 换行，`Esc` 关闭面板。
- “清空对话”同时重置 renderer 的 API 上下文；不清除 LLM 配置。
- 工具结果会先被压成紧凑 JSON（如 `run_factor_rotation` 只返回指标、最后 10 期、滚动摘要与最近净值点，完整曲线仍在界面面板中）；特别长的结果最大 40000 字符传入模型，界面折叠预览最多 5000 字符。
- 目前是 **非流式**：等待期间显示“正在请求 LLM / 正在执行工具 / 正在分析工具结果”等状态；不保存对话到磁盘（关闭应用后清空）。额度、速率限制、服务端错误都会作为错误消息显示。

### 2.5 推荐提问方式

- “最近 120 日哪些 Alpha158 因子的 IC 和 ICIR 比较稳定？先给证据，再说风险。”
- “比较 ROC20、RSQR20、STD20 的滚动 IC/ICIR 变化，跑一次错位轮动回测；告诉我 signalLag、topK 和成本设置。”
- “我想做 3 因子组合；IC 变差时如何用错位回测决定是否继续使用？给我可复现因子与参数。”
- “用本地工具看贵州茅台的最新因子暴露，挑出相对自身分布偏高/偏低的因子。”

Agent 的“研究结论”不是财务建议；任何选股/因子使用建议都应以原始工具输出、样本外验证和风险约束复核为准。

### 2.6 安全与隐私边界

- `llm:get-config` 只返回提供商公开视图（字段、模型、`hasStoredKey`/`hasEnvKey`/`keySource`/`keyMasked`/`secureStorage`、当前选择）；不返回 Key 或环境变量值。
- 主进程 IPC 白名单：`llm:get-config`、`llm:add-provider`、`llm:update-provider`、`llm:remove-provider`、`llm:select-model`、`llm:test-provider`、`llm:discover-models`、`llm:chat`。provider 操作只在 main 修改配置；更新时 `apiKey` 为空不会改旧 Key，`clearKey` 才清除。
- URL 校验：HTTPS，或仅限 localhost/127.0.0.1 的 HTTP；禁止 URL 用户名/密码；去掉 query/hash；可自动去掉粘贴进来的 `/chat/completions` 后缀。模型名限长度/字符，单提供商最多 50 个模型，Provider ID 限小写 ID 格式且不可重命名。提供商通过 `add-provider` 添加、`update-provider` 修改、`remove-provider` 删除，渲染层不能指定任意出站 URL；发现/测试/对话 URL 都来自已保存的 `baseUrl`。
- 对 LLM 返回做字段白名单化（content/tool_calls/usage/model/latency）；错误只取 provider 的 message 并限长；请求超时 120 秒、模型发现 30 秒。
- 主进程仅允许 `llm:chat` 发送 `messages`（≤120 条）、`tools`（≤20 个函数定义）、temperature；不带上配置中的 Key 到日志/返回体。`llm:discover-models` 只发 GET `/models` 并返回最多 200 个模型 ID；`llm:test-provider` 只发一条短消息。
- 无法保证第三方 LLM 服务如何保存用户输入；不要把不该发送的敏感数据写进提问。对话中可能包含本地行情的因子/回测摘要。
- E2E 用 **本机 127.0.0.1 的 mock OpenAI 兼容服务**（`POST /chat/completions` 和 `GET /v1/models`）验证提供商编辑、只写 Key、模型发现、切换/删除、更换/清除 Key 和工具调用循环；不向外部 LLM 发送请求，也不需要真实 API Key。截图中的 `deepseek` 被临时指向 mock，`mock-lab / mock-alpha / mock-beta` 是测试提供商与模型；E2E 结束前清除了测试 Key。

源码：[AgentModal.tsx](../app/src/components/AgentModal.tsx)、[agentTools.ts](../app/src/lib/agentTools.ts)、[main.cjs](../app/electron/main.cjs)（LLM IPC）、[preload.cjs](../app/electron/preload.cjs)。

---

## 3. 相关验证

- `npm run test:worker`：**46 项通过**，覆盖滚动 IC cutoff 选择、`signalLag` 强制 ≥2、equity 复利恒等式、参数/候选校验、自动研究切分/闸门/台账、实时字段映射/失败回退、午休占位标签等；详见 [TESTING.md](TESTING.md)。
- `npm run test:e2e`：E2E 打开 `因子轮动`，等待默认 16 因子轮动结果并验证指标卡、48 行调仓记录、16 个图例、5 条默认显示曲线；再用本机 mock LLM 在 `AI 研究` 中编辑 DeepSeek 提供商（Base URL 指向 mock）、保存并测试 Key、发送问题，真实走通 `LLM → tool_call(search_factors) → worker → tool 结果 → 最终回答` 两次请求；随后 **添加自定义提供商 → 保存 → 获取 2 个可用模型 → 勾选并保存 → 切换到 `mock-alpha` → 删除并回退 → 更换 API Key → 清除 API Key**。验证 `getConfig` 返回 2 个提供商、`keyMasked` 已脱敏且 `test-key-not-real` 不出现在渲染层配置；另外打开 `自动研究`，断言默认 37 个候选、0 个通过闸门、逐项 check 与留出回测、同参数复用不重复计 trial；结果 0 未捕获异常、0 renderer HTTP 资源，共 20 张过程截图。可选 `TDXVIEW_E2E_LIVE=1` 会再验证真实 TDX 上游并多截一张实时图；详见 [LIVE_MARKET.md](LIVE_MARKET.md)。
- 该 mock 服务只监听 `127.0.0.1` 的临时端口，仅 E2E 生命周期内存在，不属于产品服务。
