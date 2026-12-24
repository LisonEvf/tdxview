# M1 验收记录：可信数据底座与自研因子接入

**日期** 2026-12-22  
**范围** P0 第一层（HFQ + 历史 PIT 成交额样本池）+ P1（自研因子注册/求值）  
**数据快照** `asOf=2026-12-18`

## 已交付

- 因子研究统一读 `DataService.load_research_panel(universe_size)`：每日按当日成交额取前 N 只，使用完整历史的 HFQ 复权价格、成交量反向调整、成交额不变；标签按**市场交易日历**在完整历史上计算后回到入池行，缺 bar 的持有期置 NaN，不再按个股自己的下一行顺延。
- 因子研究缓存、`ResearchService.snapshot` / `roundKey` 纳入 `dataVersion=rd_hfq_pit_amount_v1`；旧未复权/固定池结果不会被复用。`factor_detail` / `backtest` / `factor_rotation` / `research_round` 结果显式返回数据版本与残余偏差说明。
- `custom_factor_service.py`：不可变自研因子定义（`OF_...@version`、公式、公式哈希、priorSign、horizon、warmup）；`qlib_expression.expression_warmup()` 支持嵌套滚动与 Alpha158 引用；full-window warmup 遮罩；未来引用/布尔/常数/语法错误拒绝；注册表损坏时不覆盖原文件。
- `FactorService` 统一解析 Alpha158 裸 ID 与自研 `@version`；现有因子详情、回测、轮动、自动研究可混用；`roundKey` 包含因子定义指纹。新增 worker / Electron 白名单方法 `custom_factor_list`、`custom_factor_register`。
- 本机 userData 的 `custom-factors/registry.json` 已登记 Sprint 0 的两个定义：`OF_AMOUNT_TERM_5_60@0.1.0`、`OF_VWCLV_5@0.1.0`。登记只是定义，不是有效性结论。

## 核验

| 核验 | 结果 |
|---|---|
| 日线快照 | 3,899,555 行 / 5,583 只 / 725 个交易日，与手册一致 |
| 历史 PIT 样本（默认 300） | 725 个交易日 × 300 = 217,500 条入池行；去重并集 3,687 只；不再等于最新成交额前 300 的历史回看 |
| 入池上限测试（30 只） | 每个有效日恰 30 只；首日与末日成分不同；入池行只占完整并集历史的一部分 |
| HFQ 连续性 | 抽查 20 个公司行动除权日：调整后收益与 `close/pre_close - 1` 的最大绝对误差 `2.22e-16` |
| 未来数据稳定性 | 合成除权样本上 HFQ 乘数前缀稳定；同一样本 QFQ 不满足前缀稳定，因此研究使用 HFQ  |
| Worker 测试 | `python -m unittest discover -s worker/tests -p "test_*.py" -v`：**62 tests OK**（约 99 秒） |
| UI 类型检查 | `npm run typecheck` 通过（本次文案改动后复跑） |

自动研究的**自动闸门基线**（仅用于说明旧有演示，不是人工候选证据）：以新口径重跑当前快照默认 26 个 Alpha158 因子，37 个 evaluated、7 个 gatePassed（5 个单因子、2 个组合）；`validated` 只表示内置闸门通过。

## 红队复核后完成的修复

- `factor_rotation` 在 PIT 样本池上遇到“同一日部分股票缺标签”时长度错位/崩溃：已先按全截面算综合分，再过滤无标签行；补了 `horizon=1, universe=300` 的回归测试。
- 标签原来按个股自己的下一行 shift，停牌缺行会把 1 日持有期拉长成数周：已改为市场交易日历的 `calendar_forward_label`，`t+1` 或 `t+1+h` 缺 bar 则为 NaN；补了合成交易日历测试。
- 自研因子的因子向量/详情/回测/轮动缓存键加入 `formulaHash + warmup`，避免注册表被替换后同 key 仍命中旧公式结果。
- `_samples` 不再同时保留 300/500/1000 三个完整 PIT 面板；切换 `universeSize` 会清掉旧因子/标签/轮动缓存，降低 OOM 风险。`CustomFactorService.meta()` 不再把 `warmup` 误标成 Alpha158 的 `window`。
- 手册补充：`evaluate_expression` 做研究抽检时必须显式传 `adjust='hfq'`、`interval='1D'`；登记字段按实际 camelCase 记录，生命周期状态归 P2 台账。

## 仍未完成（不能升级）

- **G0b 未完成**：仓库 `ref.instrument.status` 全为 `LISTED`，没有退市标的历史；行业、市值、ST、停牌/涨跌停字段仍不可用，也没有风格中性化。当前最多做到 `research_candidate`，不能到 `research_ready`。
- **P2 未实现**：现有自动研究仍是一次调用同时看训练/验证/留出；没有整批一次性留出锁定，也没有 HAC/块 bootstrap、BH-FDR、DSR、PBO 或 append-only 证据台账。
- **P3 未实现**：没有专用自研因子 UI 页面或可发布的研究信号卡；新 worker 方法目前只到后端/安全白名单。
- **数据审计受限**：`_adjust_multipliers` 对 `pre_close/prev_close` 超出 `[0.05, 20]` 的异常值静默按 1 处理；当前快照未触发（min≈0.329），但应在 P2/数据审计中改为显式告警。停牌/缺行导致标签 NaN 现在正确了，但交易约束仍未被剔除。

## 完整性事件（必须保留）

在 M1 实现期间做自研因子路径烟测时，**误将 `OF_AMOUNT_TERM_5_60@0.1.0` 用真实快照调用了 `factor_detail`（最近 20 日窗口、30 只池）和一轮自动研究（默认窗口/池）**。这使该候选在当前 `2026-12-18` 快照上的留出窗被查看，不能作为干净的 G4 证据；该次结果未持久化进正式台账、未作为结论使用。`OF_VWCLV_5@0.1.0` 及其余 Sprint 1 假设尚未用真实标签评价。后续必须用新的快照做前瞻确认，不能把这次烟测的数值当作有效因子结果。

## 下一步

按手册顺序进入 **P2**：先做 train/validation-only 的筛选接口与整批一次性留出锁定，再补统计检验与 append-only 证据台账；在行业/市值/退市/交易约束数据补齐前，G0b 状态保持未通过。
