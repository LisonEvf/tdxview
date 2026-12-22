# 数据库表结构总览

本文档由当前工作区的 schema 元数据生成。库中物理表分属两套存储：

- **Canonical Parquet 仓库**：`data/warehouse/2026_12_parquet/`，57 张 Hive/Parquet 表（56 张 canonical 表 + `md.intraday_minute_meta`），共 1,049 个物理列。权威类型定义是 `_schema/<schema>.<table>.parquet`；`schema/warehouse_fields.csv` 提供字段说明，`schema/warehouse_tables.csv` 提供主键、分区和表说明。
- **语义状态库**：`data/warehouse/2026_12_semantic.duckdb`（运行时自动创建），3 张 DuckDB 表：`serve.snapshots`、`serve.points`、`serve.documents`。

DuckDB 视图（`schema/warehouse_views.sql`）不是物理表，它们是 `read_parquet(...)` 的查询视图；已在文末单独列出。

## 1. Canonical 仓库：57 张表总览

行数为当前工作区的实际 Parquet 元数据统计；0 表示只有 `_schema` 契约、没有数据文件。

| 表 | 类别 | 列数 | 行数 | 分区 | 逻辑主键 |
|---|---|---:|---:|---|---|
| `fund.company_finance` | fundamental | 47 | 5,587 | — | instrument_id, updated_date_raw, source_protocol |
| `fund.corporate_action` | fundamental | 25 | 188,519 | ex_year | instrument_id, ex_date, action_category, source_protocol, action_seq |
| `fund.f10_category` | reference | 18 | 0 | — | instrument_id, category_seq, source_protocol |
| `fund.f10_section` | fundamental | 20 | 0 | — | instrument_id, category_seq, part_seq, source_protocol |
| `md.auction_tick` | fact | 15 | 0 | year(trade_date), month(trade_date), trade_date | instrument_id, trade_date, source_protocol, batch_id, row_ordinal |
| `md.bar` | fact | 24 | 3,899,555 | year(trade_date) | instrument_id, freq, bar_time, adjust_type |
| `md.board_quote_snapshot` | fact | 33 | 0 | year(trade_date), month(trade_date) | board_id, trade_date, quote_at, source_protocol, batch_id, row_ordinal |
| `md.board_series_point` | fact | 14 | 0 | year(trade_date), month(trade_date) | board_id, series_type, trade_date, point_index, source_protocol |
| `md.capital_flow` | fact | 22 | 0 | year(trade_date), month(trade_date) | instrument_id, trade_date, source_protocol, batch_id, row_ordinal |
| `md.chart_sample_point` | fact | 5 | 0 | year(trade_date), month(trade_date) | series_id, point_index |
| `md.chart_sample_series` | fact | 10 | 0 | year(trade_date), month(trade_date) | series_id |
| `md.history_order_level` | fact | 12 | 0 | year(trade_date), month(trade_date), trade_date | instrument_id, trade_date, source_protocol, batch_id, level_index |
| `md.index_momentum_point` | fact | 10 | 0 | year(trade_date), month(trade_date) | instrument_id, trade_date, point_index, source_protocol |
| `md.intraday_minute` | fact | 16 | 936,452,880 | trade_date | instrument_id, trade_date, point_index, source_protocol |
| `md.intraday_minute_meta` | auxiliary | 12 | 3,901,887 | trade_date | instrument_id,trade_date,source_protocol |
| `md.market_count_snapshot` | fact | 12 | 0 | year(as_of_date), month(as_of_date) | market_key, as_of_date, source_protocol, batch_id, row_ordinal |
| `md.quote_metric` | fact | 19 | 44,696 | trade_date | instrument_id, trade_date, quote_at, source_protocol, batch_id, row_ordinal, metric_code |
| `md.quote_snapshot` | fact | 52 | 5,587 | trade_date | instrument_id, trade_date, quote_at, source_protocol, batch_id, row_ordinal |
| `md.rank_item` | fact | 20 | 0 | year(as_of_date), month(as_of_date) | rank_type, scope_market, as_of_date, source_protocol, batch_id, row_ordinal |
| `md.series_meta` | fact | 30 | 0 | year(trade_date), month(trade_date) | instrument_id, series_kind, trade_date, source_protocol, batch_id, row_ordinal |
| `md.trade_tick` | fact | 22 | 0 | year(trade_date), month(trade_date), trade_date | instrument_id, trade_date, source_protocol, batch_id, row_ordinal |
| `md.unusual_event` | fact | 27 | 0 | year(trade_date), month(trade_date) | instrument_id, trade_date, source_protocol, batch_id, row_ordinal |
| `md.volume_profile` | fact | 13 | 0 | year(trade_date), month(trade_date), trade_date | instrument_id, trade_date, source_protocol, batch_id, level_index |
| `ops.dataset_manifest` | ops | 18 | 1,518 | — | manifest_id |
| `ops.file_asset` | ops | 24 | 0 | — | asset_id |
| `ops.ingest_conflict` | ops | 16 | 0 | — | conflict_id |
| `ops.ingest_run` | ops | 21 | 16,858 | dataset | run_id |
| `ops.raw_payload` | ops | 24 | 95,093 | parse_outcome, source_protocol | raw_id |
| `ops.schema_version` | ops | 14 | 13 | — | table_name, schema_version |
| `ops.server_observation` | ops | 32 | 0 | year(observed_at), month(observed_at) | source_protocol, observed_at, observation_seq |
| `ref.board` | reference | 25 | 0 | — | board_id |
| `ref.board_member` | bridge | 19 | 0 | year(snapshot_at), month(snapshot_at) | source_protocol, relation_kind, board_id, instrument_id, snapshot_at, source_row_no |
| `ref.industry` | reference | 9 | 0 | — | industry_key |
| `ref.instrument` | reference | 24 | 53,531 | market_key | instrument_id |
| `ref.instrument_alias` | alias | 20 | 0 | — | alias_id |
| `ref.instrument_category` | reference | 12 | 0 | — | category_id |
| `ref.instrument_observation` | observation | 22 | 0 | year(snapshot_at), month(snapshot_at) | source_protocol, observation_kind, snapshot_at, source_row_key |
| `ref.market` | reference | 15 | 3 | — | market_key |
| `ref.source_protocol` | reference | 18 | 0 | — | protocol_id |
| `ref.trading_day` | calendar | 12 | 2,175 | — | market_key, trade_date |
| `ref.trading_session` | calendar | 15 | 4,350 | — | market_key, session_date, session_set, session_no |
| `web.lhb_hot_money_brokerage` | fact | 10 | 0 | year(trade_date), month(trade_date) | source_protocol, query_key, source_table_index, source_row_index |
| `web.lhb_hot_money_profile` | fact | 8 | 0 | year(trade_date), month(trade_date) | source_protocol, query_key |
| `web.lhb_stock_summary` | fact | 20 | 0 | year(trade_date), month(trade_date) | source_protocol, query_key, source_table_index, source_row_index |
| `web.lhb_trade` | fact | 21 | 0 | year(trade_date), month(trade_date) | source_protocol, query_key, source_table_index, source_row_index |
| `web.mrfp_base_row` | fact | 8 | 0 | year(trade_date), month(trade_date) | trade_date, base_kind, source_row_index |
| `web.mrfp_chart_row` | fact | 8 | 0 | year(trade_date), month(trade_date) | trade_date, chart_kind, source_row_index |
| `web.mrfp_jrpm_stats` | fact | 41 | 0 | year(trade_date), month(trade_date) | trade_date |
| `web.mrfp_jrpm_timeseries` | fact | 21 | 0 | year(trade_date), month(trade_date) | trade_date, source_row_index |
| `web.mrfp_latest_rq` | fact | 7 | 0 | year(observed_at), month(observed_at) | source_protocol, request_key, observed_at |
| `web.mrfp_rdgl_row` | fact | 8 | 0 | year(trade_date), month(trade_date) | trade_date, source_row_index |
| `web.mrfp_ztfx_snapshot` | fact | 6 | 0 | year(trade_date), month(trade_date) | trade_date |
| `web.mrfp_ztfx_stock` | fact | 11 | 0 | year(trade_date), month(trade_date) | trade_date, source_row_index |
| `web.topic_detail` | fact | 13 | 0 | — | source_protocol, request_key, observed_at, source_row_index |
| `web.topic_listing` | fact | 28 | 0 | — | source_protocol, list_kind, request_key, observed_at, source_row_index |
| `web.topic_quote_batch` | fact | 13 | 0 | — | source_protocol, request_key, observed_at |
| `web.tql_raw_response` | raw | 8 | 0 | — | source_protocol, request_key, observed_at |

> `schema/warehouse_tables.csv` 的 `status` 只区分旧版 landed/empty，不代表当前实际行数；本文档使用实时元数据计数。

## 2. Canonical 仓库：逐表字段定义

可空列来自 `_schema` 的实际 Parquet schema；逻辑主键来自 `warehouse_tables.csv`，Parquet 本身不强制主键约束。

### fund · 公司财务/公司行动

#### `fund.company_finance`

公司财务/股本概况（quotation.Finance 145B、37 个返回字段）：38 字段中 num 丢弃，其余按源语义规范列；31 个 float 单位全部标注 UNKNOWN、不换算；province/industry 保留 raw。

- 主键：`instrument_id, updated_date_raw, source_protocol`
- 分区：—
- 现有行数：5,587

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID：CN.{SZ\|SH\|BJ}.{market.value 映射}.{code}（由请求 market+code 及响应 market+code 解析）。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 市场键 CN.SZ/CN.SH/CN.BJ（响应 market 经 MARKET 枚举校验）。 |  |
| 3 | `code` | `VARCHAR` | YES | 响应 code 字符串（UTF-8 解码，6 位；与请求一致时作为 instrument_id 的 code 部分）。 |  |
| 4 | `updated_date` | `DATE` | YES | 源 updated_date 是财务报告期/最新报告披露日（000001 raw 20261024 对应 2026 三季报，F10 大事提醒 10-24 业绩披露）；**不是** F10 页面顶部“更新日期 2026-12-18”（另一口径），不要混用。 |  |
| 5 | `updated_date_raw` | `INTEGER` | YES | 源 updated_date 原值（YYYYMMDD int，未做合法性校验；0/非法值原样保留）；参与主键（源字段必返回 int）。 |  |
| 6 | `ipo_date` | `DATE` | YES | 上市日（源 ipo_date YYYYMMDD；合法时转 DATE，否则 NULL 并保留 raw）。 |  |
| 7 | `ipo_date_raw` | `INTEGER` | YES | 源 ipo_date 原值（YYYYMMDD int）。 |  |
| 8 | `province_raw` | `INTEGER` | YES | 源 province 地区代码；实测样本：18→深圳（000001/000002/000006/000007）、7→北京（000008）、16→上海（600000）、29→贵州（600519）、20→福建（300750）；完整码表仍待补。 |  |
| 9 | `industry_raw` | `INTEGER` | YES | 源 industry 原始码（TDX 粗行业）；实测样本：1→银行（000001/600000）、11→房地产（000002/000006）、37→白酒（600519）、43→电池（300750/000009）、8→轨交设备（000008）、10→商业物业经营（000007）；完整码表仍待补，不映射 ref.industry。 |  |
| 10 | `circulating_shares` | `DOUBLE` | YES | 流通股本（唯一有消费方：StandardClient 按“万股”使用，未证实）（源字段 liutongguben，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | SHARE_10K；源字段名 liutongguben；unit=UNKNOWN（仅 liutongguben 有“万股”用法线索，未证实）。；F10 对账确认（doc/ui_groundtruth） |
| 11 | `total_shares_raw` | `DOUBLE` | YES | 总股本（源 float raw，unit=UNKNOWN；避免与 md.quote_snapshot.total_shares 规范股数混用）（源字段 zongguben，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | SHARE_10K；源字段名 zongguben；unit=UNKNOWN（仅 zongguben 有“万股”用法线索，未证实）。；F10 对账确认（doc/ui_groundtruth） |
| 12 | `state_owned_shares` | `DOUBLE` | YES | 国家股（源字段 guojiagu，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。｜单位审计：源 guojiagu 实测不是国家股/股本：银行全 1966、白酒全 1215、石油 1107、煤炭 1106 → 行业/分类码样值（NOT_SHARES）；保持 UNKNOWN/raw，勿当万股。 | UNKNOWN；源字段名 guojiagu；unit=UNKNOWN（仅 guojiagu 有“万股”用法线索，未证实）。；F10 对账未证实：这些历史股本字段的数值与当前股本/F10不吻合（如 000002 FaQiRenFaRenGu 为负、000001/600000 的 guojiagu 均 1966.0），不要套用“万股”换算；保持 UNKNOWN 仅存 raw |
| 13 | `promoter_legal_person_shares` | `DOUBLE` | YES | 发起人法人股（源字段 FaQiRenFaRenGu，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。｜单位审计：量级像股但有负值（000002 −28,015,836）、无可靠当前口径；保持 UNKNOWN/raw。 | UNKNOWN；源字段名 FaQiRenFaRenGu；unit=UNKNOWN（仅 FaQiRenFaRenGu 有“万股”用法线索，未证实）。；F10 对账未证实：这些历史股本字段的数值与当前股本/F10不吻合（如 000002 FaQiRenFaRenGu 为负、000001/600000 的 guojiagu 均 1966.0），不要套用“万股”换算；保持 UNKNOWN 仅存 raw |
| 14 | `legal_person_shares` | `DOUBLE` | YES | 法人股（源字段 FaRenGu，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。｜单位审计：量级像股但无可靠口径，不能与 HGu 混用；保持 UNKNOWN/raw。 | UNKNOWN；源字段名 FaRenGu；unit=UNKNOWN（仅 FaRenGu 有“万股”用法线索，未证实）。；F10 对账未证实：这些历史股本字段的数值与当前股本/F10不吻合（如 000002 FaQiRenFaRenGu 为负、000001/600000 的 guojiagu 均 1966.0），不要套用“万股”换算；保持 UNKNOWN 仅存 raw |
| 15 | `b_share_shares` | `DOUBLE` | YES | B 股（源字段 BGu，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。｜单位审计 2026-12-20：实测为万股（BGu 000725=56,397.02 ↔ B股56,397万股；HGu 600036=459,090.12 ↔ 45.91亿H股、601318=744,757.6875 ↔ 74.48亿、000002=220,651.3 ↔ 22.07亿）→ SHARE_10K（high）。 | SHARE_10K；源字段名 BGu；unit=UNKNOWN（仅 BGu 有“万股”用法线索，未证实）。；F10 对账未证实：这些历史股本字段的数值与当前股本/F10不吻合（如 000002 FaQiRenFaRenGu 为负、000001/600000 的 guojiagu 均 1966.0），不要套用“万股”换算；保持 UNKNOWN 仅存 raw |
| 16 | `h_share_shares` | `DOUBLE` | YES | H 股（源字段 HGu，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。｜单位审计 2026-12-20：实测为万股（BGu 000725=56,397.02 ↔ B股56,397万股；HGu 600036=459,090.12 ↔ 45.91亿H股、601318=744,757.6875 ↔ 74.48亿、000002=220,651.3 ↔ 22.07亿）→ SHARE_10K（high）。 | SHARE_10K；源字段名 HGu；unit=UNKNOWN（仅 HGu 有“万股”用法线索，未证实）。；F10 对账未证实：这些历史股本字段的数值与当前股本/F10不吻合（如 000002 FaQiRenFaRenGu 为负、000001/600000 的 guojiagu 均 1966.0），不要套用“万股”换算；保持 UNKNOWN 仅存 raw |
| 17 | `earnings_per_share` | `DOUBLE` | YES | 每股收益（源字段 MeiGuShouYi，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_PER_SHARE；源字段名 MeiGuShouYi；unit=UNKNOWN（仅 MeiGuShouYi 有“万股”用法线索，未证实）。；F10 对账确认（doc/ui_groundtruth） |
| 18 | `total_assets` | `DOUBLE` | YES | 资产总计（源字段 ZiChanZongJi，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 ZiChanZongJi；unit=UNKNOWN（仅 ZiChanZongJi 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 19 | `total_current_assets` | `DOUBLE` | YES | 流动资产总计（源字段 LiuDongZiChanZongJi，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 LiuDongZiChanZongJi；unit=UNKNOWN（仅 LiuDongZiChanZongJi 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 20 | `fixed_assets_amount` | `DOUBLE` | YES | 固定资产金额（源字段 GuDingZiChanJinE，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 GuDingZiChanJinE；unit=UNKNOWN（仅 GuDingZiChanJinE 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 21 | `intangible_assets` | `DOUBLE` | YES | 无形资产（源字段 WuXingZiChan，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 WuXingZiChan；unit=UNKNOWN（仅 WuXingZiChan 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 22 | `shareholder_count` | `DOUBLE` | YES | 股东人数（源字段 GuDongRenShu，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | COUNT；源字段名 GuDongRenShu；unit=UNKNOWN（仅 GuDongRenShu 有“万股”用法线索，未证实）。；F10 对账确认（doc/ui_groundtruth） |
| 23 | `total_current_liabilities` | `DOUBLE` | YES | 流动负债合计（源字段 LiuDongFuZhaiHeJi，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 LiuDongFuZhaiHeJi；unit=UNKNOWN（仅 LiuDongFuZhaiHeJi 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 24 | `long_term_liabilities` | `DOUBLE` | YES | 长期负债（源字段 changqifuzhai，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 changqifuzhai；unit=UNKNOWN（仅 changqifuzhai 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 25 | `capital_reserve` | `DOUBLE` | YES | 资本公积金（源字段 ZiBenGongJiJin，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 ZiBenGongJiJin；unit=UNKNOWN（仅 ZiBenGongJiJin 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 26 | `equity_attributable_to_parent` | `DOUBLE` | YES | 归母权益合计（源字段 GuiMuQuanYiHeJi，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 GuiMuQuanYiHeJi；unit=UNKNOWN（仅 GuiMuQuanYiHeJi 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 27 | `total_operating_revenue` | `DOUBLE` | YES | 营业总收入（源字段 YinYeZongShouRu，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 YinYeZongShouRu；unit=UNKNOWN（仅 YinYeZongShouRu 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 28 | `operating_cost` | `DOUBLE` | YES | 营业成本（源字段 YinYeChengBen，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 YinYeChengBen；unit=UNKNOWN（仅 YinYeChengBen 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 29 | `accounts_receivable` | `DOUBLE` | YES | 应收账款（源字段 YingShouZhangKuan，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 YingShouZhangKuan；unit=UNKNOWN（仅 YingShouZhangKuan 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 30 | `operating_profit` | `DOUBLE` | YES | 营业利润（源字段 YinYeLiRun，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 YinYeLiRun；unit=UNKNOWN（仅 YinYeLiRun 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 31 | `investment_income` | `DOUBLE` | YES | 投资收益（源字段 TouZiShouYi，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 TouZiShouYi；unit=UNKNOWN（仅 TouZiShouYi 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 32 | `net_operating_cash_flow` | `DOUBLE` | YES | 经营现金净流量金额（源字段 JingYinXianJinLiuJinE，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 JingYinXianJinLiuJinE；unit=UNKNOWN（仅 JingYinXianJinLiuJinE 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 33 | `total_cash_flow` | `DOUBLE` | YES | 总现金流（语义/口径未证实）（源字段 zongxianjinliu，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 zongxianjinliu；unit=UNKNOWN（仅 zongxianjinliu 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 34 | `inventory` | `DOUBLE` | YES | 存货（源字段 CunHuo，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 CunHuo；unit=UNKNOWN（仅 CunHuo 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 35 | `total_profit` | `DOUBLE` | YES | 利润总额（源字段 LiRunZongE，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 LiRunZongE；unit=UNKNOWN（仅 LiRunZongE 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 36 | `net_profit_after_tax` | `DOUBLE` | YES | 税后利润（源字段 ShuiHouLiRun，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 ShuiHouLiRun；unit=UNKNOWN（仅 ShuiHouLiRun 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 37 | `net_profit_attributable_to_parent` | `DOUBLE` | YES | 归母净利润（源字段 GuiMuJinLiRun，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 GuiMuJinLiRun；unit=UNKNOWN（仅 GuiMuJinLiRun 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 38 | `undistributed_profit` | `DOUBLE` | YES | 未分配利润（源字段 WeiFenLiRun，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_THOUSAND；源字段名 WeiFenLiRun；unit=UNKNOWN（仅 WeiFenLiRun 有“万股”用法线索，未证实）。；F10 对账确认：金额原始值单位=千元（×1000=元），不是万元；doc/ui_groundtruth |
| 39 | `net_assets_per_share` | `DOUBLE` | YES | 每股净资产（源字段 MeiGuJinZiChan，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。 | CNY_PER_SHARE；源字段名 MeiGuJinZiChan；unit=UNKNOWN（仅 MeiGuJinZiChan 有“万股”用法线索，未证实）。；F10 对账确认（doc/ui_groundtruth） |
| 40 | `reserved_2` | `DOUBLE` | YES | 保留字段，语义未知（源字段 baoliu2，Finance 31 个 float 之一；单位/口径未知，保留源值不做换算）。｜单位审计：baoliu2 样本恒 9.0，像哨兵/版本号，无物理单位；保持 UNKNOWN/raw。 | UNKNOWN；源字段名 baoliu2；unit=UNKNOWN（仅 baoliu2 有“万股”用法线索，未证实）。 |
| 41 | `snapshot_at` | `TIMESTAMP` | YES | 抓取批次逻辑时刻（UTC）。 |  |
| 42 | `observed_at` | `TIMESTAMP` | YES | 实际抓取时刻（UTC）。 |  |
| 43 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 44 | `source_protocol` | `VARCHAR` | YES | 来源协议：quotation.Finance。 |  |
| 45 | `raw_payload_sha256` | `VARCHAR` | YES | 可选：原始 145B 响应的 sha256（便于审计保留值）；未采集原始帧时为 NULL。 |  |
| 46 | `notes` | `VARCHAR` | YES | 备注（如字段单位线索、异常值）。 |  |
| 47 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `fund.corporate_action`

除权除息/股本变动事项（quotation.XDXR）：category 分支映射到 11 个规范数值列；未适用列 NULL；unknown/未用字段进 extra。所有数值单位未知（unit=UNKNOWN），不做“每 10 股/每股”换算假设。

- 主键：`instrument_id, ex_date, action_category, source_protocol, action_seq`
- 分区：`ex_year`
- 现有行数：188,519

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID：CN.{SZ\|SH\|BJ}.{record.market 映射}.{code}（记录内 market+code 优先；与请求不一致写冲突）。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 市场键（记录 market 经 MARKET 枚举校验；非 0/1/2 → ValueError 中断）。 |  |
| 3 | `code_raw` | `VARCHAR` | YES | 记录 code 原样（6B，bytes→ASCII 字符串；parser 返回 bytes，本表转字符串保存，保留前导零）。 |  |
| 4 | `ex_date` | `DATE` | YES | 除权除息/事项生效日：源 date（YYYYMMDD int）→ DATE；parser 的 to_datetime 固定 15:00，本表只取日期部分（不是事件时刻）。；F10 对账：category=1 时 date=除权除息日（2026-09-24 raw 2.49 ↔ 除权除息日 2026-09-24）。 |  |
| 5 | `action_category` | `SMALLINT` | YES | 源 category（B）原始整数：1=除权除息；2..10=送配股上市/非流通股上市/未知股本变动/股本变化/增发新股/股份回购/增发新股上市/转配股上市/可转债上市；11=扩缩股；12=非流通股缩股；13=送认购权证；14=送认沽权证；其它=未知。 |  |
| 6 | `action_name` | `VARCHAR` | YES | category 的规范中文名（XDXR_CATEGORY_MAPPING：1 除权除息、2 送配股上市、3 非流通股上市、4 未知股本变动、5 股本变化、6 增发新股、7 股份回购、8 增发新股上市、9 转配股上市、10 可转债上市、11 扩缩股、12 非流通股缩股、13 送认购权证、14 送认沽权证）；未知 category 为 NULL（源 `name` 为 int，保留在 extra.category_name_raw）。 |  |
| 7 | `action_seq` | `SMALLINT` | YES | 响应内记录序号（0-based，i=0..count-1）；用于同标的同日同 category 多条记录的去重。 |  |
| 8 | `cash_dividend` | `DOUBLE` | YES | category==1：每 10 股税前现金分红（元/10股，税前）。UI 对账：2026-09-24 记录 raw 2.49 ↔ F10 分红融资“2026中报 每10股派2.49元(含税)”；2025-06-12 raw 3.62 ↔ 2024年报每10股派3.62元。不是每股股息。 | CNY_PER_10_SHARES_PRETAX；仅 category=1 非空。 |
| 9 | `rights_issue_price` | `DOUBLE` | YES | category==1：源 f2→peigujia（配股价）。单位/口径未知。｜单位审计 2026-12-20：配股价元/股：000001 2000-11-06 raw 8.0 ↔ 10配3、配股价8.00元/股（high） | CNY_PER_SHARE；仅 category=1 非空。；推断为配股价元/股，F10 对账未覆盖（无近期配股） |
| 10 | `bonus_shares` | `DOUBLE` | YES | category==1：源 f3→songzhuangu（送转股）。单位/口径未知。｜单位审计 2026-12-20：每10股送转股数：000001 1993-05-24 raw 8.5 ↔ 10转5+送3.5=8.5股/10股（high）；raw口径为每10股，不换算每股 | SHARE_PER_10_SHARES；仅 category=1 非空。；按命名疑为每10股送转/配股数，F10 对账未覆盖，保持 UNKNOWN |
| 11 | `rights_issue_quantity` | `DOUBLE` | YES | category==1：源 f4→peigu（配股）。单位/口径未知。｜单位审计 2026-12-20：每10股配股数：000001 2000-11-06 raw 3.0 ↔ 10配3股（high） | SHARE_PER_10_SHARES；仅 category=1 非空。；按命名疑为每10股送转/配股数，F10 对账未覆盖，保持 UNKNOWN |
| 12 | `share_consolidation` | `DOUBLE` | YES | category in (11,12)：源 f3→suogu（扩缩股/缩股）。单位/口径未知。｜单位审计：15只/1,071条XDXR无category 11/12样本；保持 UNKNOWN。 | UNKNOWN；仅 category ∈ {11,12} 非空；f1/f2/f4 为未用字段。 |
| 13 | `warrant_exercise_price` | `DOUBLE` | YES | category in (13,14)：源 f1→xingquanjia（行权价）。单位/口径未知。｜单位审计 2026-12-20：权证行权价元/股：招行5.65/五粮液7.96/茅台30.30/万科3.73 ↔ 公告一致（high） | CNY_PER_SHARE；仅 category ∈ {13,14} 非空；f2/f4 为未用字段。 |
| 14 | `warrant_quantity` | `DOUBLE` | YES | category in (13,14)：源 f3→fenshu（权证份数/比例）。单位/口径未知。｜单位审计 2026-12-20：每10股权证份数：招行6.0/五粮液4.1/茅台16.0/万科8.0 ↔ 每10股派6/4.1/16/8份（high） | WARRANT_PER_10_SHARES；仅 category ∈ {13,14} 非空；f2/f4 为未用字段。 |
| 15 | `shares_circulating_before` | `DOUBLE` | YES | 其它 category（含 2..10、15..255、0 等）：源 f1→panqianliutong（盘前流通股本）。单位/口径未知。 | SHARE_10K；category ∉ {1,11,12,13,14} 时非空。；UI/F10 对账确认单位=万股：2026-06-30 raw panhouliutong=1,940,568.5 ↔ F10 实际流通A股 194.06亿股/股本变动 194.06亿；houzongguben=1,940,591.875 ↔ 总股本 194.06亿。 |
| 16 | `shares_total_before` | `DOUBLE` | YES | 其它 category：源 f2→qianzongguben（前总股本）。单位/口径未知。 | SHARE_10K；；UI/F10 对账确认单位=万股：2026-06-30 raw panhouliutong=1,940,568.5 ↔ F10 实际流通A股 194.06亿股/股本变动 194.06亿；houzongguben=1,940,591.875 ↔ 总股本 194.06亿。 |
| 17 | `shares_circulating_after` | `DOUBLE` | YES | 其它 category：源 f3→panhouliutong（盘后流通股本）。单位/口径未知。 | SHARE_10K；；UI/F10 对账确认单位=万股：2026-06-30 raw panhouliutong=1,940,568.5 ↔ F10 实际流通A股 194.06亿股/股本变动 194.06亿；houzongguben=1,940,591.875 ↔ 总股本 194.06亿。 |
| 18 | `shares_total_after` | `DOUBLE` | YES | 其它 category：源 f4→houzongguben（后总股本）。单位/口径未知。 | SHARE_10K；；UI/F10 对账确认单位=万股：2026-06-30 raw panhouliutong=1,940,568.5 ↔ F10 实际流通A股 194.06亿股/股本变动 194.06亿；houzongguben=1,940,591.875 ↔ 总股本 194.06亿。 |
| 19 | `extra` | `JSON` | YES | 源记录未用/未知字段原样：{f1,f2,f3,f4}（原始 4 个 float；11/12 分支的 f1/f2/f4、13/14 分支的 f2/f4 被 parser 丢弃，需 parser 保留原始 16B 才能写全，否则仅记录可得值并标 dropped_by_parser）、category_name_raw（源 name，未知 category 为 int）、date_raw、unknown_1b_dropped:true。 |  |
| 20 | `snapshot_at` | `TIMESTAMP` | YES | 抓取批次逻辑时刻（UTC）。 |  |
| 21 | `observed_at` | `TIMESTAMP` | YES | 实际抓取时刻（UTC）。 |  |
| 22 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 23 | `source_protocol` | `VARCHAR` | YES | 来源协议：quotation.XDXR。 |  |
| 24 | `notes` | `VARCHAR` | YES | 备注（分支、parser 限制等）。 |  |
| 25 | `ex_year` | `BIGINT` | YES | 当前 Parquet 导出附加的分区列：由 ex_date 取年份派生（仅用于分区，不改变 canonical 表定义）。 | derived partition column; Parquet only |

#### `fund.f10_category`

F10 目录/元数据（quotation.Category）：栏目名、文件名、start/length 与文件名编码缺陷标记。与 fund.f10_section 拆分，避免把 category 元数据重复写进每行正文。

- 主键：`instrument_id, category_seq, source_protocol`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID：CN.{SZ\|SH\|BJ}.{code}（请求 market+code）。 |  |
| 2 | `category_seq` | `SMALLINT` | YES | Category 响应内目录项序号（0-based，i=0..count-1）；同一 instrument 内稳定。 |  |
| 3 | `market_key` | `VARCHAR` | YES | 市场键 CN.SZ/CN.SH/CN.BJ。 |  |
| 4 | `category_name` | `VARCHAR` | YES | F10 栏目名（64B，首 NUL 截断后 GBK 解码；解码失败 → 字面量 'unknown str'，不可与真实名称区分）。 |  |
| 5 | `filename` | `VARCHAR` | YES | 栏目文件名（80B，首 NUL 截断后 GBK 解码；解码失败 → 'unknown str'）。 |  |
| 6 | `start_offset` | `BIGINT` | YES | 源 start（I，uint32）：Content 请求的起始偏移；单位/语义未知（按字节推断），保留原值。 |  |
| 7 | `declared_length` | `BIGINT` | YES | 源 length（I，uint32）：Content 请求的声明长度；单位/语义未知（按字节推断），保留原值。 |  |
| 8 | `name_decode_fallback` | `BOOLEAN` | YES | category_name 是否因 GBK 解码失败退化为 'unknown str'（源原始字节不可恢复）。 |  |
| 9 | `filename_decode_fallback` | `BOOLEAN` | YES | filename 是否因 GBK 解码失败退化为 'unknown str'。 |  |
| 10 | `filename_wire_encoding` | `VARCHAR` | YES | Category 侧文件名编码：GBK（解码自 80B GBK 字节）。 |  |
| 11 | `content_request_encoding` | `VARCHAR` | YES | Content 请求侧文件名编码：UTF-8（源码对 str 统一 encode('utf-8')；与 Category 的 GBK 解码不对称 → 非 ASCII 文件名可能被改写/截断，QM-05）。 | 协议缺陷记录；ASCII 文件名不受影响。 |
| 12 | `filename_roundtrip_risk` | `BOOLEAN` | YES | 是否存在文件名跨层编码风险：filename 含非 ASCII（或解码 fallback）→ true；需 ops.ingest_conflict('F10_FILENAME_ENCODING') 记录，Content 请求可能命不中服务器文件。 |  |
| 13 | `snapshot_at` | `TIMESTAMP` | YES | 抓取批次逻辑时刻（UTC）。 |  |
| 14 | `observed_at` | `TIMESTAMP` | YES | 实际抓取时刻（UTC）。 |  |
| 15 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 16 | `source_protocol` | `VARCHAR` | YES | 来源协议：quotation.Category（导出名 CompanyCategory）。 |  |
| 17 | `notes` | `VARCHAR` | YES | 备注。 |  |
| 18 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `fund.f10_section`

F10 正文（quotation.Content）：栏目文件名的编码 bug、元数据放 fund.f10_category；本表只存正文与响应级字段，不重复 category_name/filename/start/length。

- 主键：`instrument_id, category_seq, part_seq, source_protocol`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID（Content 请求的 market+code）。 |  |
| 2 | `category_seq` | `SMALLINT` | YES | 对应 fund.f10_category.category_seq（0-based）；由 filename+start+length 与目录项匹配确定。Content 必须与 Category 成对入库；无法匹配时先入 ops.raw_payload，不硬造序号。 |  |
| 3 | `part_seq` | `SMALLINT` | YES | 同一目录项的第几次 Content 调用（0-based；get_company_info 通常一次，分片/补抓时递增）。 |  |
| 4 | `source_protocol` | `VARCHAR` | YES | 来源协议：quotation.Content（导出名 CompanyContent）。 |  |
| 5 | `content` | `VARCHAR` | YES | F10 正文文本：data[12:12+response_length] 按 GBK errors='ignore' 解码、仅 rstrip 尾部 NUL；中间 NUL 保留。坏 GBK 字节被静默丢弃（不可恢复）。 |  |
| 6 | `content_chars` | `INTEGER` | YES | 正文解码后字符数（char_length(content)，便于审计短读/截断）。 |  |
| 7 | `content_sha256` | `VARCHAR` | YES | content 的 UTF-8 字节 sha256（解码后文本指纹；非原始字节哈希）。 |  |
| 8 | `response_length_raw` | `INTEGER` | YES | 响应 12B 头中的 length（H，16 位，声明正文长度）；与请求 length（32 位）可能不一致（QM-06）。 |  |
| 9 | `market_raw` | `VARCHAR` | YES | 响应 market 原样 int（parser 未转 MARKET，通常 0/1/2）；以字符串原值保存（如 '0'），不映射 ref.market。 |  |
| 10 | `code_raw` | `VARCHAR` | YES | 响应 code 原样 6B（parser 返回 bytes；本表按 ASCII 解码为字符串保存，保留前导零）。 |  |
| 11 | `market_or_raw` | `SMALLINT` | YES | 响应 marketOR（H）原值；语义未知，保留 raw。 |  |
| 12 | `is_short_read` | `BOOLEAN` | YES | 是否短读：len(data) < 12+response_length（parser 静默返回短 content，不报错；QM-07）；无法取得原始帧长度时 NULL（不可判定）。 |  |
| 13 | `has_unread_tail` | `BOOLEAN` | YES | 是否存在未读尾部：len(data) > 12+response_length（尾部被丢弃）；无法取得原始帧长度时 NULL（不可判定）。 |  |
| 14 | `gbk_errors_policy` | `VARCHAR` | YES | GBK 解码错误策略：IGNORE（parser 固定 errors='ignore'；坏字节被丢弃，无法从结果恢复）。 |  |
| 15 | `raw_payload_sha256` | `VARCHAR` | YES | 可选：原始响应帧 sha256（审计用；未采集时为 NULL）。 |  |
| 16 | `snapshot_at` | `TIMESTAMP` | YES | 抓取批次逻辑时刻（UTC）。 |  |
| 17 | `observed_at` | `TIMESTAMP` | YES | 实际抓取时刻（UTC）。 |  |
| 18 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 19 | `notes` | `VARCHAR` | YES | 备注（短读/尾字节/编码丢弃等）。 |  |
| 20 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

### md · 行情事实/时间序列

#### `md.auction_tick`

集合竞价逐笔（标准 Auction 0x056A 与 MAC Auction 0x123D）：时点、竞价价、匹配量、未匹配量。时间编码/价格缩放/量单位多处未确认→quality 标记，标准默认不进正常视图。

- 主键：`instrument_id, trade_date, source_protocol, batch_id, row_ordinal`
- 分区：`year(trade_date), month(trade_date), trade_date`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场（MAC is_ex 上下文；标准 MARKET）。 |  |
| 3 | `trade_date` | `DATE` | YES | 交易日：两协议都无日期→抓取日；集合竞价时段（09:15–09:25）用当日。 |  |
| 4 | `event_at` | `TIMESTAMP` | YES | 竞价逐笔时点：trade_date + 源时间。标准=time(time_raw//60, time_raw%60, second)（假设 time_raw 为自 0 点分钟数，QC-20 未验证）；MAC=time_sec 秒。 |  |
| 5 | `event_time_raw` | `INTEGER` | YES | 源时间原值：标准 time_raw（H，分钟数或 HHMM 未定）；MAC time_sec（I，秒）。｜单位审计：标准 time_raw 555–899 = 自 0 点分钟数（555=09:15，不是 HHMM）；MAC=自 0 点秒（33,300=09:15）→ 保持 UNKNOWN，time_basis 标 MINUTES_SINCE_MIDNIGHT / SECONDS_SINCE_MIDNIGHT。 | UNKNOWN |
| 6 | `time_basis` | `VARCHAR` | YES | event_time_raw 的行级时间基准：MINUTES_SINCE_MIDNIGHT（quotation.Auction；09:15=555，14:59:51=899）/ SECONDS_SINCE_MIDNIGHT（mac.Auction；09:15=33,300，09:24:57=33,897）/ UNKNOWN。规范时间用 event_at。 |  |
| 7 | `row_ordinal` | `INTEGER` | YES | 本批响应内 0-based 行序（PK 成分）。；跨页为整批全局 0-based 连续序（不按页重置），同一响应重放同值；与 batch_id 共同构成响应级幂等键。 |  |
| 8 | `price` | `DECIMAL(20,6)` | YES | 竞价价：标准 <f 原值（客户端不缩放）；MAC <f 原值（主货币）。标准竞价价量纲是否主货币未实测，quality=UNVERIFIED。 | MAIN_CURRENCY |
| 9 | `matched_volume` | `BIGINT` | YES | 匹配量（标准 matched <I；MAC matched <I）；单位未确认（手/股未定）。｜单位审计：收盘 matched 312,873 ↔ 末分钟 329,212 手；MAC 开盘 60 条逐条同标准 → 手（high） | LOT |
| 10 | `unmatched_volume` | `BIGINT` | YES | 未匹配量（标准 <i 有符号；MAC <i 有符号）；负值可能表示方向，单位未确认。｜单位审计：与 matched 同数量级/同协议对；0x14 v3=unmatched 绝对值 → 手（带符号，high） | LOT |
| 11 | `source_protocol` | `VARCHAR` | YES | 来源协议 id。 |  |
| 12 | `batch_id` | `VARCHAR` | YES | 观测批次 ID（含请求 start/count/日期上下文）。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 13 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 14 | `quality` | `VARCHAR` | YES | UNVERIFIED（标准时间/价单位未证）\|PARTIAL（MAC 量单位未定）；标准整行 quality=UNVERIFIED。 |  |
| 15 | `extra` | `JSON` | YES | 未建模/未确认字段：标准每条 u(1B) 被解析器丢弃；请求常量 0/3/0；MAC 请求 start/count、响应 count 不返回；可在 extra 存批次 count/请求参数（若需要）。 |  |

#### `md.bar`

统一 K 线规范表：标准 K_Line（及 K_Line_Offset 修复后）、ex K_Line/K_Line2、MAC SymbolBar 全部汇入同一个结构。物理只存 base 频率 5m/1d；周/月/季/年和 10m/15m/30m/60m 由视图派生；1m 只能由 md.intraday_minute 派生（close-only）。

- 主键：`instrument_id, freq, bar_time, adjust_type`
- 分区：`year(trade_date)`
- 现有行数：3,899,555

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID（上下文解析；MAC is_ex→EX，否则 CN）。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场：CN.SZ/CN.SH/CN.BJ/EX.*。 |  |
| 3 | `trade_date` | `DATE` | YES | 交易所当地交易日；夜盘/凌晨（hour 0..5 的分钟 bar 按 combine_to_datetime +1 天）归到下一交易日。 |  |
| 4 | `bar_time` | `TIMESTAMP` | YES | bar 区间结束时刻（交易所当地墙钟）；1d bar_time = trade_date 00:00:00（仅作键）；5m bar_time 为 5 分钟桶终点（如 09:35:00）。 |  |
| 5 | `freq` | `VARCHAR` | YES | 频率。物理 md.bar 只允许 '5m'\|'1d'；派生视图给出 '1m'（由 intraday_minute，CLOSE_ONLY）、'10m'\|'15m'\|'30m'\|'60m'（由 5m）、'1w'\|'1mo'\|'1q'\|'1y'（由 1d）。源请求其它周期不落本表。 |  |
| 6 | `adjust_type` | `VARCHAR` | YES | 复权口径：'none'\|'qfq'\|'hfq'（进自然键；不同 adjust 绝不相混聚合）。标准 K_Line 请求 ADJUST.NONE/QFQ/HFQ；MAC SymbolBar fq=0/1/2；ex K_Line 无复权入参→按 'none'（源默认不复权，待确认）；派生视图不跨 adjust。 |  |
| 7 | `open` | `DECIMAL(20,6)` | YES | 开价（主货币）。标准 K_Line raw÷1000（A 股实测 11880→11.88，不是 ÷10^decimal_point）；ex/MAC 源 float 原值；1m 视图=NULL（不可恢复）。 | MAIN_CURRENCY |
| 8 | `high` | `DECIMAL(20,6)` | YES | 高价；同 open 换算；1m 视图=NULL。 | MAIN_CURRENCY |
| 9 | `low` | `DECIMAL(20,6)` | YES | 低价；同 open 换算；1m 视图=NULL。 | MAIN_CURRENCY |
| 10 | `close` | `DECIMAL(20,6)` | YES | 收价；同 open 换算；1m 视图=last_price（CLOSE_ONLY）。 | MAIN_CURRENCY |
| 11 | `pre_close` | `DECIMAL(20,6)` | YES | 昨收。当前 3,899,555 行全部由同日 md.intraday_minute_meta.pre_close 回填（HistoryOrders 响应头上游原值，非相邻 bar close 推算）；上游未给出该字段的历史源仍可为 NULL。禁止用相邻 bar close 代替（除权会错）。 | MAIN_CURRENCY |
| 12 | `volume` | `BIGINT` | YES | 成交量（规范量单位）：标准 K_Line raw 已是股（实测 114,326,264 与 MAC bar 同值，不×100）；ex K_Line raw（源单位，按 volume_unit）；MAC SymbolBar vol 为股（A 股实测 144,276,736）；MAC EX 未校准→quality=UNVERIFIED。 | VOLUME_UNIT |
| 13 | `amount` | `DECIMAL(24,4)` | YES | 成交额（主货币）：标准 K_Line amount <f 原值；ex amount <f；MAC amount <f；源 float32→DECIMAL 保留源值。 | MAIN_CURRENCY |
| 14 | `turnover_pct` | `DOUBLE` | YES | 换手率（百分点）。MAC SymbolBar 单根无 wire turnover，由 canonical volume/float_shares 重算：volume/float_shares×100（不取 MacMixin 的 round(...,2) 值，避免二次舍入；与实测 0.59/0.71/0.74 一致）；标准 client 的 bar.turnover（vol/float_shares×100，疑 100×）不得入库；标准/ex 若无 float_shares→NULL。 | PCT |
| 15 | `float_shares` | `BIGINT` | YES | 流通股本（股）：MAC SymbolBar 每根 float_shares 源为万股×10000（实测 1,940,568.5→19,405,685,000）；MAC EX 未校准；标准/ex K_Line 不提供→NULL。 | SHARE |
| 16 | `up_count` | `INTEGER` | YES | 上涨家数（仅标准 K_Line 可选 `<HH` 尾部；QC-04 启发式易错位）→源修复/验证前默认 NULL；语义/是否可加未确认。 | COUNT |
| 17 | `down_count` | `INTEGER` | YES | 下跌家数（同上；仅标准 K_Line 可选尾部；默认 NULL）。 | COUNT |
| 18 | `bar_count` | `INTEGER` | YES | 构成该 bar 的 base bar 数：物理 base 行恒=1；派生聚合视图=sum(bar_count)（1w/1mo/…, 10m/60m/…）；1m-from-intraday 视图=落入该分钟的 intraday 点数。 | COUNT |
| 19 | `is_complete` | `BOOLEAN` | YES | 该 bar 区间是否已结束且数据完整：base 行按是否当前未收盘桶判定（当前交易日最后一根未走完→FALSE）；派生视图=bool_and(子 bar is_complete) 且桶按交易时段闭合；缺失交易日不猜造。 |  |
| 20 | `ohlc_quality` | `VARCHAR` | YES | OHLC 质量：物理 base='OHLC'（真实四价）；'PARTIAL'=部分价缺；'UNKNOWN'=存疑；1m-from-intraday 视图='CLOSE_ONLY'（open/high/low=NULL, close=last_price, avg_price/volume 保留）。 |  |
| 21 | `source_protocol` | `VARCHAR` | YES | 胜出来源协议 id（允许按业务键跨源合并；优先级/冲突记录在 ops.ingest_conflict）。 |  |
| 22 | `quality` | `VARCHAR` | YES | 行级质量：OK=已校准、可用；PARTIAL=部分列因源未提供/单位未定而为 NULL 或仅按注明口径填；SUSPECT=受已知源缺陷影响、不得当正常值用（默认视图排除）；UNVERIFIED=布局/缩放/语义未验证（默认视图排除，仅沙箱/校准用）。 |  |
| 23 | `extra` | `JSON` | YES | 未建模/未确认字段：源原始日期编码 date_num、原始整数价（标准 K_Line 未缩放 raw）、ex K_Line 丢弃的末 4B、SymbolBar 响应的 category_flag/tail 摘要指针等。不放已进 canonical 的字段。 |  |
| 24 | `year` | `BIGINT` | YES | Hive partition column derived from trade_date; added by storage v2 (not canonical). | derived partition column; Parquet only |

#### `md.board_quote_snapshot`

板块/主题层面的聚合报价快照（不是 instrument 报价）：ICFQS TopicBoardQuoteItem 的 avg/weighted change、成分/涨跌/涨跌停/领涨计数；mac.BoardList 的板块 price/rise_speed/pre_close + 代表股；SymbolBelongBoard 的 board 指标行；以及 BOARD 上下文 mac.SymbolQuotes 的 0x5D/5E/88/8B/0x16。与 md.quote_snapshot 严格分离。

- 主键：`board_id, trade_date, quote_at, source_protocol, batch_id, row_ordinal`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `board_id` | `VARCHAR` | YES | 规范板块/主题 ID：TDX.{board_code} / ICFQS.{setcode}.{code}（ref.board 主键）。 |  |
| 2 | `board_namespace` | `VARCHAR` | YES | 命名空间：'TDX'\|'ICFQS'\|'UNKNOWN'（由 board_id 前缀确定）。 |  |
| 3 | `board_code_raw` | `VARCHAR` | YES | 源板块代码原文（不丢前导零）。 |  |
| 4 | `board_name` | `VARCHAR` | YES | 源回显板块/主题名称（观测值；主数据以 ref.board.name 为准）。 |  |
| 5 | `board_type_raw` | `VARCHAR` | YES | 源板块类型原文（TDX BOARD_TYPE 数值、ICFQS setcode、SymbolBelongBoard 的 board_type 列）；统一存字符串，语义 raw。 |  |
| 6 | `trade_date` | `DATE` | YES | 交易日（web meta date 可解析时取之，否则抓取日）。 |  |
| 7 | `quote_at` | `TIMESTAMP` | YES | 行情时点（交易所当地墙钟）；源仅给日期/时间字符串时合并为 SOURCE；否则由 observed_at(UTC) 按 ref.market.timezone 换算为交易所当地墙钟（OBSERVED）。 |  |
| 8 | `quote_at_basis` | `VARCHAR` | YES | 'SOURCE'\|'OBSERVED'；OBSERVED 时 quote_at 由 observed_at（UTC）换算为交易所当地墙钟。 |  |
| 9 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 10 | `source_protocol` | `VARCHAR` | YES | 来源协议 id。 |  |
| 11 | `batch_id` | `VARCHAR` | YES | 确定性批次 ID（同 quote_snapshot 规则）。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 12 | `row_ordinal` | `INTEGER` | YES | 批内 0-based 行序。；跨页为整批全局 0-based 连续序（不按页重置），同一响应重放同值；与 batch_id 共同构成响应级幂等键。 |  |
| 13 | `quality` | `VARCHAR` | YES | 行级质量：OK=已校准、可用；PARTIAL=部分列因源未提供/单位未定而为 NULL 或仅按注明口径填；SUSPECT=受已知源缺陷影响、不得当正常值用（默认视图排除）；UNVERIFIED=布局/缩放/语义未验证（默认视图排除，仅沙箱/校准用）。 |  |
| 14 | `price` | `DECIMAL(20,6)` | YES | 板块价格/指数值：mac.BoardList item.price（float 原值）；SymbolBelongBoard close→float；ICFQS TopicBoardQuoteItem 无价→NULL。单位未单独标定。 | MAIN_CURRENCY |
| 15 | `pre_close` | `DECIMAL(20,6)` | YES | 板块昨收：BoardList item.pre_close；SymbolBelongBoard pre_close。 | MAIN_CURRENCY |
| 16 | `rise_speed` | `DOUBLE` | YES | 板块涨速：BoardList item.rise_speed（float 原值）、SymbolBelongBoard speed_pct（字符串→float）。源未注明缩放；是否百分点待标定。 | PCT；单位标 PCT 仅为候选；BoardList/SymbolBelongBoard 未实测，见 open_questions。 |
| 17 | `change_pct` | `DOUBLE` | YES | 板块涨跌幅（百分点，源直接给出时）：保留给一般板块行情；ICFQS TopicBoardQuoteItem 用 avg/weighted 两列。 | PCT |
| 18 | `avg_change_pct` | `DOUBLE` | YES | 平均涨跌幅（百分点）：web.hq.get_topic_quotes boards[].avg_change_pct（源已去 % 字符串；源 0/空→NULL 的 web 层静默丢弃需在 web 映射说明）。 | PCT |
| 19 | `weighted_change_pct` | `DOUBLE` | YES | 加权涨跌幅（百分点）：web.hq.get_topic_quotes boards[].weighted_change_pct。 | PCT |
| 20 | `board_strength` | `INTEGER` | YES | 板块强度（涨跌家数差）：MAC 0x16 BOARD_STRENGTH（BOARD 上下文）。 | COUNT |
| 21 | `member_count` | `INTEGER` | YES | 成分股/股票数：web TopicBoardQuoteItem.gpnum；BoardList 无；SymbolBelongBoard 无。 | COUNT |
| 22 | `up_count` | `INTEGER` | YES | 上涨家数：web TopicBoardQuoteItem.up_count；MAC 0x88（BOARD 上下文）。 | COUNT |
| 23 | `down_count` | `INTEGER` | YES | 下跌家数：web down_count；MAC 0x8B（BOARD 上下文）。 | COUNT |
| 24 | `flat_count` | `INTEGER` | YES | 平盘家数：web flat_count。 | COUNT |
| 25 | `limit_up_count` | `INTEGER` | YES | 涨停家数：web limit_up_count；MAC 0x5D（BOARD 上下文）；SymbolBelongBoard 涨停数。 | COUNT |
| 26 | `limit_down_count` | `INTEGER` | YES | 跌停家数：web limit_down_count；MAC 0x5E（BOARD 上下文）；SymbolBelongBoard 跌停数。 | COUNT |
| 27 | `leader_count` | `INTEGER` | YES | 领涨/领跌股数（源字段 leader_count）：web TopicBoardQuoteItem。 | COUNT |
| 28 | `leader_instrument_id` | `VARCHAR` | YES | 领涨/代表股规范 instrument_id：BoardList symbol_market+symbol_code→CN.{market}.{code}；SymbolBelongBoard 13 列 variant 的 symbol_market+symbol；web topic 的 stocks[] 不拆单列（见 extra）。 |  |
| 29 | `leader_name` | `VARCHAR` | YES | 领涨/代表股名称：BoardList symbol_name；SymbolBelongBoard symbol_name（13 列）。 |  |
| 30 | `leader_price` | `DECIMAL(20,6)` | YES | 领涨/代表股价格：BoardList symbol_price；SymbolBelongBoard symbol_close。 | MAIN_CURRENCY |
| 31 | `leader_rise_speed` | `DOUBLE` | YES | 领涨/代表股涨速：BoardList symbol_rise_speed；SymbolBelongBoard symbol_speed_pct。单位同 rise_speed 待标定。 | PCT |
| 32 | `leader_pre_close` | `DECIMAL(20,6)` | YES | 领涨/代表股昨收：BoardList symbol_pre_close；SymbolBelongBoard symbol_pre_close。 | MAIN_CURRENCY |
| 33 | `extra` | `JSON` | YES | 未建模/未确认字段：web TopicBoardQuoteItem 的 unknown 列（row[3]）、stocks[] 嵌套（若 web 不单独拆入 quote_snapshot）、meta.req_id/total_num 或请求参数；BoardList pad1/pad2/market raw；SymbolBelongBoard 最相似/board_type/market 等；MAC 板块上下文其它位。不放已进 canonical 的字段。 |  |

#### `md.board_series_point`

板块/主题级日序列点（为 web.zttz.get_topic_kline 的 ZTTZ_TREND 预留并承接）：date/price/change_pct/amount/up_count/down_count。与 instrument 的 md.bar 分开（无 OHLC、成员构成不同）。

- 主键：`board_id, series_type, trade_date, point_index, source_protocol`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `board_id` | `VARCHAR` | YES | 规范板块/主题 ID：ICFQS.{setcode}.{code}（web.zttz.get_topic_kline 请求参数构造）。 |  |
| 2 | `trade_date` | `DATE` | YES | 交易日（源 date 字符串 YYYYMMDD→DATE）。 |  |
| 3 | `series_type` | `VARCHAR` | YES | 板块序列类型：'ZTTZ_TREND'（主题趋势，get_topic_kline 00501，固定请求参数 3/'' 的周期含义未确认）。 |  |
| 4 | `point_index` | `INTEGER` | YES | 序列点序号（0-based 行序；同日重抓按业务键 upsert）。 |  |
| 5 | `price` | `DECIMAL(20,6)` | YES | 板块指数值（源 price 字符串数值化；单位/基点未说明→unit=UNKNOWN）。｜单位审计：主题指数点 1009.29（非货币）；change_pct −2.4049% = 1034.16→1009.29（high） | INDEX_POINT |
| 6 | `change_pct` | `DOUBLE` | YES | 涨跌幅（百分点；源字符串去 % 数值化）。 | PCT |
| 7 | `amount` | `DECIMAL(24,4)` | YES | 成交额（源字符串数值化；币种/单位未确认→unit=UNKNOWN，不冒充元）。｜单位审计：16 只成分股 amount 和 5,665,880,356 ≈ 主题 5,665,880,288 元（差 68 元，high） | MAIN_CURRENCY |
| 8 | `up_count` | `INTEGER` | YES | 上涨家数（源字符串数值化）。 | COUNT |
| 9 | `down_count` | `INTEGER` | YES | 下跌家数（源字符串数值化）。 | COUNT |
| 10 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 11 | `source_protocol` | `VARCHAR` | YES | 来源协议 id（web.zttz.get_topic_kline）。 |  |
| 12 | `batch_id` | `VARCHAR` | YES | 最近一次写入的批次 ID（溯源，非 PK）。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 13 | `quality` | `VARCHAR` | YES | PARTIAL：源值全为字符串，已数值化但单位（price/amount）未确认；原串保留 extra。 |  |
| 14 | `extra` | `JSON` | YES | 未建模/未确认：各列原始字符串（price/change_pct/amount/up_count/down_count/date）、固定请求参数（3、''）、setcode/code 原文。 |  |

#### `md.capital_flow`

个股资金流向快照（mac.SymbolCapitalFlow 0x1218 head=2，JSON 文本）：今日主力/散户流入流出、5 日主买主卖及超大/大/中/小单净额、3 个净额（解析器计算的流入-流出）。单位未确认均标 UNKNOWN。

- 主键：`instrument_id, trade_date, source_protocol, batch_id, row_ordinal`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID（仅 MAC A 股 MARKET：0/1/2；MacMixin 拒绝 EX_MARKET）。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场（CN.SZ/CN.SH/CN.BJ）。 |  |
| 3 | `trade_date` | `DATE` | YES | 抓取交易日（协议无日期；JSON 行内无日期）。 |  |
| 4 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 5 | `source_protocol` | `VARCHAR` | YES | 来源协议 id（mac.SymbolCapitalFlow）。 |  |
| 6 | `batch_id` | `VARCHAR` | YES | 观测批次 ID。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 7 | `row_ordinal` | `INTEGER` | YES | 批内行号（单标的协议恒 0；PK 成分）。；跨页为整批全局 0-based 连续序（不按页重置），同一响应重放同值；与 batch_id 共同构成响应级幂等键。 |  |
| 8 | `main_inflow_today` | `DOUBLE` | YES | 今日主力流入（源行 0 列 0，字符串数值化）；单位未在源中说明（量级像元，但不编造为元）。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 9 | `main_outflow_today` | `DOUBLE` | YES | 今日主力流出。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 10 | `retail_inflow_today` | `DOUBLE` | YES | 今日散户流入。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 11 | `retail_outflow_today` | `DOUBLE` | YES | 今日散户流出。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 12 | `main_buy_5d` | `DOUBLE` | YES | 5日主买。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 13 | `main_sell_5d` | `DOUBLE` | YES | 5日主卖。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 14 | `super_large_net_5d` | `DOUBLE` | YES | 5日超大单净额。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 15 | `large_net_5d` | `DOUBLE` | YES | 5日大单净额。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 16 | `medium_net_5d` | `DOUBLE` | YES | 5日中单净额。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 17 | `small_net_5d` | `DOUBLE` | YES | 5日小单净额。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 18 | `main_net_today` | `DOUBLE` | YES | 今日主力净流入 = main_inflow_today - main_outflow_today（解析器计算；保留派生值并注明口径）。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 19 | `retail_net_today` | `DOUBLE` | YES | 今日散户净流入 = retail_inflow_today - retail_outflow_today（解析器计算）。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 20 | `main_net_5d` | `DOUBLE` | YES | 5日主力净流入 = main_buy_5d - main_sell_5d（解析器计算）。｜单位审计：当日主力+散户流入 1,694,547,200 ≈ amount 1,694,615,040（差 0.004%）；5 日主买+主卖 ≈ 5 日 amount 和（0.015%）→ 元（high） | MAIN_CURRENCY |
| 21 | `quality` | `VARCHAR` | YES | PARTIAL：13 个金额已数值化但单位未确认；data=None（JSON 行<2）时整行不产出。 |  |
| 22 | `extra` | `JSON` | YES | 未建模/未确认：response query_info/ext（hex）、原始 JSON 字符串（若需溯源）、未采用的多余列。 |  |

#### `md.chart_sample_point`

分时缩略采样价格点（仅价格；无时间/量）。标准/ex ChartSampling 的 prices[i] 归并入此表；时间轴未给出，只能按 point_index 与 series 点数使用。

- 主键：`series_id, point_index`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `series_id` | `VARCHAR` | YES | 所属序列：md.chart_sample_series.series_id。 |  |
| 2 | `point_index` | `INTEGER` | YES | 采样点序号（0-based，响应顺序）。 |  |
| 3 | `trade_date` | `DATE` | YES | 冗余序列交易日（与 series 一致，用于 Parquet 分区）。 |  |
| 4 | `price` | `DECIMAL(20,6)` | YES | 采样价格：源 4B <f 原值（不缩放）。标准 divisor 未应用；是否主货币/是否需再缩放未确认→quality 随 series=UNVERIFIED，默认视图排除。｜单位审计 2026-12-20：标准 000001 采样 11.70–11.80；ex HK 341.00、US 393.33 → 主货币价格（high） | MAIN_CURRENCY；；单位未确认，标 UNKNOWN 且 quality 随 series=UNVERIFIED |
| 5 | `extra` | `JSON` | YES | 未建模字段（当前无；保留）。 |  |

#### `md.chart_sample_series`

分时缩略采样序列（ChartSampling）的 header：点位序列的所属标的/日期/点数与未解释头部；点值在 md.chart_sample_point。标准(0x0FD1) 与 ex(0x254D) 归并。

- 主键：`series_id`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `series_id` | `VARCHAR` | YES | 确定性序列 ID：`{source_protocol}\|{instrument_id}\|{trade_date}`（如 quotation.ChartSampling\|CN.SZ.000001\|2026-12-19）；同一序列重复抓取按此键 upsert。 |  |
| 2 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID（标准用 market+code；ex 用 market+code，ex market 用 H 编码，按 EX_MARKET 解析）。 |  |
| 3 | `market_key` | `VARCHAR` | YES | 规范市场。 |  |
| 4 | `trade_date` | `DATE` | YES | 采样所属交易日（两种协议都无日期→抓取日）。 |  |
| 5 | `source_protocol` | `VARCHAR` | YES | 来源协议 id。 |  |
| 6 | `batch_id` | `VARCHAR` | YES | 最近一次写入的批次 ID（溯源）。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 7 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 8 | `point_count` | `INTEGER` | YES | 采样点数（=header count / 实际返回点数；标准 actual_count=min(count, available)；ex count 循环次数）。 | COUNT |
| 9 | `quality` | `VARCHAR` | YES | UNVERIFIED（价格缩放/单位未确认：标准 header divisor 被丢弃未应用、价格原值；ex 头部 a..h 未解释；均先不视为已校准主货币）。 |  |
| 10 | `extra` | `JSON` | YES | 未解释 header/尾部：标准 header market/code 回显、mode、divisor、interval、pre_close（解析器命名无依据）原值；ex header a..h（8 个 H）原值、尾部“莫名 hex”（未读，若暴露）；请求固定参数。 |  |

#### `md.history_order_level`

**DEPRECATED（仅保留表位；无来源）**：0x0FB4 已由 UI/HistoryTickChart 证实为“历史分时”，应写 md.intraday_minute；本表不再由 quotation.HistoryOrders 写入，保留空表仅为兼容/迁移占位，Phase 2 可删除并重编号。

- 主键：`instrument_id, trade_date, source_protocol, batch_id, level_index`
- 分区：`year(trade_date), month(trade_date), trade_date`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | [DEPRECATED] 规范标的 ID。 |  |
| 2 | `market_key` | `VARCHAR` | YES | [DEPRECATED] 规范市场。 |  |
| 3 | `trade_date` | `DATE` | YES | [DEPRECATED] 请求指定的历史交易日（请求 date 正整数 YYYYMMDD）。 |  |
| 4 | `level_index` | `INTEGER` | YES | [DEPRECATED] 行序号（0-based，响应顺序；源无时间字段，行序是唯一顺序）。 | COUNT |
| 5 | `price` | `DECIMAL(20,6)` | YES | [DEPRECATED] 解析器输出的 running price：`last_price += price` 增量累加后 ÷10^decimal_point（客户端 get_history_orders 只除 price）。 | MAIN_CURRENCY |
| 6 | `unknown_raw` | `BIGINT` | YES | [DEPRECATED] 源字段 unknown（get_price 原值；注释“像是大单笔数？”；外部称 reversed1）——语义未确认，原样保存，不起业务名。 | UNKNOWN |
| 7 | `volume` | `BIGINT` | YES | [DEPRECATED] 源字段 vol（get_price 原值）；单位未确认（QC-26：客户端不换算）。 | UNKNOWN |
| 8 | `source_protocol` | `VARCHAR` | YES | [DEPRECATED] 来源协议 id（quotation.HistoryOrders）。 |  |
| 9 | `batch_id` | `VARCHAR` | YES | [DEPRECATED] 观测批次 ID。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 10 | `observed_at` | `TIMESTAMP` | YES | [DEPRECATED] 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 11 | `quality` | `VARCHAR` | YES | [DEPRECATED] UNVERIFIED：语义/是否历史分时/三列含义均未确认（QC-19）→默认视图排除，仅作原始三元组留存。 |  |
| 12 | `extra` | `JSON` | YES | [DEPRECATED] 未建模/未确认：请求 date 原值、被丢弃的头部 pre_close（解析器丢弃，若修复后入此）。 |  |

#### `md.index_momentum_point`

指数动量累计值序列（IndexMomentum 0x051C）：每个 get_price 逐项累加后的 list[int]。无时间戳，只有序号；语义（逐点动量 vs 累计和）与单位未确认，故命名/质量均保留诚实标记。

- 主键：`instrument_id, trade_date, point_index, source_protocol`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 指数/标的规范 ID（CN.{market}.{code}）。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场。 |  |
| 3 | `trade_date` | `DATE` | YES | 抓取交易日（协议无日期参数/回显）。 |  |
| 4 | `point_index` | `INTEGER` | YES | 动量点序号（0-based，响应顺序；无时间字段）。 |  |
| 5 | `momentum_cum` | `BIGINT` | YES | 解析器输出的累计和：start_mom += 每点 get_price 增量 → result[i]（相对首项的累计值）。逐点原始增量未被解析器暴露；单位/是否应累计未确认→unit=UNKNOWN，quality=UNVERIFIED。｜单位审计：与指数 diff 无对应（last −604 vs diff +3.70）；不是点位差 → 保持 UNKNOWN/UNVERIFIED，另存 raw。 | UNKNOWN |
| 6 | `source_protocol` | `VARCHAR` | YES | 来源协议 id（quotation.IndexMomentum）。 |  |
| 7 | `batch_id` | `VARCHAR` | YES | 最近一次写入的批次 ID。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 8 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 9 | `quality` | `VARCHAR` | YES | UNVERIFIED（“动量”语义与单位未确认；值为解析器累计和，不等同于已确认指标）。 |  |
| 10 | `extra` | `JSON` | YES | 未建模字段（当前无；源 count 已在 series_meta.point_count）。 |  |

#### `md.intraday_minute`

统一分时点表（minute-point 序列，不是 1m bar）：标准 TickChart/HistoryTickChart、ex TickChart/HistoryTickChart、MAC SymbolTickChart/TickCharts 的逐点 price/avg/vol。标准无逐点时间→按会话推断 minute_at 并标 time_inferred。1m K 线由本表视图派生（CLOSE_ONLY），不落物理。｜2026-12-20：quotation.HistoryOrders(0x0FB4) 已证实为历史分时（240 点/日）并归入本表；原 md.history_order_level DEPRECATED。

- 主键：`instrument_id, trade_date, point_index, source_protocol`
- 分区：`trade_date`
- 现有行数：936,452,880

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场。 |  |
| 3 | `point_index` | `INTEGER` | YES | 日内点序号（0-based，源响应顺序/日序号）；标准 TickChart 的唯一时间替代键；多日 TickCharts 每日从 0 重新编号。 |  |
| 4 | `minute_at` | `TIMESTAMP` | YES | 分钟桶起点标签（交易所当地墙钟，秒=0；09:30 代表 [09:30,09:31)）。ex/MAC 源 minutes 原值直接作为起点标签；标准 TickChart/HistoryTickChart 无逐点时间→按 ref.trading_session 模板推断（A 股默认 240 点：09:30..11:29, 13:00..14:59）并置 time_inferred=TRUE；无法推断→NULL。1m 视图 bar_time=minute_at+1min。 |  |
| 5 | `time_inferred` | `BOOLEAN` | YES | TRUE=minute_at 由会话模板推断（标准 TickChart/HistoryTickChart，未验证）；FALSE=源给出 minutes/时间。 |  |
| 6 | `last_price` | `DECIMAL(20,6)` | YES | 该分钟最新价：标准 price（解析器 running-sum 解码，QC-07 基准缺陷→quality=SUSPECT）；ex price（float 源主货币）；MAC price（float）。；quotation.HistoryOrders（0x0FB4，2026-12-20 UI 对账证实=历史分时）price/100 与 HistoryTickChart.price 240/240 完全一致。 | MAIN_CURRENCY |
| 7 | `avg_price` | `DECIMAL(20,6)` | YES | 该分钟均价：标准 avg = 解析器 avg /(10^decimal_point×100)（avg 原始有 ×100 量纲；QC-07 基准缺陷→quality=SUSPECT）；ex avg float；MAC avg float。；quotation.HistoryOrders 无直接 avg 字段：用 unknown 均价增量重构 avg_0=price_0+unknown_0×0.0001，avg_i=avg_{i-1}+unknown_i×0.0001（与 HistoryTickChart.avg/10000 最大差 0.0003 元；UI 均价 11.75 对齐）。 | MAIN_CURRENCY |
| 8 | `volume` | `BIGINT` | YES | 该分钟点成交量（源原值，不累加）。标准 TickChart raw（单位未确认）；ex vol 源单位（按 volume_unit）；MAC SymbolTickChart <I、TickCharts <H（单位未标定，疑手，未×100）。源单位不统一→unit=UNKNOWN，禁止跨源直接相加；派生 1m 的 volume 同样受此限制。；quotation.HistoryOrders vol 与 HistoryTickChart.vol 240/240 完全一致，标准源为手（不×100）。｜单位审计：标准/MAC A 股=手；ex HK/US=股 → 跨源混用，保持 raw unit=UNKNOWN；行级见 volume_unit/volume_multiplier/volume_shares。 | UNKNOWN；待校准；不要假定为股，也不要假定标准与 MAC 同尺度。｜UI 对账：标准 TickChart/HistoryTickChart/HistoryOrders 的 vol 实测为手（与 QuotesList.cur_vol/vol 一致：000001 末分钟 329212；in+out=total）；仍保持 unit=UNKNOWN 以兼容 ex/MAC 未校准源，标准源写入时记录 raw 单位=手 |
| 9 | `volume_unit` | `VARCHAR` | YES | 行级成交量单位：LOT（手，标准 TickChart/HistoryTickChart/HistoryOrders、MAC SymbolTickChart/TickCharts A 股）/ SHARE（股，ex HK/US）/ CONTRACT / UNKNOWN。与 ref.instrument.volume_unit 同词表。 | 单位审计 2026-12-20：intraday volume 跨源混用（std/MAC=手，ex=股），不能给整列硬填 LOT。 |
| 10 | `volume_multiplier` | `SMALLINT` | YES | volume → volume_shares 的乘数：LOT→100，SHARE→1，UNKNOWN→NULL。 | 缺失则 NULL，不猜。 |
| 11 | `amount` | `DECIMAL(24,4)` | YES | 该分钟成交额：三个分时源均不提供→NULL（1m 视图 amount 亦 NULL；不要用 avg_price×volume 伪造）。 | MAIN_CURRENCY |
| 12 | `source_protocol` | `VARCHAR` | YES | 来源协议 id（分时独立序列，不跨源覆盖）。 |  |
| 13 | `batch_id` | `VARCHAR` | YES | 最近一次写入该点的批次 ID（溯源；非 PK 成分）。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 14 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 15 | `quality` | `VARCHAR` | YES | OK\|PARTIAL\|SUSPECT\|UNVERIFIED：标准 TickChart/HistoryTickChart 价格基准 QC-07→SUSPECT（其 last_price/avg_price 默认视图排除）；volume 单位未定→PARTIAL；ex/MAC 正常源→OK（volume 单位仍见 unit 说明）。 |  |
| 16 | `trade_date` | `DATE` | YES | 交易日（源日期/query_date；标准 TickChart 用抓取日；HistoryTickChart/ex HistoryTickChart 用请求日期；MAC TickCharts 每日日期）。 |  |

#### `md.intraday_minute_meta`

`md.intraday_minute` 的辅助元数据表：每证券每交易日一行，保存分钟点的 IDs、时间模板、`first_avg_increment_raw` 种子以及上游 HistoryOrders 响应头里的 `pre_close` 原值。

- 主键：`instrument_id, trade_date, source_protocol`
- 分区：`trade_date`
- 现有行数：3,901,887

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 标的 ID，如 CN.SH.600000 |  |
| 2 | `market_key` | `VARCHAR` | YES | 市场键（CN.SH / CN.SZ / CN.BJ） |  |
| 3 | `trade_date` | `DATE` | YES | 交易日，Hive 分区列 |  |
| 4 | `source_protocol` | `VARCHAR` | YES | 来源协议；当前为 quotation.HistoryOrders |  |
| 5 | `raw_id` | `VARCHAR` | YES | 源响应 raw_id；同一证券同一交易日共用 |  |
| 6 | `run_id` | `VARCHAR` | YES | 摄入任务 ID |  |
| 7 | `batch_id` | `VARCHAR` | YES | 该证券该交易日的批次 ID |  |
| 8 | `minute_template` | `VARCHAR` | YES | 240 点时间模板常量 |  |
| 9 | `volume_raw_unit` | `VARCHAR` | YES | 原始成交量单位（LOT） |  |
| 10 | `first_avg_increment_raw` | `BIGINT` | YES | point_index=0 的 avg_increment_raw 种子；后续点由 lag(avg_price) 重算 |  |
| 11 | `pre_close` | `DOUBLE` | YES | HistoryOrders 响应头 `<f pre_close>` 的上游原值，不再用 `md.bar` 前日收盘推算（除权除息日/首日会不同）。 | MAIN_CURRENCY |
| 12 | `pre_close_source` | `VARCHAR` | YES | `CAPTURE`（raw_payload 抓包回填）、`UPSTREAM_FETCH`（为除权/无前日 bar 候选定向回源）或 `PREV_CLOSE`（前日收盘价，和上游一致的非候选日）；当前全表 3,901,887 行均非 NULL。 |  |

#### `md.market_count_snapshot`

市场级标的数量快照，**只承接** quotation.Count（0x044E，按 MARKET 返回 H 计数值）与 ex.Count（0x23F0，返回 uint32 计数值）。不承接 IndexInfo 涨跌家数（→quote_metric）或板块统计（→board_quote_snapshot）。

- 主键：`market_key, as_of_date, source_protocol, batch_id, row_ordinal`
- 分区：`year(as_of_date), month(as_of_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `market_key` | `VARCHAR` | YES | 市场键：quotation.Count 的 CN.SZ/CN.SH/CN.BJ；ex.Count 无市场参数→'EX.*'（全扩展市场）。 |  |
| 2 | `scope_type` | `VARCHAR` | YES | 'MARKET'（quotation.Count，单市场）\|'EX_ALL'（ex.Count，扩展市场全量；源 market_id 被解析器丢弃）。 |  |
| 3 | `count_kind` | `VARCHAR` | YES | 计数口径：'INSTRUMENT_COUNT'（quotation.Count：该市场证券数）\|'GOODS_COUNT'（ex.Count：扩展商品数）。 |  |
| 4 | `instrument_count` | `BIGINT` | YES | 计数值：quotation.Count=该市场证券数；ex.Count=扩展市场商品数（count_kind 标明口径；字段名沿用约定）。 | COUNT |
| 5 | `as_of_date` | `DATE` | YES | 计数业务日：quotation.Count 用请求 today（本机 date.today() 拼 YYYYMMDD，非交易日历→date_basis 标注）；ex.Count 无日期→抓取日。 |  |
| 6 | `date_basis` | `VARCHAR` | YES | 'REQUEST_LOCAL_DATE'（quotation.Count 的本机日期，口径未证实）\|'CAPTURE_DATE'（ex.Count）。 |  |
| 7 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 8 | `source_protocol` | `VARCHAR` | YES | 来源协议 id（quotation.Count / ex.Count）。 |  |
| 9 | `batch_id` | `VARCHAR` | YES | 观测批次 ID。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 10 | `row_ordinal` | `INTEGER` | YES | 批内行号（单值响应恒 0；PK 成分）。；跨页为整批全局 0-based 连续序（不按页重置），同一响应重放同值；与 batch_id 共同构成响应级幂等键。 |  |
| 11 | `quality` | `VARCHAR` | YES | PARTIAL：计数语义/日期口径未证实（quotation.Count 的“today”来自本机日期，可能跨时区/非交易日；ex.Count 返回 uint32 值含义未证实）。 |  |
| 12 | `extra` | `JSON` | YES | 未建模/未确认：原始返回值（ex.Count data[19:23] uint32、被丢弃的 market_id）、请求参数日期 raw。 |  |

#### `md.quote_metric`

报价的非核心/动态指标长表：MAC FieldBit 中未提升为 quote_snapshot 宽列的已知位（82 个）、未知位/洞位（mac.unknown_0xNN）、标准/扩展报价的非核心指标（涨速/短换手/开盘冲刺/量涨速/深度/活跃度/现量/持仓/结算等）以及 IndexInfo 的涨跌家数。与 quote_snapshot 严格互斥：进了宽表的 bit 不在此表。

- 主键：`instrument_id, trade_date, quote_at, source_protocol, batch_id, row_ordinal, metric_code`
- 分区：`trade_date`
- 现有行数：44,696

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID（与 quote_snapshot 同键同值）。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场。 |  |
| 3 | `trade_date` | `DATE` | YES | 交易日（与 quote_snapshot 同值）。 |  |
| 4 | `quote_at` | `TIMESTAMP` | YES | 行情时点（与 quote_snapshot 同值；同批 metric 可精确 join 回 snapshot）。 |  |
| 5 | `quote_at_basis` | `VARCHAR` | YES | 'SOURCE'\|'OBSERVED'（与 quote_snapshot 同值）。 |  |
| 6 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 7 | `source_protocol` | `VARCHAR` | YES | 来源协议 id。 |  |
| 8 | `batch_id` | `VARCHAR` | YES | 观测批次 ID（同 quote_snapshot）。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 9 | `row_ordinal` | `INTEGER` | YES | 该行在本批响应中的 0-based 行序（同 quote_snapshot 对应行）。；跨页为整批全局 0-based 连续序（不按页重置），同一响应重放同值；与 batch_id 共同构成响应级幂等键。 |  |
| 10 | `metric_code` | `VARCHAR` | YES | 规范指标码：MAC FieldBit 主名大写（如 TURNOVER、MAIN_NET_AMOUNT、CHANGE_20D_PCT）、标准/扩展字段名（如 RISE_SPEED、ACTIVITY、LAST_VOLUME、OPEN_POSITION、UP_COUNT）；未知位/洞位固定为 `mac.unknown_0xNN`（小写两位 hex，如 mac.unknown_0x97）。 |  |
| 11 | `bit_pos` | `SMALLINT` | YES | MAC FieldBit 位号 0x00–0x96（十进制 0–150）；未知位/洞位/128–159 置位 likewise 记位号；标准/扩展指标为 NULL。 |  |
| 12 | `is_unknown` | `BOOLEAN` | YES | TRUE=未知位/洞位/未定义位（metric_code 为 mac.unknown_0xNN，值原样保存、不做换算）；FALSE=已登记语义的指标。 |  |
| 13 | `value_type` | `VARCHAR` | YES | 存储值类型：'INT'\|'FLOAT'\|'TEXT'。已知位按 FieldBit fmt（<I/<i→INT，<f→FLOAT；0x4A AH_CODE→TEXT）；未知位按 fallback 实际解析类型（<f 或极小值→<i）。 |  |
| 14 | `value_num` | `DOUBLE` | YES | 规范数值：已知指标按 unit 列口径换算后的数值（如 float_shares 万股→股、total_shares×10000、operating_revenue×10000；百分比按百分点）；未知位=解析得到的原始数值（int 也转 DOUBLE 存，<2^53 无损）；TEXT 指标为 NULL。 |  |
| 15 | `value_text` | `VARCHAR` | YES | 文本值：TEXT 指标（AH_CODE 的 zfill 后字符串）及需要保留原文的场合；数值指标为 NULL（原始数值另存 raw_value_num）。 |  |
| 16 | `raw_value_num` | `DOUBLE` | YES | 源原始数值（换算前，如 0x0B=1940568.5、0x05=1442767）；未知位=TEXT 之外同 value_num；TEXT 为 NULL。用于审计/回溯换算。 |  |
| 17 | `unit` | `VARCHAR` | YES | 本行数值单位（逐行声明，因同一 metric_code 在不同来源/上下文可不同）：MAIN_CURRENCY/VOLUME_UNIT/SHARE/PCT/RATIO/COUNT/DAYS/UNKNOWN/null。未知位恒 'UNKNOWN'；TEXT 指标 null。 |  |
| 18 | `quality` | `VARCHAR` | YES | 行级质量：OK\|PARTIAL\|SUSPECT\|UNVERIFIED\|UNKNOWN_FIELD（未知位）；含义同 quote_snapshot.quality，另加 UNKNOWN_FIELD=未定义位原样记录。 |  |
| 19 | `extra` | `JSON` | YES | 附加信息：如 0x4A 原始无补零值、未知位 fallback 前 float 值、源字段原始键名（limit_up_count 等）。 |  |

#### `md.quote_snapshot`

instrument 级统一报价快照（核心价格/量/额/均线/涨跌/换手/量比/内外盘/1–5 档盘口 + 估值/股本/行业常用列）。标准 1/3/5 档、ex、MAC、IndexInfo、web 报价全部归并；未提升为宽列的指标/未知位进 md.quote_metric；未确认原始字段进 extra。

- 主键：`instrument_id, trade_date, quote_at, source_protocol, batch_id, row_ordinal`
- 分区：`trade_date`
- 现有行数：5,587

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID（CN.{SZ\|SH\|BJ}.{code} / EX.{EX_MARKET.name}.{code} / WEB.{setcode}.{code}）；由调用上下文解析，不由 market 数字单独猜。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场：CN.SZ/CN.SH/CN.BJ/EX.US_STOCK/EX.HK_MAIN_BOARD 等；由上下文/源市场枚举确定。 |  |
| 3 | `trade_date` | `DATE` | YES | 交易所当地交易日。源给出日期（ex date、MAC 0x13/SymbolInfo time、web meta date）时取源日期；否则取抓取日（请求日）。 |  |
| 4 | `quote_at` | `TIMESTAMP` | YES | 行情时点（交易所当地墙钟）。SOURCE：MAC 0x13+0x14 或 SymbolInfo.time 等源给出的时点；OBSERVED：源无可靠时点（标准行情 server_time 解码未验证、ex 无时间等）→ 由 observed_at(UTC) 按 ref.market.timezone 换算为交易所当地墙钟。 |  |
| 5 | `quote_at_basis` | `VARCHAR` | YES | quote_at 依据：'SOURCE'（源时点）\|'OBSERVED'（源无可用时点时取 observed_at；写入时由 UTC 换算为交易所当地墙钟）。 |  |
| 6 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；非 PK 单独列，其值已包含在 batch_id 中（用于区分/排序）；行情时点见 quote_at。 |  |
| 7 | `source_protocol` | `VARCHAR` | YES | 来源协议 id（catalog 原样）。观测表不做跨源覆盖式合并，按 source_protocol 分列。 |  |
| 8 | `batch_id` | `VARCHAR` | YES | 确定性批次 ID：`{source_protocol}:{request_fingerprint}:{observed_at}`（request_fingerprint 含请求参数/代码列表摘要；同一响应重放得到同一 batch_id，见 md 正文）。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 9 | `row_ordinal` | `INTEGER` | YES | 该行在本批响应中的 0-based 原始顺序（保留源排序/翻页顺序；同一批同标的可重复出现）。；跨页为整批全局 0-based 连续序（不按页重置），同一响应重放同值；与 batch_id 共同构成响应级幂等键。 |  |
| 10 | `quality` | `VARCHAR` | YES | 行级质量：OK=已校准、可用；PARTIAL=部分列因源未提供/单位未定而为 NULL 或仅按注明口径填；SUSPECT=受已知源缺陷影响、不得当正常值用（默认视图排除）；UNVERIFIED=布局/缩放/语义未验证（默认视图排除，仅沙箱/校准用）。 |  |
| 11 | `name` | `VARCHAR` | YES | 源回显名称（观测值；主数据以 ref.instrument.name 为准）。MAC SymbolQuotes/SymbolInfo、web quotes 有；标准/ex 报价无。 | 标准/ex 报价无名称字段→NULL；不要在 ETL 用 ref.instrument.name 倒填（保持源观测语义）。 |
| 12 | `pre_close` | `DECIMAL(20,6)` | YES | 昨收（主货币）。标准报价 = close + pre_close_delta；ex = 第二个 pre_close（覆盖首个）；MAC = 0x00；IndexInfo = close + pre_close_diff。 | MAIN_CURRENCY |
| 13 | `open` | `DECIMAL(20,6)` | YES | 开盘价（主货币）；标准报价 = close + open_delta（/10^decimal_point）；ex/MAC 源 float 原值；IndexInfo = close + open_diff。 | MAIN_CURRENCY |
| 14 | `high` | `DECIMAL(20,6)` | YES | 最高价（主货币）。 | MAIN_CURRENCY |
| 15 | `low` | `DECIMAL(20,6)` | YES | 最低价（主货币）。 | MAIN_CURRENCY |
| 16 | `last_price` | `DECIMAL(20,6)` | YES | 最新价/现价/收盘价（统一 close→last_price）：标准 close（基价）、ex close、MAC 0x04/close、SymbolInfo close、web NOW 优先否则 CLOSE、F2487 close。 | MAIN_CURRENCY |
| 17 | `avg_price` | `DECIMAL(20,6)` | YES | 均价（主货币）：MAC 0x26 AVG_PRICE、SymbolInfo avg、ex avg；标准报价无（NULL）。 | MAIN_CURRENCY |
| 18 | `change` | `DECIMAL(20,6)` | YES | 涨跌额（源直接给出时填）：IndexInfo.diff、web change；其余 NULL（可由视图 last_price - pre_close 推导，不落两套）。 | MAIN_CURRENCY |
| 19 | `change_pct` | `DOUBLE` | YES | 涨跌幅（百分点；源直接给出时填）：web change_pct；IndexInfo 无（change 落 change 列后由视图算 pct）；MAC 无（可从 quote_metric 的区间涨幅另取）。 | PCT |
| 20 | `volume` | `BIGINT` | YES | 成交量（规范量单位 = ref.instrument.volume_unit；A 股=股/份，期货=合约张）。换算：标准报价 raw×100（手→股，实测/客户端 89-92 行）；ex raw 保持源单位；MAC 0x05 raw×100（实测 1,442,767→144,276,700，与 bar 同量级）；MAC EX 上下文未校准→NULL+extra；IndexInfo/VolumeProfile 头量受缺陷/未转换影响→不填。 | VOLUME_UNIT；标准 K 线 vol 已是股，与本表换算不同；MAC vol 是手，与 SymbolBar vol（股）不同。 |
| 21 | `amount` | `DECIMAL(24,4)` | YES | 成交额（主货币）：标准 amount <f 原值；ex amount <f 原值；MAC 0x07（源 desc 总金额(元)）；IndexInfo amount；VolumeProfile amount（未受 QC-01 影响）；web amount 单位未证→默认不填 canonical。 | MAIN_CURRENCY |
| 22 | `turnover_pct` | `DOUBLE` | YES | 换手率（百分点）：MAC 0x1B 原值即百分点（实测 0.743476=0.743476%）；SymbolInfo turnover 同值；web 未证实→不填。标准报价的 turnover 由 client 用 Finance 计算（非 wire 字段），不入 canonical。 | PCT；与 md.bar.turnover_pct 同单位/同名字。 |
| 23 | `vol_ratio` | `DOUBLE` | YES | 量比（倍率）：MAC 0x06 VOL_RATIO、SymbolInfo vr；标准报价的 vol_rise_speed 是“量涨速%”不是量比，不得填入。 | RATIO |
| 24 | `inside_volume` | `BIGINT` | YES | 内盘量（规范量单位）。标准：QuotesList in_vol/out_vol；QuotesDetail/VolumeProfile 取 wire s_vol（=内盘）与 b_vol（=外盘），绕过 parser 的 in_vol/out_vol 对调（QC-08）；均 raw×100。ex：in_vol raw。MAC 0x08：A 股 raw×100（按 0x05 手→股口径推断，未单独实测）；EX 不填。 | VOLUME_UNIT；方向口径 QC-08 见 open_questions：按 wire 字段名 s_vol=内盘、b_vol=外盘 归一；若线上相反需改映射。 |
| 25 | `outside_volume` | `BIGINT` | YES | 外盘量（规范量单位）；与 inside_volume 同规则：标准 QuotesDetail b_vol、VolumeProfile b_vol、QuotesList out_vol；ex out_vol；MAC 0x09 A 股 raw×100（推断）。 | VOLUME_UNIT |
| 26 | `bid1_price` | `DECIMAL(20,6)` | YES | 买一价（主货币）。标准 handicap.bid[0].price = close + delta（÷10^decimal_point）；ex bids[0].price；MAC 0x11；VolumeProfile 3 档。 | MAIN_CURRENCY |
| 27 | `bid2_price` | `DECIMAL(20,6)` | YES | 买二价：MAC 0x48；QuotesDetail/QuotesEncrypt/VolumeProfile(3档)/ex 5 档。 | MAIN_CURRENCY |
| 28 | `bid3_price` | `DECIMAL(20,6)` | YES | 买三价：MAC 0x80；5 档来源。 | MAIN_CURRENCY |
| 29 | `bid4_price` | `DECIMAL(20,6)` | YES | 买四价：MAC 0x81；5 档来源。 | MAIN_CURRENCY |
| 30 | `bid5_price` | `DECIMAL(20,6)` | YES | 买五价：MAC 0x82；5 档来源。 | MAIN_CURRENCY |
| 31 | `ask1_price` | `DECIMAL(20,6)` | YES | 卖一价（主货币）。标准 handicap.ask[0].price；ex asks[0].price；MAC 0x12。 | MAIN_CURRENCY |
| 32 | `ask2_price` | `DECIMAL(20,6)` | YES | 卖二价：MAC 0x49；5 档来源。 | MAIN_CURRENCY |
| 33 | `ask3_price` | `DECIMAL(20,6)` | YES | 卖三价：MAC 0x83；5 档来源。 | MAIN_CURRENCY |
| 34 | `ask4_price` | `DECIMAL(20,6)` | YES | 卖四价：MAC 0x84；5 档来源。 | MAIN_CURRENCY |
| 35 | `ask5_price` | `DECIMAL(20,6)` | YES | 卖五价：MAC 0x85；5 档来源。 | MAIN_CURRENCY |
| 36 | `bid1_volume` | `BIGINT` | YES | 买一量（规范量单位）。标准 handicap.bid[0].vol 客户端未×100→按手→股推断 raw×100（未单独实测）；ex bids[0].vol raw（源单位）；MAC 0x18 A 股 raw×100（推断，同 0x05）；MAC EX/未校准→NULL+extra。 | VOLUME_UNIT；所有非 0x05 的 MAC 量字段及标准盘口量的 ×100 均为“疑为手”的推断，见 open_questions；未校准时不得跨源汇总。 |
| 37 | `bid2_volume` | `BIGINT` | YES | 买二量。MAC 0x5D 在 STOCK 上下文按别名 BID2_VOLUME 取值（解析器键名误为 limit_up_count，数值原样）；A 股 raw×100（推断）。BOARD 上下文的 0x5D 是板块涨停数→md.board_quote_snapshot.limit_up_count。 | VOLUME_UNIT |
| 38 | `bid3_volume` | `BIGINT` | YES | 买三量：MAC 0x86（A 股 raw×100 推断）；5 档来源 raw。 | VOLUME_UNIT |
| 39 | `bid4_volume` | `BIGINT` | YES | 买四量：MAC 0x87（A 股 raw×100 推断）；5 档来源 raw。 | VOLUME_UNIT |
| 40 | `bid5_volume` | `BIGINT` | YES | 买五量。MAC 0x88 在 STOCK 上下文按别名 BID5_VOLUME 取值（解析器键名误为 up_count）；BOARD 上下文的 0x88 是上涨家数→md.board_quote_snapshot.up_count。 | VOLUME_UNIT |
| 41 | `ask1_volume` | `BIGINT` | YES | 卖一量：标准 handicap.ask[0].vol raw×100（推断）；ex asks[0].vol raw；MAC 0x19 A 股 raw×100（推断）。 | VOLUME_UNIT |
| 42 | `ask2_volume` | `BIGINT` | YES | 卖二量。MAC 0x5E 在 STOCK 上下文按别名 ASK2_VOLUME 取值（解析器键名误为 limit_down_count）；BOARD 上下文→md.board_quote_snapshot.limit_down_count。 | VOLUME_UNIT |
| 43 | `ask3_volume` | `BIGINT` | YES | 卖三量：MAC 0x89（A 股 raw×100 推断）；5 档来源 raw。 | VOLUME_UNIT |
| 44 | `ask4_volume` | `BIGINT` | YES | 卖四量：MAC 0x8A（A 股 raw×100 推断）；5 档来源 raw。 | VOLUME_UNIT |
| 45 | `ask5_volume` | `BIGINT` | YES | 卖五量。MAC 0x8B 在 STOCK 上下文按别名 ASK5_VOLUME 取值（解析器键名误为 down_count）；BOARD 上下文→md.board_quote_snapshot.down_count。 | VOLUME_UNIT |
| 46 | `total_shares` | `BIGINT` | YES | 总股本（股）：MAC 0x0A TOTAL_SHARES 源为万股×10000；其它源无。 | SHARE |
| 47 | `float_shares` | `BIGINT` | YES | 流通股本（股）：MAC 0x0B FLOAT_SHARES 源为万股×10000（实测 1,940,568.5→19,405,685,000）；其它源无（md.bar 另有每根 float_shares）。 | SHARE |
| 48 | `industry_code` | `INTEGER` | YES | 行业分类代码（源整数）：MAC 0x1C INDUSTRY；二级行业 0x5F 仍在 quote_metric.INDUSTRY_SUB。 |  |
| 49 | `pe_dynamic` | `DOUBLE` | YES | 市盈率(动)：MAC 0x10。 | RATIO |
| 50 | `pe_ttm` | `DOUBLE` | YES | 市盈率 TTM：MAC 0x30。 | RATIO |
| 51 | `pe_static` | `DOUBLE` | YES | 市盈率(静)：MAC 0x31。 | RATIO |
| 52 | `extra` | `JSON` | YES | 未建模/未确认字段，键用源字段名或位号：标准报价 unknown(位图原文)、server_time、neg_price、s_amount、open_amount、min2_amount、active_flag、decimal_point、extra_meta、block 等；ex u1/u2/u3..u6/u14、丢弃段（若源修复暴露）；F2487 的 price/aux/extra_stats/tail_fields；MAC extra[a,b,c]（SymbolInfo）；web 原始串等。不放已进 canonical 的字段。 |  |

#### `md.rank_item`

通用排行事实长表：quotation.TopBoard 9 个榜单（涨幅/跌幅/振幅/涨速/跌速/量比/正委比/负委比/换手）+ 为 web.hq.get_topics_rotation 预留的 TOPICS_ROTATION。统一 rank_type/scope_market/subject/rank/value_kind；value 单位未证者标 UNKNOWN，不冒充。

- 主键：`rank_type, scope_market, as_of_date, source_protocol, batch_id, row_ordinal`
- 分区：`year(as_of_date), month(as_of_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `rank_type` | `VARCHAR` | YES | 榜单类型：'TOP_BOARD_INCREASE'\|'TOP_BOARD_DECREASE'\|'TOP_BOARD_AMPLITUDE'\|'TOP_BOARD_RISE_SPEED'\|'TOP_BOARD_FALL_SPEED'\|'TOP_BOARD_VOL_RATIO'\|'TOP_BOARD_POS_COMMISSION_RATIO'\|'TOP_BOARD_NEG_COMMISSION_RATIO'\|'TOP_BOARD_TURNOVER'（quotation.TopBoard 9 榜按固定顺序）；'TOPICS_ROTATION'（web.hq.get_topics_rotation）。 |  |
| 2 | `scope_market` | `VARCHAR` | YES | 榜单范围：TopBoard 请求 category→'CN.SH'\|'CN.SZ'\|'CN.A'\|'CN.B'\|'CN.KCB'\|'CN.CYB'\|'CN.BJ'（category≤255 的 7 值）；web 主题轮动用 'ICFQS'；未知填 'UNKNOWN'。进 PK，非空。 |  |
| 3 | `as_of_date` | `DATE` | YES | 榜单业务日期：TopBoard=抓取交易日；web topics=行[5] date 解析（YYYYMMDD），失败用请求上下文/抓取日。 |  |
| 4 | `as_of_time` | `TIMESTAMP` | YES | 榜单时点（源给出时）；TopBoard 无→NULL；web 无逐行时间→NULL。 |  |
| 5 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 6 | `rank` | `INTEGER` | YES | 名次（1-based）：TopBoard 按响应顺序 index+1；web=行[6] rank 可解析时数值化，否则 NULL。 | COUNT |
| 7 | `rank_raw` | `VARCHAR` | YES | 源名次原文（web 为字符串；TopBoard 为位置序号文本或 NULL）。 |  |
| 8 | `subject_type` | `VARCHAR` | YES | 被排行对象类型：'INSTRUMENT'（TopBoard 个股）\|'BOARD'（web 主题/板块）\|'OTHER'。 |  |
| 9 | `subject_id` | `VARCHAR` | YES | 规范对象 ID：TopBoard=CN.{market}.{code}（market 0/1/2）；web=ICFQS.{setcode}.{code}。无法解析→NULL（原文入 subject_code_raw）。 |  |
| 10 | `subject_code_raw` | `VARCHAR` | YES | 源代码原文（不丢前导零）。 |  |
| 11 | `subject_name` | `VARCHAR` | YES | 源名称（web name；TopBoard 无→NULL）。 |  |
| 12 | `price` | `DECIMAL(20,6)` | YES | TopBoard 的 price（源 <f 原值；客户端格式化为字符串但 canonical 用 float→DECIMAL）；web topics 无→NULL。 | MAIN_CURRENCY |
| 13 | `value_num` | `DOUBLE` | YES | 排序指标数值：TopBoard=源 value（float；单位未证→value_kind='UNKNOWN'）；web=change_pct 数值化（源字符串可能带 %）。单位/口径按 value_kind 列解释（不另设 unit 列）。 |  |
| 14 | `value_text` | `VARCHAR` | YES | 排序指标原文：web change_pct 原串（含 %/空白原样）；TopBoard 为 NULL（源无文本）。 |  |
| 15 | `value_kind` | `VARCHAR` | YES | value_num 口径：'UNKNOWN'（TopBoard value 单位未证）\|'CHANGE_PCT'\|'LIMIT_UP_COUNT'\|'TURNOVER'\|'MAIN_FORCE_NET'（web data_type 1/2/3/4 候选，映射待实证）\|'OTHER'。 |  |
| 16 | `source_protocol` | `VARCHAR` | YES | 来源协议 id。 |  |
| 17 | `batch_id` | `VARCHAR` | YES | 观测批次 ID。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 18 | `row_ordinal` | `INTEGER` | YES | 批内 0-based 行序（PK 成分；TopBoard 的 9 榜连续记录按 k*size+j 展开后自然顺序）。；跨页为整批全局 0-based 连续序（不按页重置），同一响应重放同值；与 batch_id 共同构成响应级幂等键。 |  |
| 19 | `quality` | `VARCHAR` | YES | PARTIAL：TopBoard value 单位未证/value_kind=UNKNOWN；web 字符串数值化未强校验；默认可用但按 value_kind 使用。 |  |
| 20 | `extra` | `JSON` | YES | 未建模/未确认：TopBoard value 原值/榜单原序/market raw；web config_type、date_raw、请求参数（data_num/data_type/data_date/theme_type）、未解析字段。 |  |

#### `md.series_meta`

K 线/分时/动量序列的头部与尾部摘要（header summary），避免把摘要字段逐点重复写进 md.intraday_minute。承载 MAC 120B 尾摘要（name/decimal/category/vol_unit/date-time/OHLC/pre_close/vol/amount/turnover/avg/industry）、TickCharts 每日 pre_close、SymbolTickChart query_date/ref_price 等；标准/ex 分时 header 无摘要时仅存点数与批次。采样序列 header 由 md.chart_sample_series 承担，不重复。

- 主键：`instrument_id, series_kind, trade_date, source_protocol, batch_id, row_ordinal`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场。 |  |
| 3 | `trade_date` | `DATE` | YES | 本行序列所属交易日：单日分时=数据日（query_date/请求日/抓取日）；TickCharts 多日=该日（pre_closes[d] 的日期）；MAC SymbolBar=尾摘要日期；IndexMomentum=抓取日。 |  |
| 4 | `series_kind` | `VARCHAR` | YES | 序列类型：'INTRADAY_TICK'（分时点序列 header/尾摘要）\|'BAR'（MAC SymbolBar 120B 尾摘要，仅本行汇总、不逐根重复）\|'INDEX_MOMENTUM'（指数动量序列，仅点数）。 |  |
| 5 | `source_protocol` | `VARCHAR` | YES | 来源协议 id。 |  |
| 6 | `batch_id` | `VARCHAR` | YES | 观测批次 ID。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 7 | `row_ordinal` | `INTEGER` | YES | 多日 TickCharts=日序号 d（0=pre_closes[0] 最新日）；单日/其它=0。；跨页为整批全局 0-based 连续序（不按页重置），同一响应重放同值；与 batch_id 共同构成响应级幂等键。 |  |
| 8 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 9 | `summary_at` | `TIMESTAMP` | YES | 120B 尾摘要自带 date_raw+time_raw 合并的时点（MAC SymbolBar/SymbolTickChart/TickCharts）；TickCharts 仅 d=0 行填。 |  |
| 10 | `name` | `VARCHAR` | YES | 名称（MAC 120B 尾 44B，GBK）。 |  |
| 11 | `decimal_point` | `SMALLINT` | YES | 小数位/精度（MAC 尾 decimal；价格换算参考；本表价格已是主货币，不据此再缩放）。 |  |
| 12 | `category_raw` | `INTEGER` | YES | MAC 证券分类（尾 category，实测 5；语义 raw）。 |  |
| 13 | `industry_raw` | `INTEGER` | YES | MAC 行业代码（尾 industry，实测 33）。 |  |
| 14 | `pre_close` | `DECIMAL(20,6)` | YES | 昨收：MAC 尾 pre_close；TickCharts 每日=pre_closes[d+5] 对应值。 | MAIN_CURRENCY |
| 15 | `open` | `DECIMAL(20,6)` | YES | 摘要开盘价（MAC 尾 open）。 | MAIN_CURRENCY |
| 16 | `high` | `DECIMAL(20,6)` | YES | 摘要最高价（MAC 尾 high）。 | MAIN_CURRENCY |
| 17 | `low` | `DECIMAL(20,6)` | YES | 摘要最低价（MAC 尾 low）。 | MAIN_CURRENCY |
| 18 | `last_price` | `DECIMAL(20,6)` | YES | 摘要最新/收盘价（MAC 尾 close）。 | MAIN_CURRENCY |
| 19 | `volume` | `BIGINT` | YES | 摘要成交量（规范量单位）：MAC 尾 vol 实测 1,442,767 = 手→A 股×100→144,276,700 股（疑手，MAC-37）；EX 不换算/未校准→NULL。与 md.bar.volume（股）不同源字段，注意勿混。 | VOLUME_UNIT |
| 20 | `amount` | `DECIMAL(24,4)` | YES | 摘要成交额（MAC 尾 amount）。 | MAIN_CURRENCY |
| 21 | `turnover_pct` | `DOUBLE` | YES | 摘要换手率（百分点）：MAC 尾 turnover 原值 0.7434764504432678 即百分比；**不得**取 MacMixin get_symbol_tick_chart 的 ÷10000 错误值（MAC-05）。 | PCT |
| 22 | `avg_price` | `DECIMAL(20,6)` | YES | 摘要均价（MAC 尾 avg）。 | MAIN_CURRENCY |
| 23 | `point_count` | `INTEGER` | YES | 本序列点数/根数：INTRADAY_TICK=实际点数（SymbolTickChart=count；TickCharts=该日 ticks 数；标准/ex=实际点数）；BAR=返回根数 count；INDEX_MOMENTUM=count。 | COUNT |
| 24 | `page_size` | `INTEGER` | YES | TickCharts 每日点数（源 header；当前解析器丢弃→NULL，修复后填）。 | COUNT |
| 25 | `day_count` | `INTEGER` | YES | TickCharts 返回天数（count，实测 5）。 | COUNT |
| 26 | `total_points` | `INTEGER` | YES | TickCharts 总点数（源 header total；当前解析器丢弃→NULL）。 | COUNT |
| 27 | `send_last` | `INTEGER` | YES | TickCharts header send_last（实测 1，语义未确认，原值）。 |  |
| 28 | `query_date` | `DATE` | YES | 请求/回显查询日：SymbolTickChart query_date（YYYYMMDD int）；HistoryTickChart 请求日期；Standard HistoryTickChart 请求日期；TickCharts 无回显→NULL。 |  |
| 29 | `quality` | `VARCHAR` | YES | OK\|PARTIAL\|SUSPECT\|UNVERIFIED\|UNKNOWN_FIELD；MAC 120B 尾在 A 股 OK；EX 未校准→UNVERIFIED；IndexMomentum→UNVERIFIED；TickCharts 多日摘要归到 d=0 为未验证假设（PARTIAL）。 |  |
| 30 | `extra` | `JSON` | YES | 未建模/未确认 header 字段：MAC 尾 vol_unit(实测100.0 语义未确认)、momentum、tail_pad(hex)；SymbolTickChart reserved_flags、ref_price；standard ChartSampling 头部不在此表；TickCharts 仅用到的 pre_closes 不进 extra；标准 TickChart 第二 H / HistoryTickChart m,n 被解析器丢弃（不可得）。 |  |

#### `md.trade_tick`

统一逐笔成交表：quotation.Transaction / HistoryTransaction / HistoryTransactionWithTrans、ex.HistoryTransaction、mac.SymbolTransaction。side 统一为 BUY/SELL/NEUTRAL/AFTER_HOURS/UNKNOWN；seq_in_day=源分页流列表序号（非交易所序号）；ex price(uint32) 与标准/MAC volume 单位未定→质量标记/不产出。

- 主键：`instrument_id, trade_date, source_protocol, batch_id, row_ordinal`
- 分区：`year(trade_date), month(trade_date), trade_date`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场。 |  |
| 3 | `trade_date` | `DATE` | YES | 交易日（历史协议用请求日期；MAC 用 query_date 回显，0→抓取日；实时协议用抓取日）。 |  |
| 4 | `event_at` | `TIMESTAMP` | YES | 成交时刻（交易所当地墙钟）：trade_date + 源时间（标准/ ex 为分钟精度→秒=0；MAC time_sec 为秒精度）。 |  |
| 5 | `event_time_raw` | `INTEGER` | YES | 源时间原值：标准 Transaction/History* 为 minutes（若按分钟编码）；ex 为 minutes；MAC 为 time_sec 秒。便于追溯，不参与键。｜单位审计：标准=自 0 点分钟数（09:25=565），MAC=自 0 点秒（09:25=33,900）→ 保持 UNKNOWN，行级见 time_basis。 | UNKNOWN |
| 6 | `time_basis` | `VARCHAR` | YES | event_time_raw 的行级时间基准：MINUTES_SINCE_MIDNIGHT（quotation.Transaction/HistoryTransaction/HistoryTransactionWithTrans、ex.HistoryTransaction；09:25=565）/ SECONDS_SINCE_MIDNIGHT（mac.SymbolTransaction；09:25=33,900）/ UNKNOWN。规范时间仍用 event_at。 | 单位审计 2026-12-20：标准分钟、MAC 秒；不得把 raw 当同单位。 |
| 7 | `seq_in_day` | `BIGINT` | YES | 日列表序号（0-based）：有分页 start 的源 = start + 批内 row_ordinal（quotation.Transaction/History*/mac.SymbolTransaction；seq_basis='PAGE_OFFSET'）；ex.HistoryTransaction 无 start→NULL（seq_basis='NONE'）。**不是交易所逐笔序号**；跨页合并后按 seq_in_day 排序。 | COUNT |
| 8 | `seq_basis` | `VARCHAR` | YES | seq_in_day 口径：'PAGE_OFFSET'（分页偏移+行号）\|'NONE'（源无偏移，NULL）。 |  |
| 9 | `row_ordinal` | `INTEGER` | YES | 本批响应内 0-based 行序（PK 成分；恒有）。；跨页为整批全局 0-based 连续序（不按页重置），同一响应重放同值；与 batch_id 共同构成响应级幂等键。 |  |
| 10 | `price` | `DECIMAL(20,6)` | YES | 成交价（主货币）：标准 = 累加后的 last_price ÷ 10^decimal_point；MAC = price <f；ex.HistoryTransaction price 为 uint32 且缩放未知（EX-30）→不填 canonical（NULL，raw 入 extra.price_raw，quality=UNVERIFIED）。 | MAIN_CURRENCY |
| 11 | `volume` | `BIGINT` | YES | 成交量（源原值，单位未统一）：标准 vol raw（客户端未换算；疑手，未实测）；MAC volume <I（单位未标定）；ex vol 源单位（按 volume_unit）。不做 ×100；跨源不可直接相加。｜单位审计：标准 0xfc5/0xfb5/0xfc6 与 MAC A 股=手（Σ=1,442,767）；ex.HistoryTransaction 未校准 → 保持 UNKNOWN，行级见 volume_unit/volume_shares。 | UNKNOWN；标准/MAC 逐笔量单位是 open question（QC-26）；待校准后可在视图统一。 |
| 12 | `volume_unit` | `VARCHAR` | YES | 行级成交量单位：LOT（标准 0xfc5/0xfb5/0xfc6、MAC SymbolTransaction A 股）/ SHARE / CONTRACT / UNKNOWN（ex.HistoryTransaction 未校准）。 |  |
| 13 | `volume_multiplier` | `SMALLINT` | YES | volume → volume_shares 乘数：LOT→100，SHARE→1，UNKNOWN→NULL。 |  |
| 14 | `volume_shares` | `BIGINT` | YES | 规范化股/份：仅 multiplier 已知时填写；标准/MAC A 股=Σvol 1,442,767 手×100=144,276,700 股=行情 total。 | SHARE |
| 15 | `side` | `VARCHAR` | YES | 统一方向：'BUY'\|'SELL'\|'NEUTRAL'\|'AFTER_HOURS'\|'UNKNOWN'。映射：0→BUY、1→SELL、2→NEUTRAL、5→AFTER_HOURS（5=盘后：MAC 解析器注释明确；标准/ex 仅外部文档线索、未验证）；其它→UNKNOWN。标准 0xfc5/0xfb5 当前对越界值 IndexError（QC-25）；0xfc6/ ex 的 buy_sell 固定宽度不同。 |  |
| 16 | `side_raw` | `INTEGER` | YES | 源方向原值（buy_sell / bs_flag）；side 的映射依据。 |  |
| 17 | `trade_count` | `BIGINT` | YES | 成交笔数类：quotation.Transaction 的 trans、HistoryTransactionWithTrans 的 num、MAC 的 trade_count；口径/单位未验证（源字段名 trade_count/trans/num），NULL 表示源未提供（HistoryTransaction、ex）。｜单位审计：0xfc5 trans / 0xfc6 num / MAC trade_count 全天均 82,136 笔，逐桶相等 → 笔数 COUNT（high） | COUNT |
| 18 | `source_protocol` | `VARCHAR` | YES | 来源协议 id。 |  |
| 19 | `batch_id` | `VARCHAR` | YES | 观测批次 ID。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 20 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 21 | `quality` | `VARCHAR` | YES | OK\|PARTIAL\|SUSPECT\|UNVERIFIED：标准/ MAC 逐笔量单位未定→PARTIAL；ex.HistoryTransaction price 单位未定→UNVERIFIED；其它见映射 notes。 |  |
| 22 | `extra` | `JSON` | YES | 未建模/未确认字段：标准逐笔 unknown（get_price，语义未知；键 'unknown'）、MAC flag（请求回显 flag，键 'flag'）；ex 的 `_`（4B，疑序号/笔数，被丢弃）；源分页 start/count/total 等批次信息若需随行保存。 |  |

#### `md.unusual_event`

统一异动事件表：quotation.Unusual（0x0563）与 mac.Unusual（0x1237）的 32B 记录归并（time/desc/value/unusual_type/v1..v4/flag/index，MAC 另有名称尾）。0x14 类型受 QC-21 错位影响→SUSPECT，受影响列不产出。

- 主键：`instrument_id, trade_date, source_protocol, batch_id, row_ordinal`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID（标准/MAC 均 MARKET ∈ SZ/SH/BJ）。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场。 |  |
| 3 | `trade_date` | `DATE` | YES | 抓取交易日（协议无日期）。 |  |
| 4 | `event_at` | `TIMESTAMP` | YES | 异动事件时点：trade_date + time(hour, minute_sec//100, minute_sec%100)（标准与 MAC 相同解析）。 |  |
| 5 | `source_index` | `INTEGER` | YES | 源字段 index（序号，实测 0 起；标准/MAC 均有）。 | COUNT |
| 6 | `unusual_type` | `INTEGER` | YES | 异动类型原始码（0x03..0x1e 等；见 help.unpack_by_type）。 |  |
| 7 | `type_desc` | `VARCHAR` | YES | 源生成中文描述（unpack_by_type desc）；0x14 行受 QC-21 错位影响→NULL（quality=SUSPECT）；未知类型为空串。 |  |
| 8 | `value_text` | `VARCHAR` | YES | 源生成展示值（unpack_by_type value，如 '71.87/64.00'）；0x14 行受 QC-21 影响→NULL；其它为格式化字符串（不做数值化冒充）。 |  |
| 9 | `v1` | `INTEGER` | YES | unpack_by_type 第 1 值（<B；某些类型为子类型编码、某些为数值低位）。 |  |
| 10 | `v2` | `DOUBLE` | YES | unpack_by_type 第 2 值（<f）；0x14 行原解析被 data[1:10] 错位覆盖→不产出（NULL）；其余按源值（不同 type 含义不同，单位未知）。 | UNKNOWN |
| 11 | `v2_unit` | `VARCHAR` | YES | v2 的行级单位（按 unusual_type 多态）：RATIO（0x04/0x06/0x07/0x08/0x09/0x0a/0x16/0x1d/0x1e 及 0x0b 的倍）/ MAIN_CURRENCY（0x13/0x14 当时价）/ UNKNOWN。 | 单位审计：v2 同一列跨 type 含义不同，保持 v2 raw UNKNOWN；按 type 填本列。 |
| 12 | `v3_unit` | `VARCHAR` | YES | v3 的行级单位（按 unusual_type）：LOT（0x14 封单量；与 Auction unmatched 绝对值逐项相等）/ RATIO（0x0b）/ UNKNOWN（0x13 等）。 |  |
| 13 | `v4_unit` | `VARCHAR` | YES | v4 的行级单位：当前一律 UNKNOWN（0x14 为 66–75 小整数，0x13 全 0，量纲未定；不要当金额/数量）。 |  |
| 14 | `v2_ratio` | `DOUBLE` | YES | 类型化投影：v2 为小数比率（0x04/0x06/0x07/0x08/0x09/0x0a/0x16/0x1d/0x1e；×100 得百分点）；0x0b 的 v2 是“倍”亦落此列（RATIO）。其他 type NULL。 | RATIO；非重复：v2 raw 仍保留其原始多态值；本列为按 type 的规范投影。 |
| 15 | `v3_ratio` | `DOUBLE` | YES | 类型化投影：v3 为小数比率（仅 0x0b；×100=%；0x15 的 v3 量纲不明暂不填）。其他 type NULL。 | RATIO |
| 16 | `v2_price` | `DECIMAL(20,6)` | YES | 类型化投影：v2 为主货币价格（0x13/0x14 当时价，实测=当时价，CNY/股）；其他 type NULL。 | MAIN_CURRENCY |
| 17 | `v3_volume_lots` | `BIGINT` | YES | 类型化投影：v3 为封单量（手，仅 0x14；与 0x056A unmatched 绝对值逐项相等：201,468 / 10,939 / 64）；0x13 暂不填。其他 type NULL。 | LOT |
| 18 | `v3` | `DOUBLE` | YES | unpack_by_type 第 3 值（<f）；0x14 同上 NULL。 | UNKNOWN |
| 19 | `v4` | `BIGINT` | YES | unpack_by_type 第 4 值（<I 无符号整数；不是 float）。 | UNKNOWN |
| 20 | `flag_raw` | `INTEGER` | YES | 源字段 flag（1B，语义未知，原值）。 |  |
| 21 | `name` | `VARCHAR` | YES | 证券名称：MAC Unusual 文本尾（GBK，逗号分隔按行赋名；空尾时首行可能为 ''）；标准 Unusual 无名称→NULL。 |  |
| 22 | `source_protocol` | `VARCHAR` | YES | 来源协议 id。 |  |
| 23 | `batch_id` | `VARCHAR` | YES | 观测批次 ID。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 24 | `row_ordinal` | `INTEGER` | YES | 本批响应内 0-based 行序（PK 成分；name 文本按此对齐）。；跨页为整批全局 0-based 连续序（不按页重置），同一响应重放同值；与 batch_id 共同构成响应级幂等键。 |  |
| 25 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 26 | `quality` | `VARCHAR` | YES | OK：普通类型；SUSPECT：unusual_type=0x14（QC-21 错位，v2/v3/type_desc/value_text 不可信/置 NULL）；UNVERIFIED：未知 type（desc/value 空）。 |  |
| 27 | `extra` | `JSON` | YES | 未建模/未确认：标准 r+8/r+10/z(2B) 与 MAC unknown1/unknown2/z 被解析器丢弃（不可得）；如源修复暴露则入此；批次 start/count 上下文。 |  |

#### `md.volume_profile`

成交分布（VolumeProfile 0x051A）的价位档：count 档 (price, vol, buy, sell)。**继承源类名但现状不可当正常价位分布用**：QC-01/QC-03 使价位编码/累计与头部价格不可信；canonical price=NULL、quality=SUSPECT，仅 volume/buy/sell 原值保留待校准。

- 主键：`instrument_id, trade_date, source_protocol, batch_id, level_index`
- 分区：`year(trade_date), month(trade_date), trade_date`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID。 |  |
| 2 | `market_key` | `VARCHAR` | YES | 规范市场。 |  |
| 3 | `trade_date` | `DATE` | YES | 抓取交易日（协议无日期）。 |  |
| 4 | `level_index` | `INTEGER` | YES | 价位档序号（0-based，响应顺序）。 | COUNT |
| 5 | `price` | `DECIMAL(20,6)` | YES | 价位：解析器输出 start_price 累计值（`start_price += price`）。QC-03 表明首档后编码/累计假设疑错（实测 4294967295 级别溢出）→canonical 不产出（NULL）；解析器输出保留在 extra.parsed_price；源修复前整行 quality=SUSPECT。 | MAIN_CURRENCY |
| 6 | `volume` | `BIGINT` | YES | 该价位成交量（源 get_price int 原值；单位未确认）。解析器未受 price 变量覆盖影响。｜单位审计：000001 Σvol=1,442,767=行情 raw vol（手）；600519/601318 同样精确 → 手（high） | LOT |
| 7 | `buy_volume` | `BIGINT` | YES | 该价位主动买量（源 buy get_price 原值；单位未确认）。｜单位审计：与 vol 同源同尺度，Σbuy=601,480；买+卖常为 vol 90–98%（medium；保留 quality=PARTIAL/SUSPECT 注记，不能倒推总量） | LOT |
| 8 | `sell_volume` | `BIGINT` | YES | 该价位主动卖量（源 sell get_price 原值；单位未确认）。｜单位审计：与 vol 同源同尺度，Σsell=488,760（medium；保留 quality 注记） | LOT |
| 9 | `source_protocol` | `VARCHAR` | YES | 来源协议 id（quotation.VolumeProfile）。 |  |
| 10 | `batch_id` | `VARCHAR` | YES | 观测批次 ID。；规格：observed_at 用 UTC ISO-8601 微秒精度（如 2026-12-18T07:00:00.123456Z）嵌入，同一响应重放同 batch_id；跨页响应必须整批统一 batch_id，row_ordinal 全局 0-based 递增（不得每页重置）；同秒同指纹重复调用须保证微秒/序列不同，避免 PK 撞键。 |  |
| 11 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；行情/事件时点见 quote_at / event_at / bar_time。 |  |
| 12 | `quality` | `VARCHAR` | YES | SUSPECT：源 QC-01（循环变量 price 覆盖）+ QC-03（价位增量符号/累计）→价位不可用；volume/buy/sell 原值可选但未校准。默认视图排除。 |  |
| 13 | `extra` | `JSON` | YES | 未建模/未确认：parsed_price（解析器 start_price 值，用于取证/复算）、原始 4×get_price 增量若修复解析器后暴露、头部 unknown H（解析器丢弃）。 |  |

### ops · 运维治理

#### `ops.dataset_manifest`

数据集清单/提交清单：把 Parquet 文件与 schema 版本、run、行数、哈希、分区绑定，支持可复现读取/回滚/校验。由入库/compaction 写入（ops.manual/ops 派生），不来自行情协议。

- 主键：`manifest_id`
- 分区：—
- 现有行数：1,518

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `manifest_id` | `VARCHAR` | YES | 确定性主键：{dataset}:{snapshot_id}:{file_path 的短哈希或相对路径slug}。 |  |
| 2 | `dataset` | `VARCHAR` | YES | 数据集/规范表名（如 md.quote_snapshot、ref.instrument_observation）。 |  |
| 3 | `snapshot_id` | `VARCHAR` | YES | 逻辑快照/版本 ID（如批次时刻 `2026-12-19T23:00:00Z` 或 run 批次号）；同 dataset 的提交批次。 |  |
| 4 | `partition_key` | `VARCHAR` | YES | 分区键名（单列分区，如 trade_date、year(snapshot_at)；无分区 NULL）。 |  |
| 5 | `partition_value` | `VARCHAR` | YES | 单列分区值（文本形式，如 '2026-12-19'）；多列或复杂分区用 partition_values。 |  |
| 6 | `partition_values` | `JSON` | YES | 分区值映射（如 {"year(snapshot_at)": 2026}）；无分区 NULL。 |  |
| 7 | `file_path` | `VARCHAR` | YES | 相对数据根目录的文件路径（如 ref/instrument_observation/year=2026/part-000.parquet）。 |  |
| 8 | `file_format` | `VARCHAR` | YES | 文件格式：parquet / jsonl / csv / duckdb 等。 |  |
| 9 | `row_count` | `BIGINT` | YES | 该文件行数。 |  |
| 10 | `byte_size` | `BIGINT` | YES | 该文件字节数。 |  |
| 11 | `content_sha256` | `VARCHAR` | YES | 该文件字节的 sha256（不可变内容指纹）。 |  |
| 12 | `schema_version` | `VARCHAR` | YES | 写入时的 schema 版本（对应 ops.schema_version.schema_version）。 |  |
| 13 | `run_id` | `VARCHAR` | YES | 产出该文件的 ingest run（FK→ops.ingest_run.run_id）。 |  |
| 14 | `committed_at` | `TIMESTAMP` | YES | 提交/可见时刻（UTC）；未提交的临时文件不登记。 |  |
| 15 | `is_current` | `BOOLEAN` | YES | 是否当前生效版本（同一 dataset 的最新完整 snapshot）；历史版本 false 以便回滚。 |  |
| 16 | `producer` | `VARCHAR` | YES | 产出组件（如 `ingest.quotation_misc`、`compaction`、`ops.manual`）。 |  |
| 17 | `notes` | `VARCHAR` | YES | 备注（行数校验、压缩、来源等）。 |  |
| 18 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ops.file_asset`

远端文件资产：Meta/FileList 的声明大小/hash/未知字节 + Download/Block/FileDownload 的实际字节、sha256、内容寻址本地路径与分片清单。二进制保真：只接受原始响应字节（RAW_EXACT）；MAC FileDownload 的 GBK replace 文本（LOSSY）不得入本地资产。

- 主键：`asset_id`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `asset_id` | `VARCHAR` | YES | 确定性主键：{source_protocol}:{remote_path}:{content_version}；如 quotation.Meta:block.dat:META:<hash>、quotation.Block:block.dat:SHA256:<hex>、mac.FileDownload:iwshop/0_000001.htm:SHA256:<hex>。 |  |
| 2 | `source_protocol` | `VARCHAR` | YES | 来源协议：quotation.Meta / quotation.Download / quotation.Block / ex.Meta / ex.Download / mac.FileList / mac.FileDownload。 |  |
| 3 | `remote_path` | `VARCHAR` | YES | 服务器文件名/路径（file_name/filename 原样；含 GBK 编码后的字符；如 block.dat、iwshop/0_000001.htm、tdxhy.cfg）。 |  |
| 4 | `asset_kind` | `VARCHAR` | YES | 资产类别：BLOCK_FILE（block.dat/block_zs.dat/block_fg.dat/block_gn.dat）/ F10_FILE（公司资料文件）/ TEXT_FILE（get_text_file 等文本）/ OTHER_FILE / UNKNOWN。 |  |
| 5 | `content_version` | `VARCHAR` | YES | 内容版本键：完整文件为 `SHA256:{actual_sha256}`；仅元数据为 `META:{meta_hash_raw 或 'NOHASH:'+meta_size}`。与 remote_path 组成版本键。 |  |
| 6 | `meta_size_bytes` | `BIGINT` | YES | 元数据声明文件总大小：quotation/ex.Meta.size 或 mac.FileList.size（字节）。 |  |
| 7 | `meta_hash_raw` | `VARCHAR` | YES | 元数据 hash 原样：quotation/ex.Meta 的 32B 原始字节 → hex（RAW_BYTES_HEX）；mac.FileList 的 32B ASCII → 字符串（ASCII_HEX）。 |  |
| 8 | `meta_hash_encoding` | `VARCHAR` | YES | hash 编码形态：RAW_BYTES_HEX / ASCII_HEX / UNKNOWN。 |  |
| 9 | `meta_hash_algorithm` | `VARCHAR` | YES | hash 算法：UNKNOWN（未证实；mac FileList 实测 32 字符 hex 形似 MD5 但未确认，不写死 MD5）。 |  |
| 10 | `meta_unknown_hex` | `JSON` | YES | Meta 的未知字节：{unknown1_hex, unknown2_hex}（各 1B）；mac.FileList 用 meta_flag_raw/meta_payload。 |  |
| 11 | `meta_flag_raw` | `SMALLINT` | YES | mac.FileList.flag（有符号 b，实测 1；语义未证实）。 |  |
| 12 | `actual_size_bytes` | `BIGINT` | YES | 实际收到的原始字节数（所有 chunk 拼接后的 len；RAW_EXACT 时可信）。 |  |
| 13 | `actual_sha256` | `VARCHAR` | YES | 实际原始字节的 sha256；仅 bytes_fidelity='RAW_EXACT' 时填写（本地内容寻址主校验）。 |  |
| 14 | `bytes_fidelity` | `VARCHAR` | YES | 字节保真等级：RAW_EXACT（从响应 data 原始字节拼接，未经任何文本解码）/ LOSSY_GBK_REPLACE（仅得到 parser decode('gbk', errors='replace') 的 str，二进制必损坏）/ UNKNOWN。 |  |
| 15 | `local_path` | `VARCHAR` | YES | 本地内容寻址文件路径（如 data/ops/files/{sha256[:2]}/{sha256}.bin）；仅 RAW_EXACT 可填，LOSSY 必须 NULL。 |  |
| 16 | `download_status` | `VARCHAR` | YES | 下载状态：METADATA_ONLY（仅观测到 Meta/FileList）/ DOWNLOADED（完整 RAW_EXACT）/ CHUNK_INCOMPLETE（分片中断或 size 异常）/ LOSSY_ONLY（仅有 GBK replace 后文本，不可作为二进制资产）/ FAILED。 |  |
| 17 | `integrity_status` | `VARCHAR` | YES | 完整性核对：NOT_CHECKED / OK（actual_size 与 meta_size 一致且（如可比）hash 一致）/ SIZE_MISMATCH / HASH_MISMATCH / HASH_ALGORITHM_UNVERIFIED（算法未知，只能保留 hash 比对）/ CHUNK_ANOMALY（声明 size≠实际 len 或零长分片）。 |  |
| 18 | `chunk_manifest` | `JSON` | YES | 分片清单（数组）：[{chunk_no, start, requested_size, declared_size, actual_len, sha256, zero_length, response_index, note}]；覆盖 quotation.Download/Block、ex.Download、mac.FileDownload 的每次响应，便于重放/定位短包/错位。 |  |
| 19 | `meta_payload` | `JSON` | YES | 元数据/响应原始字段与未读字节：Meta {size,hash_value_hex,unknown1_hex,unknown2_hex,response_len}；mac.FileList {offset,size,flag,hash,trailing_hex}；mac.FileDownload {index,size} 回显；quotation.Download {size} 声明。 |  |
| 20 | `observed_at` | `TIMESTAMP` | YES | 元数据/首批观测时刻（UTC）。 |  |
| 21 | `fetched_at` | `TIMESTAMP` | YES | 文件内容抓取完成时刻（UTC）；仅元数据为 NULL。 |  |
| 22 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 23 | `notes` | `VARCHAR` | YES | 备注（截断、空文件、hash 未校验等）。 |  |
| 24 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ops.ingest_conflict`

源间/源内冲突登记：保留所有候选值与采纳规则，不静默覆盖。典型：F10 文件名编码 bug、block 文件 size/hash 不符、board 名称不一致、SymbolBelongBoard 请求与行内 symbol 不一致、goods_type=0 错映、Web setcode 冲突、MAC 数值 market 歧义。

- 主键：`conflict_id`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `conflict_id` | `VARCHAR` | YES | 确定性主键：{target_table}:{sha1(target_key+rule)[:16]}。 |  |
| 2 | `target_table` | `VARCHAR` | YES | 冲突影响的目标表（如 ref.instrument、ref.board_member、fund.f10_category、ops.file_asset）。 |  |
| 3 | `target_key` | `VARCHAR` | YES | 目标行的自然键字符串（如 `CN.SZ.000001`、`TDX.881432\|CN.SZ.000001\|BELONG_BOARD`、`quotation.Meta:block.dat`）。 |  |
| 4 | `conflict_rule` | `VARCHAR` | YES | 冲突规则：NAME_MISMATCH / SIZE_MISMATCH / HASH_MISMATCH / HASH_ALGORITHM_UNVERIFIED / F10_FILENAME_ENCODING / F10_LENGTH_MISMATCH / BELONG_SYMBOL_MISMATCH / EX_GOODS_TYPE_ZERO / BOARD_NAME_SOURCE_DISAGREEMENT / MAC_MARKET_AMBIGUITY / WEB_SETCODE_CONFLICT / FIELD_VALUE_DISAGREEMENT。 |  |
| 5 | `winner_source` | `VARCHAR` | YES | 被采纳的来源协议（或 'POLICY'/'UNRESOLVED'）。 |  |
| 6 | `winner_value` | `VARCHAR` | YES | 被采纳的值（文本化；结构化候选值见 values）。 |  |
| 7 | `loser_source` | `VARCHAR` | YES | 未采纳的来源协议。 |  |
| 8 | `loser_value` | `VARCHAR` | YES | 未采纳的值（文本化）。 |  |
| 9 | `values` | `JSON` | YES | 全部候选值及来源：[{source_protocol, value, observed_at, raw}]；用于人工复核。 |  |
| 10 | `resolution` | `VARCHAR` | YES | 处置：PREFER_WINNER / KEEP_BOTH（如观测表并存）/ UNRESOLVED（待人工）/ ACCEPTED_SOURCE（确认源端即如此）/ DROPPED（丢弃异常值）。 |  |
| 11 | `status` | `VARCHAR` | YES | 状态：OPEN / RESOLVED / ACCEPTED。 |  |
| 12 | `detected_at` | `TIMESTAMP` | YES | 发现时刻（UTC）。 |  |
| 13 | `resolved_at` | `TIMESTAMP` | YES | 解决时刻（UTC）；OPEN 时 NULL。 |  |
| 14 | `run_id` | `VARCHAR` | YES | 发现/记录该冲突的 ingest run（FK→ops.ingest_run.run_id）。 |  |
| 15 | `notes` | `VARCHAR` | YES | 备注/处理人/依据。 |  |
| 16 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ops.ingest_run`

入库血缘：run 参数、状态、行数、水位、内容哈希、目标表、schema/代码版本与错误信息。所有 ops 观测表与 ref.observation/board_member 通过 ingest_run_id 回指本表。

- 主键：`run_id`
- 分区：`dataset`
- 现有行数：16,858

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `run_id` | `VARCHAR` | YES | 确定性可读 run ID：如 `{dataset}.{source_protocol}.{started_at_utc:%Y%m%dT%H%M%SZ}.{seq}`；全局唯一。 |  |
| 2 | `dataset` | `VARCHAR` | YES | 本 run 的主数据集/目标表（如 md.quote_snapshot、ref.instrument_observation、ops.file_asset；跨表时填主表并在 target_tables 列全）。 |  |
| 3 | `source_protocol` | `VARCHAR` | YES | 本 run 调用的来源协议（FK→ref.source_protocol.protocol_id；多协议批次可填主协议并在 params 列全）。 |  |
| 4 | `job_name` | `VARCHAR` | YES | 作业/管道名（如 `ingest.quotation_misc`、`download.block`）。 |  |
| 5 | `status` | `VARCHAR` | YES | run 状态：RUNNING / SUCCESS / PARTIAL（部分行失败/短读）/ FAILED / CANCELLED。 |  |
| 6 | `started_at` | `TIMESTAMP` | YES | 开始时刻（UTC）。 |  |
| 7 | `finished_at` | `TIMESTAMP` | YES | 结束时刻（UTC）；RUNNING 时为 NULL。 |  |
| 8 | `watermark_at` | `TIMESTAMP` | YES | 本 run 数据的逻辑水位（如抓取批次时刻 snapshot_at / 交易日 00:00）；用于增量与补数判断，可空。 |  |
| 9 | `rows_read` | `BIGINT` | YES | 读取/解析到的源行数（含被拒行）。 |  |
| 10 | `rows_written` | `BIGINT` | YES | 写入 canonical 表（含 upsert）的行数。 |  |
| 11 | `rows_rejected` | `BIGINT` | YES | 被拒绝/丢弃的行数（校验失败、无法配对等）；对应冲突/错误在 notes 或 ops.ingest_conflict。 |  |
| 12 | `content_sha256` | `VARCHAR` | YES | 可选：本 run 产出文件集合/批次的聚合哈希（与 ops.dataset_manifest 对齐；仅采集/导出 run 填写）。 |  |
| 13 | `params` | `JSON` | YES | 请求参数/抓取上下文（如 {market,start,count,page}、{filename}、{board_type}、{symbol}）；用于重放与解释源端分支。 |  |
| 14 | `target_tables` | `VARCHAR[]` | YES | 本 run 写入的全部 canonical 表（如 ['ref.instrument','ref.instrument_observation']）。 |  |
| 15 | `schema_version` | `VARCHAR` | YES | 写入时的 schema 版本（对应 ops.schema_version.schema_version；可空）。 |  |
| 16 | `code_version` | `VARCHAR` | YES | 采集/解析代码版本（git commit 或包版本）。 |  |
| 17 | `host` | `VARCHAR` | YES | 执行主机/worker 标识。 |  |
| 18 | `error_code` | `VARCHAR` | YES | 失败/部分失败的错误码（如 STRUCT_ERROR、GBK_DECODE_ERROR、SIZE_MISMATCH、TIMEOUT）。 |  |
| 19 | `error_message` | `VARCHAR` | YES | 错误信息摘要（不落敏感内容）。 |  |
| 20 | `notes` | `VARCHAR` | YES | 备注（重试次数、跳过的协议分支等）。 |  |
| 21 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ops.raw_payload`

未解析/原样透传/实验/解析失败/被丢弃响应的原始负载仓库：payload_bytes 保真原始字节，parsed_fields 保留已解析但未知的字段，schema_hint 记录候选布局（不据此建业务列）。TodoB/TodoFDE/f264b/f26ac/f26ad/f26ae/f26b1/F23F6/f2488/Table/TableDetail/KlineOffset 等主要落这里；公告 had≠1 与 UpgradeTip had≠1 的未读字节也落这里。

- 主键：`raw_id`
- 分区：`parse_outcome, source_protocol`
- 现有行数：95,093

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `raw_id` | `VARCHAR` | YES | 确定性主键：{source_protocol}:{observed_at:%Y%m%dT%H%M%S}:{raw_seq}:{payload_sha256 前12位}（可读、可复现）。 |  |
| 2 | `source_protocol` | `VARCHAR` | YES | 来源协议（如 quotation.TodoB、quotation.TodoFDE、quotation.f264b、quotation.f26ac、quotation.f26ad、quotation.f26ae、quotation.f26b1、quotation.Announcement、quotation.UpgradeTip、ex.Table、ex.TableDetail、ex.F23F6、ex.f2488、mac.KlineOffset、mac.SymbolBelongBoard 非 9/13 列行）。 |  |
| 3 | `observed_at` | `TIMESTAMP` | YES | 捕获时刻（UTC）。 |  |
| 4 | `raw_seq` | `INTEGER` | YES | 同 run 内同协议的第几个原始响应（0-based）。 |  |
| 5 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 6 | `request_context` | `JSON` | YES | 请求上下文（用于重放/解释）：如 {market, start, count}（F2562/GoodsList）、{market, code, arg0..}（f2488）、{start, mode}（Table/TableDetail）、{offset, count}（KlineOffset）、{market, symbol}（SymbolBelongBoard）；固定请求为 {}。 |  |
| 7 | `request_template_id` | `VARCHAR` | YES | 固定/模板请求标识：如 todoB:280B、todoFDE:empty、f264b:2B、f26ac:44B、f26ad:96B、f26ae:2B、f26b1:3B、f23f6:(0,0,500)、exTable:126B、tableDetail:126B。 |  |
| 8 | `request_body_hex` | `VARCHAR` | YES | 请求 body 字节 hex（仅非敏感固定请求；f26ad 含硬编码 17B token 疑似凭据 → 必须 NULL，不落明文）。 |  |
| 9 | `request_body_sha256` | `VARCHAR` | YES | 请求 body 的 sha256（用于模板/去重/审计；不泄露明文）。 |  |
| 10 | `payload_bytes` | `BLOB` | YES | 原始响应 data 原样字节（二进制保真；小包内联，超大包可只存 blob_path）。不得存 GBK 解码后的 str 作为字节内容。 |  |
| 11 | `payload_sha256` | `VARCHAR` | YES | payload_bytes 的 sha256（原始字节指纹；去重/校验）。 |  |
| 12 | `payload_len` | `INTEGER` | YES | 原始响应字节长度 len(data)。 |  |
| 13 | `parsed_fields` | `JSON` | YES | parser 已解析但语义未知/半解析字段的 JSON 化保留：TodoFDE `{unknown:[u1,u2,u4hex]}`；KlineOffset `{total,returned}`；其它 NULL。字节→hex、枚举→值，键用源名。 |  |
| 14 | `schema_hint` | `JSON` | YES | 候选布局/位宽备忘（仅实验记录，不据此建业务列）：TodoFDE {u1:<I@0,u2:<H@4,u3:165s@6 dropped,u4:16s@171}；F23F6 {header:<IH, row:34B <B8sB12H}；f2488 {header:<B35sH, row:16B <I6H}；ex.Table/TableDetail {intended offsets..., fatal unpack @32:35 <HBB}；KlineOffset {35B row <B6s16s4s+8B}。 |  |
| 15 | `status` | `VARCHAR` | YES | 原始负载状态：RAW_OPAQUE（无解析，原样透传）/ RAW_PARSED_FALLBACK（有未知语义的半解析字段，保留 parsed_fields）/ RAW_CANDIDATE（实验性候选布局，仅 schema_hint）/ PARSE_FAILED（parser 抛错；需 transport 原始帧）/ DROPPED_BY_PARSER（parser 返回 None 或丢弃未读字节）。 |  |
| 16 | `parse_outcome` | `VARCHAR` | YES | 解析结果：RAW_RETURNED（原样返回 bytes）/ PARSED_UNKNOWN（只解出 unknown 字段）/ NONE_RETURNED（return None）/ ERROR（异常）/ PARTIAL。 |  |
| 17 | `error_type` | `VARCHAR` | YES | 解析异常类型（如 struct.error、ValueError、UnicodeDecodeError）；无异常 NULL。 |  |
| 18 | `error_message` | `VARCHAR` | YES | 解析异常信息（截断至合理长度）。 |  |
| 19 | `related_table` | `VARCHAR` | YES | 若同一响应另有部分字段进入其它 canonical 表，记录表名（如 mac.KlineOffset→ref.instrument_observation、mac.SymbolBelongBoard→ref.board_member）；仅原始负载则为 NULL。 |  |
| 20 | `related_key` | `VARCHAR` | YES | 关联行键（如 observation 的 source_row_key 或 symbol+market）。 |  |
| 21 | `blob_path` | `VARCHAR` | YES | 大包外置时内容寻址路径（如 ops/raw/{sha256[:2]}/{sha256}.bin）；内联时为 NULL。 |  |
| 22 | `notes` | `VARCHAR` | YES | 备注（未读尾部、丢弃字段、敏感字段处理等）。 |  |
| 23 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |
| 24 | `msg_id` | `INTEGER` | YES | 当前 Parquet 导出附加列：从 request_context.tdx_msg_id 解析的消息号，供 C++ 回放加载使用（仅 Parquet）。 | derived convenience column; Parquet only |

#### `ops.schema_version`

Schema 版本登记：列定义快照、DDL 哈希、分区/排序键、生效/停用时间与兼容范围；配合 ops.dataset_manifest 解释历史文件用哪版 schema 读取。

- 主键：`table_name, schema_version`
- 分区：—
- 现有行数：13

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `table_name` | `VARCHAR` | YES | canonical 表名（如 ref.instrument_observation）；DDL 版本按表管理（列变更/分区变更）。 |  |
| 2 | `schema_version` | `VARCHAR` | YES | 版本号（建议 `v1`、`v2` 或日期版本 `2026-12-19.1`；同表内单调递增）。 |  |
| 3 | `columns` | `JSON` | YES | 该版本的列定义数组：[{name,type,nullable,unit,description}]（与 parts/*.json 的 fields 对齐）。 |  |
| 4 | `ddl_sha256` | `VARCHAR` | YES | 由该 columns 生成的 CREATE TABLE DDL 规范文本的 sha256（检测漂移）。 |  |
| 5 | `partition_by` | `VARCHAR[]` | YES | 分区表达式列表（如 ['year(snapshot_at)']）。 |  |
| 6 | `sort_by` | `VARCHAR[]` | YES | 排序键列表。 |  |
| 7 | `effective_at` | `TIMESTAMP` | YES | 该版本生效时刻（UTC）。 |  |
| 8 | `retired_at` | `TIMESTAMP` | YES | 该版本停用时刻（UTC）；当前版本 NULL。 |  |
| 9 | `is_current` | `BOOLEAN` | YES | 是否当前生效版本（每 table_name 最多一个 true）。 |  |
| 10 | `compatible_from` | `VARCHAR[]` | YES | 可向后兼容的旧版本列表（只增列/兼容类型变更）；破坏性变更需新主版本且填 []。 |  |
| 11 | `run_id` | `VARCHAR` | YES | 引入该版本的发布 run（可空；FK→ops.ingest_run.run_id）。 |  |
| 12 | `description` | `VARCHAR` | YES | 版本说明（新增/变更/弃用列）。 |  |
| 13 | `notes` | `VARCHAR` | YES | 备注（迁移脚本路径、审批记录等）。 |  |
| 14 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ops.server_observation`

服务端观测统一表：登录/服务器信息/心跳/MAC ServerInfo + 公告/升级提示。常见可查询字段（标题/作者/正文/生效期/服务器时间/名称）提升为列，协议特有与未知字段统一进 payload JSON；不另建 ops.server_event（公告即 observation_kind 取值）。

- 主键：`source_protocol, observed_at, observation_seq`
- 分区：`year(observed_at), month(observed_at)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `source_protocol` | `VARCHAR` | YES | 来源协议：quotation.Login / quotation.Info / quotation.HeartBeat / quotation.Announcement / quotation.UpgradeTip / quotation.ExchangeAnnouncement / ex.Login / ex.Info / mac.ServerInfo。 |  |
| 2 | `observed_at` | `TIMESTAMP` | YES | 实际抓取时刻（UTC）。 |  |
| 3 | `observation_seq` | `SMALLINT` | YES | 同一 ingest run 内同协议的观测序号（0-based）；同一响应多条记录时也用它（当前均为 1 响应 1 行）。 |  |
| 4 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 5 | `client_context` | `VARCHAR` | YES | 客户端上下文：STANDARD_A_SHARE（quotation.*）/ EXTENDED（ex.*）/ MAC_A_SHARE（MacStandardClient）/ MAC_EXTENDED（MacExtendedClient）/ UNKNOWN。MAC 数值/时段市场归因依赖它。 |  |
| 6 | `observation_kind` | `VARCHAR` | YES | 观测种类：LOGIN / SERVER_INFO / HEARTBEAT / MAC_SERVER_INFO / EXCHANGE_ANNOUNCEMENT / ANNOUNCEMENT / UPGRADE_TIP。 |  |
| 7 | `had_raw` | `SMALLINT` | YES | Announcement / UpgradeTip 的分支字节 had 原值（B；仅 0x01 解析正文）；其它协议 NULL。 |  |
| 8 | `title` | `VARCHAR` | YES | 公告标题（quotation.Announcement.title，GBK 严格解码，NUL 未清洗）；其它协议 NULL。 |  |
| 9 | `author` | `VARCHAR` | YES | 公告作者（quotation.Announcement.author）；其它协议 NULL。 |  |
| 10 | `body` | `VARCHAR` | YES | 正文/消息：quotation.Announcement.content（GBK 严格）；quotation.UpgradeTip.msg（仅 had==1，GBK ignore + 去 NUL）；quotation.ExchangeAnnouncement.content（data[1:]，GBK 严格，整段不拆分）；其它协议 NULL。 |  |
| 11 | `tips` | `VARCHAR` | YES | 升级提示 tips（quotation.UpgradeTip，50B，GBK 严格，去 NUL）；其它协议 NULL。 |  |
| 12 | `link` | `VARCHAR` | YES | 升级提示 link（quotation.UpgradeTip，120B，GBK 严格，去 NUL）；其它协议 NULL。 |  |
| 13 | `expire_date` | `DATE` | YES | 公告失效日（quotation.Announcement.expire_date，源 YYYYMMDD；非法日期会 ValueError、无“0=永久”分支）；其它协议 NULL。 |  |
| 14 | `server_time` | `TIMESTAMP` | YES | 服务端时间（墙钟）：quotation.Login.date_time / quotation.Info.time_now / ex.Login.date_time / ex.Info.time_now；时区见 server_time_tz（EX 未证实 → NULL）。不写 trade_date。 |  |
| 15 | `server_time_tz` | `VARCHAR` | YES | server_time 的时区：STANDARD_A_SHARE → 'Asia/Shanghai'（惯例）；EXTENDED → NULL（未证实）。 |  |
| 16 | `server_date` | `DATE` | YES | 服务端声明的“今日”交易日（仅 mac.ServerInfo date1→today；其它协议 NULL）。同时写入 ref.trading_day。 |  |
| 17 | `server_name` | `VARCHAR` | YES | 服务器名：quotation.Login.server_name（22B）、ex.Login.server_name（21B）、ex.Info.name（30B）；quotation.Info 无此字段（用 service_info）。 |  |
| 18 | `server_version` | `VARCHAR` | YES | 服务端版本（ex.Info.version，29B）。 |  |
| 19 | `server_sign` | `VARCHAR` | YES | 服务端签名：quotation.Info.server_sign（20B）/ ex.Info.server_sign（13B）；语义未证实。 |  |
| 20 | `server_sign2` | `VARCHAR` | YES | ex.Info.server_sign2（13B）；语义未证实。 |  |
| 21 | `service_info` | `VARCHAR` | YES | 服务说明：quotation.Info.info（55B）/ ex.Info.info（25B）。 |  |
| 22 | `service_content` | `VARCHAR` | YES | 服务内容/公告性文本：quotation.Info.content（255B）；其它协议 NULL。 |  |
| 23 | `service_desc` | `VARCHAR` | YES | 服务描述：ex.Login.desc（151B）；其它协议 NULL。 |  |
| 24 | `web_site` | `VARCHAR` | YES | 官网地址：quotation.Login.web_site（64B）。 |  |
| 25 | `category` | `VARCHAR` | YES | 服务器分类：quotation.Login.category（30B，如 '#通达信' 仅历史线索）。 |  |
| 26 | `ip` | `VARCHAR` | YES | 服务器 IP/地址：ex.Login.ip（52B）。 |  |
| 27 | `delay_raw` | `BIGINT` | YES | quotation.Info.delay / ex.Info.delay（maybe_delay，I）原值；单位/语义未证实。 |  |
| 28 | `heartbeat_value_raw` | `BIGINT` | YES | quotation.HeartBeat.date（data[6:10] I）原值；语义未证实（历史线索疑 YYYYMMDD，未转日期）。 |  |
| 29 | `payload` | `JSON` | YES | 完整 parser 返回对象的 JSON 化（未知字段/数组/hex/时段时间等，键用源字段名）：含 unknown1/2/3、unknown（ex.Login u1..u8）、session_state/session_flag/server_params/extra_reserved 等；mac.ServerInfo 的 count/flags/tag/ts1/sessions_1/sessions_2/flag/ts2/ts3/market_param_1/2/extra 全量。 |  |
| 30 | `raw_sha256` | `VARCHAR` | YES | 可选：原始响应帧 data 的 sha256（与 ops.raw_payload.payload_sha256 对齐；未采集原始帧时为 NULL）。 |  |
| 31 | `notes` | `VARCHAR` | YES | 备注（解析失败、截断、语义未证实等）。 |  |
| 32 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

### ref · 参考数据

#### `ref.board`

板块/主题主数据：命名空间、board_id、类型（含原始类型与命名空间）、名称、ICFQS setcode、block 文件来源、最近领涨标的。TDX 与 ICFQS 是两套命名空间，不把板块塞进 ref.instrument。

- 主键：`board_id`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `board_id` | `VARCHAR` | YES | 规范板块 ID：TDX.{board_code}（BoardList/SymbolBelongBoard 的 board_symbol，如 TDX.881432）；TDX.BLK.{file_stem}.{block_type_raw}.{block_name}（block 文件无数字代码时的确定性合成 ID）；ICFQS.{setcode}.{code}（setcode 1/2/4/5/6，如 ICFQS.6.880711）。板块不写入 ref.instrument。 |  |
| 2 | `namespace` | `VARCHAR` | YES | 板块命名空间：TDX / ICFQS。 |  |
| 3 | `board_code` | `VARCHAR` | YES | 板块代码：TDX 为源端数字代码（BoardList code / board_symbol，保留原样，如 881432）；ICFQS 为源端 code（如 880711）；block 合成 ID 时为 `BLK.{file_stem}.{block_type_raw}.{block_name}`。 |  |
| 4 | `board_code_origin` | `VARCHAR` | YES | 代码来源：SOURCE（BoardList/SymbolBelongBoard/web 主题的源端代码）/ SYNTHETIC_BLOCK_FILE（block 文件无代码时合成）。 |  |
| 5 | `board_name` | `VARCHAR` | YES | 板块名称（最近接受；BoardList name 44B、SymbolBelongBoard board_symbol_name、block 记录 blockname 9B、web topic name）。名称冲突写 ops.ingest_conflict。 |  |
| 6 | `name_source_protocol` | `VARCHAR` | YES | 当前 board_name 的来源协议。 |  |
| 7 | `name_updated_at` | `TIMESTAMP` | YES | board_name 最近接受时间（UTC）。 |  |
| 8 | `board_type` | `VARCHAR` | YES | 规范板块类型：INDUSTRY / CONCEPT / STYLE / REGION / TOPIC / RESEARCH_LEVEL1 / RESEARCH_LEVEL2 / RESEARCH_LEVEL3 / MARKET / OTHER / UNKNOWN。映射必须带 board_type_namespace（BOARD_TYPE 与 EX_BOARD_TYPE 数值重叠：0=HY 或 HK_ALL）。 |  |
| 9 | `board_type_raw` | `VARCHAR` | YES | 源端原始类型：BoardList 请求 board_type 数值（响应行不含类型）；SymbolBelongBoard 行内 board_type；ICFQS setcode 字符串；block 记录 block_type（H）。 |  |
| 10 | `board_type_namespace` | `VARCHAR` | YES | board_type_raw 所属命名空间：BOARD_TYPE / EX_BOARD_TYPE / ICFQS_SETCODE / BELONG_BOARD（假设为 BOARD_TYPE 口径，未证实）/ BLOCK_FILE（block_type 枚举未证实，canonical→UNKNOWN）。 |  |
| 11 | `setcode` | `VARCHAR` | YES | ICFQS 主题 setcode（'1'/'2'/'4'/'5'/'6'）；TDX 板块为 NULL。与 TopicSetcodeEnum 对应：1=TOPIC、2=CONCEPT、4=STYLE、5=REGION、6=INDUSTRY。 |  |
| 12 | `market_key` | `VARCHAR` | YES | 板块限定的交易市场（可空；TDX A 股板块/ICFQS 主题通常 NULL，跨市场）。仅当来源明确市场时填。 |  |
| 13 | `board_market_raw` | `VARCHAR` | YES | 源端行内 market 原始数值（BoardList/SymbolBelongBoard：<=3→MARKET，否则 EX_MARKET；仅线索，不据此直接写 market_key）。 |  |
| 14 | `board_symbol_raw` | `VARCHAR` | YES | 源端 board_symbol 原值（SymbolBelongBoard 行内 board_symbol；BoardList 无单独字段，等于 board_code；ICFQS 为 topic code）。 |  |
| 15 | `block_file_stem` | `VARCHAR` | YES | block 文件 stem：block / block_zs / block_fg / block_gn（仅 block 文件合成板块非空；对应 quotation.Block 的 file_name=block.dat 等）。 |  |
| 16 | `block_type_raw` | `SMALLINT` | YES | block 记录内 block_type（H）；仅 block 文件系非空；枚举语义未证实，canonical board_type 记 UNKNOWN。 |  |
| 17 | `leader_instrument_id` | `VARCHAR` | YES | 最近一次 BoardList 观测的领涨/代表标的规范 instrument_id（由 symbol_market+symbol_code 按 MAC A 股/EX 上下文解析；不由此创建 ref.instrument 主数据）。 | 代表股随行情变化，此列为主数据上的“最近值”；完整历史看 ref.board_member(relation_kind='LEADING_SYMBOL') + md.board_quote_snapshot。 |
| 18 | `leader_symbol_name_raw` | `VARCHAR` | YES | 最近一次 BoardList 领涨标的名称原文。 |  |
| 19 | `is_active` | `BOOLEAN` | YES | 板块当前是否活跃（最近一次列表/主题仍返回）。 |  |
| 20 | `first_seen_at` | `TIMESTAMP` | YES | 首次观测时间（UTC）。 |  |
| 21 | `last_seen_at` | `TIMESTAMP` | YES | 最近观测时间（UTC）。 |  |
| 22 | `source_protocols` | `VARCHAR[]` | YES | 曾贡献该板块的来源协议列表。 |  |
| 23 | `attributes` | `JSON` | YES | 板块级保留/未知属性最新快照：如 BoardList pad1_hex（16B 保留，语义未知）；block 文件头信息；web 相关不在此（留 web.*）。 |  |
| 24 | `notes` | `VARCHAR` | YES | 备注。 |  |
| 25 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ref.board_member`

板块成员/关系表：SymbolBelongBoard（9/13 列 JSON 行，含 rank/relevance/extra/query_info/ext）、block 文件成分（code_index/extra）、BoardList 领涨标的、以及 web.get_topic_stocks 主题成分（交叉引用，由 web-model 写入；不另定义第二套 board_member）。

- 主键：`source_protocol, relation_kind, board_id, instrument_id, snapshot_at, source_row_no`
- 分区：`year(snapshot_at), month(snapshot_at)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `source_protocol` | `VARCHAR` | YES | 来源协议：mac.SymbolBelongBoard / quotation.Block / mac.BoardList / web.zttz.get_topic_stocks（交叉引用，由 web-model 写入）。 |  |
| 2 | `relation_kind` | `VARCHAR` | YES | 关系种类：BELONG_BOARD（SymbolBelongBoard：被查询标的所属/相关板块）/ BLOCK_FILE_MEMBER（block 文件成分）/ LEADING_SYMBOL（BoardList 板块代表股）/ TOPIC_STOCK（web 主题成分；交叉引用）。 |  |
| 3 | `board_id` | `VARCHAR` | YES | 板块 FK→ref.board.board_id（TDX.{code} / TDX.BLK... / ICFQS.{setcode}.{code}）。 |  |
| 4 | `instrument_id` | `VARCHAR` | YES | 成员/被查询标的 FK→ref.instrument.instrument_id；SymbolBelongBoard 9 列行用请求上下文 market+symbol，13 列行用行内 symbol_market+symbol；无法解析时写 UNKNOWN.mac_belong.{market_raw}.{symbol}（不丢行）。 |  |
| 5 | `snapshot_at` | `TIMESTAMP` | YES | 关系快照批次时刻（UTC）；同一次响应/同一抓取批次的行同值。历史按批次 append，不覆盖。 |  |
| 6 | `observed_at` | `TIMESTAMP` | YES | 实际抓取时刻（UTC）。 |  |
| 7 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 8 | `request_key` | `VARCHAR` | YES | 请求上下文键：如 `web:ZT_STOCKS:{code}:{setcode}:page={page}:size={size}`、`mac:belong:{market}:{symbol}`、`block:block.dat`、`boardlist:{board_type_ns}:{board_type}:{start}:{page_size}`。用于分组/审计与最新关系判定。 |  |
| 9 | `rank` | `INTEGER` | YES | 源端排序/序号：block 文件 code_index（0-based 枚举序，含空行占号）；web.get_topic_stocks 取 relevance 数值化（缺列时用 page*size+页内源行序兜底）；SymbolBelongBoard/BoardList 为 NULL。。注意 TOPIC_STOCK 的 rank 为 relevance 数值化/序号兜底，非源端名次；排序优先用 relevance，不要把它当严格序数。 | COUNT；最新有效关系：按 (source_protocol, relation_kind, board_id, instrument_id) 取 max(snapshot_at)；同快照内 rank 保留源序。unit=COUNT 与 md.rank_item.rank 对齐（序数）。 |
| 10 | `relevance` | `DOUBLE` | YES | 源端相关度/相似度（可数值化时）：SymbolBelongBoard 9 列 `最相似`；web.get_topic_stocks row[6] relevance（“相关度排序”字符串）可解析为数值时。量纲/单位未知。 | 仅当能转数值时填充；原串始终在 relevance_raw。 |
| 11 | `relevance_raw` | `VARCHAR` | YES | 源端相关度/相似度原始值（保持源类型：SymbolBelongBoard 9 列 `最相似` 实测为 str；web relevance 源串）。 |  |
| 12 | `relevance_type` | `VARCHAR` | YES | 相关度语义：MOST_SIMILAR（9 列 `最相似`）/ TOPIC_RELEVANCE（web row[6] 相关度排序）/ NULL。 |  |
| 13 | `relation_desc` | `VARCHAR` | YES | 源端关联描述（web.get_topic_stocks row[7] desc；其它关系 NULL）。 |  |
| 14 | `source_row_no` | `INTEGER` | YES | 响应/批次内源行序号（0-based；SymbolBelongBoard 行号、BoardList item 行号、web 页内行号、block 文件原始记录序）。**进 PK**，保证同批重复成员行可保真、不合并；同一响应重放同值。 |  |
| 15 | `row_schema` | `VARCHAR` | YES | 源行形态：9COL / 13COL / OTHER（SymbolBelongBoard）；BLOCK_FILE_MEMBER；BOARD_LIST_LEADER；TOPIC_STOCK。 |  |
| 16 | `query_info` | `VARCHAR` | YES | SymbolBelongBoard 响应头 [2:14) 12B hex：实测 `Stock_GLHQ\0\0` 的 hex（回显请求 tag）；同一响应各行重复。非该协议为 NULL。 |  |
| 17 | `ext` | `VARCHAR` | YES | SymbolBelongBoard 响应头 [19:27) 8B hex；实测末 4B 小端等于 JSON 字节数（未证实，parser 未使用）；同一响应各行重复。非该协议为 NULL。 |  |
| 18 | `extra` | `JSON` | YES | 源端其余字段原样：SymbolBelongBoard 9 列 {board_type,market,board_symbol,board_symbol_name,close,pre_close,涨停数,跌停数,最相似}；13 列另含 {speed_pct,symbol_market,symbol,symbol_name,symbol_close,symbol_pre_close,symbol_speed_pct}；block 文件 {blockname,block_type,code_index,code}；BoardList {symbol_name,symbol_market,symbol_code,pad2_hex,board_pad1_hex?}；web {原始 5 列,market_raw,...}。 |  |
| 19 | `notes` | `VARCHAR` | YES | 备注（歧义、源端异常等）。 |  |

#### `ref.industry`

行业枚举与 TDX 行业板块代码的静态映射（IndustryCode 125 项，枚举注释即中文名）；供 industry_to_board_symbol、ref.board 关联与人工按行业筛选使用。

- 主键：`industry_key`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `industry_key` | `VARCHAR` | YES | IndustryCode 枚举成员名（X####，如 X1001）；也是 industry_to_board_symbol 查表键 `X{suffix}` 的来源。命名为 industry_key 以区别于 md.quote_snapshot.industry_code（后者为行情里的数字行业码，语义/码表不同，勿混用）。 |  |
| 2 | `board_symbol` | `VARCHAR` | YES | 对应 6 位 TDX 行业板块代码（881xxx，如 881002）；枚举值 125 个互不重复。 |  |
| 3 | `board_id` | `VARCHAR` | YES | 对应 ref.board.board_id：TDX.{board_symbol}（如 TDX.881002）；与 ref.board 可关联（尚未在 BoardList 出现时可为无对应行）。 |  |
| 4 | `industry_name` | `VARCHAR` | YES | 行业中文名（枚举行尾注释，如 煤炭开采）。 |  |
| 5 | `sort_order` | `INTEGER` | YES | 枚举声明顺序（0-based，保留源顺序）。 |  |
| 6 | `is_active` | `BOOLEAN` | YES | 枚举当前是否有效。 |  |
| 7 | `source` | `VARCHAR` | YES | 种子来源：opentdx.enums.industry_code_enum.IndustryCode。 |  |
| 8 | `notes` | `VARCHAR` | YES | 备注。 |  |
| 9 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ref.instrument`

标的（证券/合约）主数据：规范 ID、市场、代码、名称、种类、单位与状态。只由已确认的列表/主题/领涨标的来源创建；无代码的 GoodsList 行、KlineOffset 35B 候选、Web 未解析标的不得写成正式 instrument。

- 主键：`instrument_id`
- 分区：`market_key`
- 现有行数：53,531

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `instrument_id` | `VARCHAR` | YES | 规范标的 ID。A 股：CN.{SZ\|SH\|BJ}.{code}（如 CN.SZ.000001）；扩展市场：EX.{EX_MARKET.name}.{code}（如 EX.US_STOCK.TSLA、EX.HK_MAIN_BOARD.00700）；无法解析的 Web 标的：WEB.{setcode}.{code}（仅 provisional）；异常：UNKNOWN.{source_namespace}.{market_raw}.{code}。 | AUTHORING_MODEL §3.1；code 为字符串，保留前导零；不用 int 丢零。 |
| 2 | `market_key` | `VARCHAR` | YES | 所属市场，FK→ref.market.market_key（CN.SZ/CN.SH/CN.BJ/EX.<name>/WEB.<setcode>）。 | MAC 数值 market 必须由调用上下文消歧后再决定 market_key。 |
| 3 | `code` | `VARCHAR` | YES | 规范代码：A 股 6 位字符串含前导零（f452 的 code_num 在此补零）；EX 保留源 code（含前导零，如港股 00700）；美股等大小写不敏感市场以大写为规范（如 TSLA），源端原始大小写保存在 ref.instrument_alias.code_raw；无法解析名称的代码原样。 | 唯一键 (market_key, code)。 |
| 4 | `code_raw` | `VARCHAR` | YES | 最近一次源端返回的原始 code 文本（保留大小写、源端前导零形式；f452 为未补零的十进制字符串）。 |  |
| 5 | `instrument_kind` | `VARCHAR` | YES | 标的种类枚举：STOCK / FUND / ETF / LOF / BOND / INDEX / FUTURES / OPTION / FX / SPOT / OTHER / UNKNOWN。CN 列表协议不返回证券类型→默认 UNKNOWN（后续由权威来源补全）；EX 按 EX_MARKET 语义给默认值（如 US_STOCK→STOCK、*_FUTURES→FUTURES、*_OPTION→OPTION、OPEN_END_FUND→FUND）；goods_type/goods category 可作证据。 | AUTHORING_MODEL 要求枚举用 VARCHAR 可读值；不把 goods_type 的 HK/US/DE/SG 当 kind。 |
| 6 | `kind_source` | `VARCHAR` | YES | instrument_kind 的依据：EX_MARKET_ENUM / GOODS_TYPE / TOPIC_QUOTE / UNKNOWN。 |  |
| 7 | `kind_confidence` | `VARCHAR` | YES | kind 置信度：HIGH / MEDIUM / LOW / UNKNOWN。 |  |
| 8 | `name` | `VARCHAR` | YES | 规范名称（最近接受的源端名称，GBK 解码；不同源冲突时写 ops.ingest_conflict，不静默覆盖）。 |  |
| 9 | `name_source_protocol` | `VARCHAR` | YES | 当前 name 的来源协议。 |  |
| 10 | `name_updated_at` | `TIMESTAMP` | YES | 当前 name 最近一次被接受的时间（UTC）。 |  |
| 11 | `currency` | `VARCHAR` | YES | 计价货币（从 ref.market.currency 冗余；未知 NULL）。 |  |
| 12 | `volume_unit` | `VARCHAR` | YES | 该标的成交量单位：SHARE（股/份）/ CONTRACT（合约张数）/ UNIT（份）/ LOT；未知 NULL。A 股股票/基金统一为股/份；期货/期权为合约张数。 | 以本列为准覆盖市场默认值；未确认品种保持 NULL+notes，不把“手”写入 canonical。 |
| 13 | `volume_unit_confidence` | `VARCHAR` | YES | volume_unit 置信度：HIGH / MEDIUM / LOW / UNKNOWN。 |  |
| 14 | `status` | `VARCHAR` | YES | 标的状态：ACTIVE / INACTIVE / SUSPENDED / DELISTED / UNKNOWN。列表成员身份只是弱证据；协议未返回权威上市/停牌状态时默认 UNKNOWN。 | 不根据“未出现在某次列表”推断退市；不根据 trade_switch（语义未知）改写状态。 |
| 15 | `status_evidence` | `VARCHAR` | YES | status 证据：SEEN_IN_LIST / SOURCE_FLAG / NONE。SEEN_IN_LIST 仅表示最近一次列表仍返回该标的。 |  |
| 16 | `status_updated_at` | `TIMESTAMP` | YES | status 最近更新时间（UTC）。 |  |
| 17 | `first_seen_at` | `TIMESTAMP` | YES | 首次被任何源观测到的时间（UTC）。 |  |
| 18 | `last_seen_at` | `TIMESTAMP` | YES | 最近一次被任何源观测到的时间（UTC）。 |  |
| 19 | `source_protocols` | `VARCHAR[]` | YES | 曾贡献该标的记录/名称的来源协议列表（去重）。 |  |
| 20 | `attributes` | `JSON` | YES | 仅存放经确认的静态扩展属性；当前默认为空对象。未知/未确认属性一律留在 ref.instrument_observation.unknown/attributes 或 ops.raw_payload，不写主数据。 |  |
| 21 | `created_at` | `TIMESTAMP` | YES | 主数据行创建时间（UTC）。 |  |
| 22 | `updated_at` | `TIMESTAMP` | YES | 主数据行最近更新时间（UTC）。 |  |
| 23 | `notes` | `VARCHAR` | YES | 备注（歧义、来源限制等）。 |  |
| 24 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ref.instrument_alias`

源端标识到 instrument_id 的映射注册表：A 股 market 数值、ex 枚举、MAC 数值歧义、f452 补零、美股大小写、裸代码前缀、Web setcode/market 未解析别名。仅用于 instrument；板块引用（ICFQS setcode 1/2/4/5/6）走 ref.board/ref.board_member，不入本表。

- 主键：`alias_id`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `alias_id` | `VARCHAR` | YES | 确定性可读主键：{alias_namespace}:{context}:{alias_key}（如 CN.MARKET:STANDARD_A_SHARE:0:000001、MAC.MARKET:MAC_A_SHARE:1:000001、EX.MARKET:EXTENDED:74:TSLA；禁止 hash 随机）。 |  |
| 2 | `alias_namespace` | `VARCHAR` | YES | 别名命名空间：CN.MARKET（MARKET 数值+code）/ EX.MARKET（EX_MARKET 数值+code）/ MAC.MARKET（MAC 数值 market+code，必须带 context 消歧）/ WEB.STOCK_CODE（web 股票别名 market/code 或 setcode+code）/ WEB.TOPIC_CODE（web 主题行情/成分里的 code，按 A 股前缀优先）/ WEB.SETCODE（web 无法解析的 setcode 占位）/ CODE.CN（裸 6 位 A 股代码，如 block 文件、领涨股）。 |  |
| 3 | `alias_type` | `VARCHAR` | YES | 别名形态：MARKET_CODE / BARE_CODE / WEB_SETCODE_CODE / WEB_MARKET_CODE。 |  |
| 4 | `context` | `VARCHAR` | YES | 调用上下文（决定数值歧义，必须参与 PK）：STANDARD_A_SHARE（quotation.* 标准 A 股）/ MAC_A_SHARE（mac A 股上下文）/ MAC_EXTENDED（mac 扩展上下文）/ EXTENDED（ex_quotation）/ WEB_TOPIC_STOCKS / WEB_TOPIC_QUOTES / BLOCK_FILE / BOARD_LIST_LEADER / UNKNOWN。 | 同一数值 1 在 MAC_A_SHARE 是 SH，在 MAC_EXTENDED/EXTENDED 是 EX_MARKET.TEMP_STOCK；只凭数字不能解析。 |
| 5 | `alias_key` | `VARCHAR` | YES | 源端别名的规范化键：MARKET_CODE 为 `{market_raw}:{code_raw}`；WEB 为 `{setcode_or_market}:{code_raw}`；BARE_CODE 为 `{code_raw}`。 |  |
| 6 | `market_raw` | `VARCHAR` | YES | 源端 market 原始值（数值/枚举字符串；没有则 NULL）。 |  |
| 7 | `setcode_raw` | `VARCHAR` | YES | Web setcode 原值（没有则 NULL）；Web 主题 setcode 1/2/4/5/6 指向板块而非标的，不进本表。 |  |
| 8 | `code_raw` | `VARCHAR` | YES | 源端原始 code 文本（保留前导零/大小写/未补零形式，如 f452 的 '1'、美股 'tsla'）。 |  |
| 9 | `code_normalized` | `VARCHAR` | YES | 规范代码：A 股 6 位（f452 code_num zfill(6)）；美股大写；其它原样。 |  |
| 10 | `instrument_id` | `VARCHAR` | YES | 解析到的规范 instrument_id（FK→ref.instrument）。解析失败写 WEB.{setcode}.{code}（PROVISIONAL_WEB）或 UNKNOWN.{namespace}.{market_raw}.{code}（UNKNOWN），不静默覆盖正式 ID。 |  |
| 11 | `resolution_status` | `VARCHAR` | YES | 解析状态：RESOLVED / PROVISIONAL_WEB / UNKNOWN / AMBIGUOUS。 |  |
| 12 | `resolution_rule` | `VARCHAR` | YES | 采用的规则：CN_SETCODE_0_1_2 / EX_MARKET_ENUM / MAC_CONTEXT_MARKET / CN_CODE_PREFIX / ZERO_PAD_6 / US_UPPER / WEB_PROVISIONAL / UNKNOWN_CONTEXT。 |  |
| 13 | `ambiguous` | `BOOLEAN` | YES | 该别名是否因源端数值语义冲突而需上下文消歧（MAC 数值 market 且 context=UNKNOWN 时为 true）。 |  |
| 14 | `confidence` | `VARCHAR` | YES | 别名解析置信度：HIGH / MEDIUM / LOW。裸代码前缀规则（query_market）为 MEDIUM；Web 未解析为 LOW。 |  |
| 15 | `ambiguity_note` | `VARCHAR` | YES | 歧义说明（如 setcode 与代码前缀冲突、MAC 1 的双重语义）。 |  |
| 16 | `source_protocols` | `VARCHAR[]` | YES | 产生该别名观测的来源协议列表。 |  |
| 17 | `first_seen_at` | `TIMESTAMP` | YES | 首次见到该别名（UTC）。 |  |
| 18 | `last_seen_at` | `TIMESTAMP` | YES | 最近一次见到该别名（UTC）。 |  |
| 19 | `notes` | `VARCHAR` | YES | 备注。 |  |
| 20 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ref.instrument_category`

扩展市场商品分类目录（ex.CategoryList）：goods_type 枚举→规范大类、名称、缩写、code。不是 instrument，也不是板块；与 ex.List 行内 category（语义未证实）不做硬关联。

- 主键：`category_id`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `category_id` | `VARCHAR` | YES | 确定性分类 ID：EXCAT.{goods_type_raw}.{category_code_raw}（如 EXCAT.1.10）。 |  |
| 2 | `source_protocol` | `VARCHAR` | YES | 来源协议：ex.CategoryList。 |  |
| 3 | `goods_type_raw` | `SMALLINT` | YES | 源端 goods_type（B，0..255，1..15 有名称映射）。 |  |
| 4 | `goods_type` | `VARCHAR` | YES | 规范商品大类：STOCK / HK / FUTURES / FX / INDEX / VALUATION / MONEY / FUND / MONETARY_FUND / INDICATOR / MIRROR / OPTION / US / DE / SG；raw=0 或 >15 → UNKNOWN（不采用 parser 对 0 误映成 SG 的结果）。 | 映射依据 ex_quotation/category_list.py:27-41 的 15 项枚举注释（非协议文档，源码注释级证据）。 |
| 5 | `category_code_raw` | `SMALLINT` | YES | 源端分类 code（uint8 int；parser 原样返回 int，不转字符串；业务含义未确认，保留 raw）。 |  |
| 6 | `name` | `VARCHAR` | YES | 分类名称（GBK 严格解码 + 去 NUL）。 |  |
| 7 | `abbr` | `VARCHAR` | YES | 分类缩写（GBK 严格解码 + 去 NUL）。 |  |
| 8 | `first_seen_at` | `TIMESTAMP` | YES | 首次观测时间（UTC）。 |  |
| 9 | `last_seen_at` | `TIMESTAMP` | YES | 最近观测时间（UTC）。 |  |
| 10 | `ingest_run_id` | `VARCHAR` | YES | 最近写入 run。 |  |
| 11 | `notes` | `VARCHAR` | YES | 备注（goods_type=0 bug、code 类型争议等）。 |  |
| 12 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ref.instrument_observation`

列表/商品/KlineOffset 行的源端快照：保留 decimal_point、pre_close、vol、unknown、attributes JSON 与原始行 bytes；与 ref.instrument 主数据解耦。不是行情事实（价格/成交量以 md.* 为准）。

- 主键：`source_protocol, observation_kind, snapshot_at, source_row_key`
- 分区：`year(snapshot_at), month(snapshot_at)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `source_protocol` | `VARCHAR` | YES | 来源协议：quotation.List / quotation.List2 / quotation.f452 / ex.List / ex.F2562 / mac.GoodsList / mac.KlineOffset。 |  |
| 2 | `observation_kind` | `VARCHAR` | YES | 观测种类：CN_LIST（quotation.List/List2 股票列表行）/ CN_STOCK_TABLE（quotation.f452）/ EX_GOODS_LIST（ex.List、ex.F2562、mac.GoodsList 商品行）/ KLINE_OFFSET_ROW（mac.KlineOffset 35B 候选记录）。 |  |
| 3 | `snapshot_at` | `TIMESTAMP` | YES | 批次逻辑时刻（UTC）：同一次抓取/同一响应批次的行共用；作为快照去重与历史保留键。 | 同一 snapshot_at 重跑按 PK 幂等 upsert；新批次保留为新的历史快照（append）。 |
| 4 | `source_row_key` | `VARCHAR` | YES | 批次内稳定行键：CN_LIST:{market_raw}:{code_raw} / CN_STOCK_TABLE:{market_raw}:{code_zfill6} / EX_LIST:{market_raw}:{code_raw} / GOODS:{market_raw}:{row_index}（GoodsList 系无 code，用批内行号）/ KLINE_OFFSET:{request_count}:{row_index}。 |  |
| 5 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 6 | `instrument_id` | `VARCHAR` | YES | 解析到的规范 instrument_id；GoodsList/F2562（无 code）与 KlineOffset 候选（未确认）为 NULL；无法解析的 ex.List market 写 UNKNOWN... 形式并保留 raw。 | 不把候选 code/名称提升为正式 instrument；待确认后由人工/规则提升。 |
| 7 | `resolution_status` | `VARCHAR` | YES | 解析状态：RESOLVED / UNRESOLVED_NO_CODE（GoodsList 系）/ CANDIDATE_ONLY（KlineOffset 候选）/ UNKNOWN_MARKET。 |  |
| 8 | `market_key` | `VARCHAR` | YES | 解析到的市场键（可空：GoodsList/KlineOffset 未确认时为 NULL）。 |  |
| 9 | `market_raw` | `VARCHAR` | YES | 源端 market 原始值：quotation.List/List2 为请求 market（0/1/2）；f452/ex.List 为行内 market B；mac.GoodsList/F2562 为行内 2B 字段（F2562 命名 market，mac 命名 u）。 |  |
| 10 | `source_category_raw` | `VARCHAR` | YES | 源端分类原值（ex.List category B；GoodsList/F2562 category H）；未映射到 ref.instrument_category（语义未证实）。 |  |
| 11 | `code_raw` | `VARCHAR` | YES | 源端代码原样：List/List2/ex.List 的 6 位字符串；f452 为未补零十进制（如 '1'）；GoodsList/F2562 无 code → NULL；KlineOffset 为 35B 记录中候选 6B 代码（decode ascii，仅候选）。 |  |
| 12 | `name_raw` | `VARCHAR` | YES | 源端名称（GBK 解码结果；List/List2 errors='ignore'，ex.List errors='ignore'，GoodsList 严格；KlineOffset 为 16B 候选名）。 |  |
| 13 | `decimal_point` | `SMALLINT` | YES | 源端 decimal_point（quotation.List/List2；用于价格除数 10^decimal_point）；其它协议 NULL。 | StandardClient 的 _get_divisor 默认缺省 2；此处保留源值，不填充默认。 |
| 14 | `pre_close_raw` | `DOUBLE` | YES | 源端原始昨收 float（不缩放、不复权）：List/List2 的 pre_close；GoodsList 的 v1（F2562 命名 pre_close，mac 命名 code[0]）；F2562 的 pre_close。单位/口径未证实，unit=UNKNOWN。 | 仅保留源值；不按 decimal_point 缩放，不当作已归一价格。 |
| 15 | `vol_raw` | `DOUBLE` | YES | 源端原始成交量（List/List2 的 vol，16 位 H；其它协议 NULL）。单位/口径未证实（不套用 ×100），unit=UNKNOWN。 | List.vol 仅 16 位；是否手/股未证实，canonical 不换算。 |
| 16 | `unknown` | `JSON` | YES | 源端已解析但语义未知字段的原样保留（键用源字段名/位号）：List/List2 `{unknown1:[f,H,H]}`；ex.List `{desc:[u3,u4,u5,u6,u7..u14]}`；f452 `{p1,p2}`；List2 被丢弃的 2B 记 `dropped_2b:true`（不可恢复）。 |  |
| 17 | `attributes` | `JSON` | YES | 协议特有观测属性/候选解析：GoodsList/F2562 `{index,switch,trade_switch,market_field,code:[v1,v2,v3,c1,c2],extra:[...]}`；KlineOffset `{flag_byte,abbr_candidate,tail8_hex,raw_row_len:35,candidate_layout,candidate_confidence:'LOW'}`；ex.List `{response_start_echo}`。 |  |
| 18 | `parse_status` | `VARCHAR` | YES | 解析状态：PARSED（已按源字段解析）/ SOURCE_INCOMPLETE（GoodsList/F2562 无 code，无法解析 instrument_id）/ EXPERIMENTAL_CANDIDATE（KlineOffset 35B 记录仅实验性候选，未证实）。 |  |
| 19 | `raw_row_hex` | `VARCHAR` | YES | 原始行字节 hex（KlineOffset 35B 整行；其它协议默认 NULL，需要逐字节保真时由采集层补充）。 |  |
| 20 | `observed_at` | `TIMESTAMP` | YES | 实际抓取时刻（UTC）。 |  |
| 21 | `notes` | `VARCHAR` | YES | 备注（解析歧义、候选字段等）。 |  |
| 22 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ref.market`

市场主数据：CN/EX 命名空间、源数值映射、币种、时区、默认成交量单位。currency/timezone/volume_unit 是种子声明（非协议返回），未确认处为 UNKNOWN/NULL。

- 主键：`market_key`
- 分区：—
- 现有行数：3

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `market_key` | `VARCHAR` | YES | 规范市场键：CN.SZ / CN.SH / CN.BJ；EX.<EX_MARKET.name>（如 EX.US_STOCK、EX.HK_MAIN_BOARD）；Web 未解析 WEB.<setcode>。板块不是市场，ref.board 不写 market_key。 |  |
| 2 | `namespace` | `VARCHAR` | YES | 市场命名空间：CN / EX / WEB（WEB 仅作未解析占位，不是真实交易所）。 |  |
| 3 | `market_name` | `VARCHAR` | YES | 市场短名：CN 为 SZ/SH/BJ；EX 为 EX_MARKET 成员名（如 HK_MAIN_BOARD）；WEB 为 setcode 字符串。 |  |
| 4 | `display_name` | `VARCHAR` | YES | 展示名；CN 为交易所中文简称；EX 取 EX_MARKET 源码注释中文名（注释，非协议返回）；WEB 无。 | EX 注释名只是线索，seed_confidence 标 MEDIUM/LOW。 |
| 5 | `cn_market_raw` | `SMALLINT` | YES | CN 市场数值：MARKET 枚举 0=SZ、1=SH、2=BJ（仅 CN 行非空）。 |  |
| 6 | `ex_market_raw` | `SMALLINT` | YES | EX_MARKET 数值（仅 EX 行非空，1/4..102，53 个）。与 MARKET 数值空间冲突（如 1 既 SH 又 TEMP_STOCK），必须由调用上下文区分。 | AUTHORING_MODEL §3.1：不可只凭返回的 market 数字猜 instrument_id。 |
| 7 | `web_setcode_raw` | `VARCHAR` | YES | Web setcode 原值（仅 WEB 行非空；例如 web.get_quotes_batch 的 setcode 无法解析时保留原值）。 |  |
| 8 | `currency` | `VARCHAR` | YES | 主货币代码（CNY/HKD/USD/SGD/EUR/...）。CN→CNY；EX 按交易所惯例种子（HK_*→HKD、US_STOCK→USD、SG_STOCK→SGD、GE_STOCK→EUR、境内期货/期权→CNY、COMEX/NYMEX→USD、CBOT→USD）；UNKNOWN/NULL 表示未确认。不做跨币种换算。 | 种子值来自交易所计价惯例，非协议返回；seed_confidence 标 LOW/MEDIUM，入库前应复核。 |
| 9 | `timezone` | `VARCHAR` | YES | IANA 时区（如 Asia/Shanghai、Asia/Hong_Kong、America/New_York）；UNKNOWN/NULL 表示未确认。canonical 时间戳按交易所当地墙钟解释。 | 种子值；WEB 行 NULL。 |
| 10 | `volume_unit_default` | `VARCHAR` | YES | 市场默认成交量单位：SHARE / CONTRACT / UNIT / LOT / NULL。CN A 股股票/基金—SHARE；期货/期权—CONTRACT；基金—UNIT；指数/汇率/宏观—NULL。仅为市场级默认种子，以 ref.instrument.volume_unit 为准。 | AUTHORING_MODEL §4：股票/基金为股/份，期货/期权为合约张数，不把“手”留在 canonical。 |
| 11 | `is_trading_market` | `BOOLEAN` | YES | 是否真实交易市场：CN/EX=true；WEB 未解析命名空间=false（仅占位，不保证是交易所）。 |  |
| 12 | `seed_source` | `VARCHAR` | YES | 种子来源标识：const.MARKET / const.EX_MARKET / ops.manual。 |  |
| 13 | `seed_confidence` | `VARCHAR` | YES | 种子置信度：HIGH / MEDIUM / LOW；表示枚举/名称/币种/tz/单位种子的可信范围，不是协议字段。 |  |
| 14 | `notes` | `VARCHAR` | YES | 种子备注（枚举来源行号、映射注意等）。 |  |
| 15 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ref.source_protocol`

来源协议/组件注册表：catalog 133 条 + 派生占位（derived.*）+ 运维来源（ops.manual/ops.raw）。仅用于血缘/优先级，不是业务表；所有表 source_protocol 必须取本表 protocol_id。

- 主键：`protocol_id`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `protocol_id` | `VARCHAR` | YES | catalog.json 的协议/组件 id 原样（quotation.*、ex.*、mac.*、bitmap.*、client.*、framing.*、web.*，共 133 条）；派生占位 derived.*；运维来源 ops.manual、ops.raw。 |  |
| 2 | `family` | `VARCHAR` | YES | 族：quotation-misc / quotation-core / ex-quotation / mac-quotation / icfqs-web / framing / derived / ops。 |  |
| 3 | `kind` | `VARCHAR` | YES | 类型：PROTOCOL（请求-响应协议/HTTP 端点）/ COMPONENT（framing.*、bitmap.*、client.* 组件）/ DERIVED（派生占位）/ OPS（ops.manual、ops.raw）。 |  |
| 4 | `display_name` | `VARCHAR` | YES | 类名或名称（catalog `class`，如 Login、BoardList；组件为末段名）。 |  |
| 5 | `source_file` | `VARCHAR` | YES | 源码文件（catalog `file`）；派生/运维占位 NULL。 |  |
| 6 | `source_lines` | `VARCHAR` | YES | 源码行范围（catalog `lines`）。 |  |
| 7 | `msg_id` | `VARCHAR` | YES | 线上 msg_id（catalog 字符串形式，如 '0x000D'、'0x2454'）；非 TCP 协议/组件/派生 NULL。 |  |
| 8 | `head_raw` | `SMALLINT` | YES | catalog `head`（12/1/2 等）；HTTP/组件/派生 NULL。 |  |
| 9 | `customize_raw` | `SMALLINT` | YES | catalog `customize`（全部为 0）。 |  |
| 10 | `in_catalog` | `BOOLEAN` | YES | 是否来自 catalog.json 的 133 个协议/组件（派生/运维占位为 false）。 |  |
| 11 | `implemented` | `BOOLEAN` | YES | 是否存在可调用解析实现/端点（catalog 行为 true；派生/占位 false）。 |  |
| 12 | `parse_status` | `VARCHAR` | YES | 解析状态：COMPLETE / PARTIAL / UNPARSED_PLACEHOLDER（无解析原样透传）/ RETURNS_NONE（解析后 return None）/ PARSE_FAILS（必抛错，如 ex.Table/TableDetail）/ COMPONENT / DERIVED / NOT_APPLICABLE。 |  |
| 13 | `confidence` | `VARCHAR` | YES | catalog `confidence`（high/medium/low）；组件/派生 n/a。 |  |
| 14 | `primary_targets` | `VARCHAR[]` | YES | 本协议主要写入的 canonical 表（仅本文件负责的 43 个协议填写；其它由对应 domain 补充；NULL=未在本文件登记）。 |  |
| 15 | `description` | `VARCHAR` | YES | 用途摘要（catalog `purpose`；派生/运维占位为人工说明）。 |  |
| 16 | `is_active` | `BOOLEAN` | YES | 当前是否有效（catalog 协议/组件/派生均为 true）。 |  |
| 17 | `notes` | `VARCHAR` | YES | 备注（catalog 生成时间/来源提交、未导出/无调用方等）。 |  |
| 18 | `extra` | `JSON` | YES | 未映射/未确认字段兜底 JSON：键=源字段路径（或 raw 名），值=原值；不重复已进 canonical 列的字段。Ingest 时任何无 canonical 列的输出都写入这里，保证不丢数据。 | 2026-12-20 落库全覆盖：所有 canonical 表统一带 extra 兜底；空对象用 {}。 |

#### `ref.trading_day`

交易日历：从 mac.ServerInfo 的 date1(today)/date2(last_trading_day)/date3(last_trading_day_2) 可解析部分派生；其它日期待权威日历/人工补录。

- 主键：`market_key, trade_date`
- 分区：—
- 现有行数：2,175

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `market_key` | `VARCHAR` | YES | 市场键（FK→ref.market.market_key）；当前仅 mac.ServerInfo 观测派生，按 MAC A 股上下文写入 CN.SZ/CN.SH/CN.BJ。 |  |
| 2 | `trade_date` | `DATE` | YES | 交易日（交易所当地日期）。 |  |
| 3 | `is_open` | `BOOLEAN` | YES | 是否开市：true=观测到为交易日；不写“未观测即休市”的 CLOSED 行（缺行=未知）。 |  |
| 4 | `is_half_day` | `BOOLEAN` | YES | 是否半天市；仅当源端有半天证据时为 true，否则 false（当前源端不提供半天标志）。 |  |
| 5 | `session_count` | `SMALLINT` | YES | 该日可交易时段数（由 ref.trading_session 可交易行聚合写入/校验）；未知 NULL。 |  |
| 6 | `calendar_source` | `VARCHAR` | YES | 日历来源：MAC_SERVER_INFO（mac.ServerInfo date1/date2/date3 观测）/ EXCHANGE_CALENDAR / OPS_MANUAL / DERIVED。 |  |
| 7 | `source_protocol` | `VARCHAR` | YES | 来源协议（如 mac.ServerInfo）；人工补录为 ops.manual。 |  |
| 8 | `confidence` | `VARCHAR` | YES | 置信度：HIGH / MEDIUM / LOW / UNKNOWN；mac.ServerInfo 未逐所声明市场 → MEDIUM。 |  |
| 9 | `observed_at` | `TIMESTAMP` | YES | 观测时刻（UTC）。 |  |
| 10 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 11 | `extra` | `JSON` | YES | 源端字段溯源：如 {"mac_date_field":"date1\|date2\|date3"}、ts 原值等。 |  |
| 12 | `notes` | `VARCHAR` | YES | 备注（如“MAC A 股上下文，未逐所确认”）。 |  |

#### `ref.trading_session`

交易时段表：解析 mac.ServerInfo sessions_1/sessions_2 的 8 个 H（4 对 open/close），保留零长占位；用于 5m→60m 等按交易时段分桶（不按自然小时跨午休拼接）。

- 主键：`market_key, session_date, session_set, session_no`
- 分区：—
- 现有行数：4,350

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `market_key` | `VARCHAR` | YES | 市场键（FK→ref.market）；mac.ServerInfo 无市场参数 → 按 MAC A 股上下文写入 CN.SZ/CN.SH/CN.BJ。 |  |
| 2 | `session_date` | `DATE` | YES | 时段适用日期：mac.ServerInfo 的 date1(today)；sessions_1/sessions_2 只观测到当日。 |  |
| 3 | `session_set` | `VARCHAR` | YES | 源端时段组：SESSIONS_1 / SESSIONS_2（对应 mac.ServerInfo 两组 4 对 H；实测两组相同）。 |  |
| 4 | `session_no` | `SMALLINT` | YES | 源端时段序号 1..4（按 wire 顺序；无业务命名）。 |  |
| 5 | `session_name` | `VARCHAR` | YES | 可读名 S1..S4（由序号生成；源端未命名，不臆造 MORNING/AFTERNOON 语义）。 |  |
| 6 | `start_time` | `TIME` | YES | 时段开始时刻（交易所当地墙钟；由源端分钟数 v//60:v%60 得到）。 |  |
| 7 | `end_time` | `TIME` | YES | 时段结束时刻（同上）。 |  |
| 8 | `is_tradable` | `BOOLEAN` | YES | 是否可交易时段：end_time > start_time；15:00-15:00 这类零长占位为 false（保留以便审计）。 |  |
| 9 | `is_primary` | `BOOLEAN` | YES | 是否主时段组：SESSIONS_1=true、SESSIONS_2=false；分桶 SQL 应 filter is_primary AND is_tradable。 |  |
| 10 | `source_protocol` | `VARCHAR` | YES | 来源协议：mac.ServerInfo。 |  |
| 11 | `confidence` | `VARCHAR` | YES | 置信度：HIGH / MEDIUM / LOW / UNKNOWN；MAC A 股上下文未逐所确认 → MEDIUM。 |  |
| 12 | `observed_at` | `TIMESTAMP` | YES | 观测时刻（UTC）。 |  |
| 13 | `ingest_run_id` | `VARCHAR` | YES | 摄入 run（FK→ops.ingest_run.run_id）。 |  |
| 14 | `extra` | `JSON` | YES | 源端原始分钟数：{start_minutes,end_minutes}（便于回查 570/690/780/900 等）。 |  |
| 15 | `notes` | `VARCHAR` | YES | 备注。 |  |

### web · 网页数据（当前均空）

#### `web.lhb_hot_money_brokerage`

游资关联营业部表：承载 get_yz_detail 的 brokerages[]（tables[2] 每行客户端只投影 yyb/yzmc 两键）。与 web.lhb_trade 区分：本表是“游资 ↔ 营业部”的归属关系行，不是交易金额行。

- 主键：`source_protocol, query_key, source_table_index, source_row_index`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.lhb.get_yz_detail |  |
| 2 | `query_key` | `VARCHAR` | YES | 请求上下文键 `code={code}&stime={stime}&etime={etime}` | 参与主键。 |
| 3 | `hot_money_key_raw` | `VARCHAR` | YES | 请求参数 code 原值（游资名/代码语义未确认） | 与 profile 表一致。 |
| 4 | `source_table_index` | `SMALLINT` | YES | 源表下标 = 2（brokerages tables[2]） | 常量。 |
| 5 | `source_row_index` | `INTEGER` | YES | tables[2].rows 的 0-based 行序号（保留顺序与重复） | COUNT；客户端不排序，原序保留。 |
| 6 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键。 |
| 7 | `yyb` | `VARCHAR` | YES | 营业部名称/标识，客户端 `str(row.get('yyb',''))` 后的输出（显式 null 会成 'None'；canonical 应优先 raw，None→NULL 并记 extra） | 与 yzmc_raw 共同标识营业部；哪个是名称/代码未确认，不强行改名。 |
| 8 | `yzmc_raw` | `VARCHAR` | YES | 源 yzmc 原值（语义未确认） |  |
| 9 | `payload_json` | `JSON` | YES | brokerages[] 行 dict 原样（客户端仅投影 yyb/yzmc；其他列如服务端返回已被丢弃，需原始响应才可恢复） | 键为源字段名。 |
| 10 | `extra` | `JSON` | YES | 上下文/保真：请求参数、原始行（若可得）、null→'None' 标记、列名清单 |  |

#### `web.lhb_hot_money_profile`

游资详情 description 表：get_yz_detail 的 description 列集合随服务端变化、未固定 schema，故采用稳定信封 + payload_json（整行 dict 原样，含所有列）。源只取 tables[1].rows[0]（其余行丢弃）、无行/错误时为 None（不写行）；rq 已被客户端 `_fmt_date` 原地改写，另提升 rq_raw/trade_date。不把动态列误当固定业务字段。

- 主键：`source_protocol, query_key`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.lhb.get_yz_detail |  |
| 2 | `query_key` | `VARCHAR` | YES | 请求上下文键 `code={code}&stime={stime}&etime={etime}`（原样参数） | 参与主键；同 query_key 重抓覆盖快照。 |
| 3 | `hot_money_key_raw` | `VARCHAR` | YES | 请求参数 code 原值（README 示例为游资名如 '徐留胜'；是游资名称还是代码未确认，故不命名 hot_money_code） | 作为游资实体的查询键保留；实体主数据不在本表定义。 |
| 4 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键；仅作最近观测时间。 |
| 5 | `profile_rq_raw` | `VARCHAR` | YES | description.rq 原值（客户端已 `_fmt_date` 改写） | 若 description 无 rq 键则 NULL。 |
| 6 | `trade_date` | `DATE` | YES | 由 profile_rq_raw 严格解析的日期；非法→NULL | 游资简介行的日期含义（最后上榜日/更新日?）未确认，仅按 rq 解析。 |
| 7 | `payload_json` | `JSON` | YES | description 整行 dict 原样（所有列名/值；rq 已被客户端 `_fmt_date` 改写） | 动态列（可能含游资名/标签/介绍/统计等）全部保留；列集合未定义，不建列。 |
| 8 | `extra` | `JSON` | YES | 上下文与保真：请求参数、tables[1] 多行时被丢弃的行数 dropped_row_count、原始 row（若可得）、列名清单 |  |

#### `web.lhb_stock_summary`

龙虎榜个股汇总表：承载 get_lhb_detail 返回的 gginfo（rows2）字段（gpdm, gpmc, sc, close_price, pre_close_price, sbcje, sbmc, zdf）。源 `_group_lhb_data` 对同日多行 rows2 仅保留最后一行（后者覆盖前者）且只输出与 rows1 有交集的日期；canonical 按源行号保留全部行（不丢数据），由视图/下游按需取最新或关联日期。价格/涨跌幅保留源原文与严格数值列（单位未确认）。

- 主键：`source_protocol, query_key, source_table_index, source_row_index`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.lhb.get_lhb_detail |  |
| 2 | `query_key` | `VARCHAR` | YES | 请求上下文键 `symbol={symbol}&stime={stime}&etime={etime}` | 参与主键。 |
| 3 | `source_table_index` | `SMALLINT` | YES | 源 ResultSets 表下标 = 1（rows2 / gginfo） | 常量，保留以与 web.lhb_trade 统一行定位。 |
| 4 | `source_row_index` | `INTEGER` | YES | rows2 的 0-based 行序号（客户端按日期 dict 覆盖后丢失；ETL 从原始 ResultSets 恢复，否则按输出日期排序重构并标记） | COUNT；同日多行时源输出后者覆盖前者（WEB-32）；canonical 全部保留，最新视图取最大 source_row_index。 |
| 5 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键。 |
| 6 | `trade_date` | `DATE` | YES | 交易日（由 rq 严格解析；非法→NULL） | rows2 的 rq 是唯一日期来源；分组结果只输出 rows1 与 rows2 都出现的日期（WEB-32），canonical 不以 rows1 交集为过滤条件。 |
| 7 | `rq_raw` | `VARCHAR` | YES | 源 rq 原值（客户端 `_fmt_date` 后字符串） |  |
| 8 | `gpdm` | `VARCHAR` | YES | 股票代码原值（文本，保留前导零） |  |
| 9 | `gpmc` | `VARCHAR` | YES | 股票名称原值（gginfo.gpmc） |  |
| 10 | `sc_raw` | `VARCHAR` | YES | 源 sc 原值（市场标识，枚举未确认） |  |
| 11 | `close_price_raw` | `VARCHAR` | YES | 收盘价源值原文（gginfo.close_price） | 单位/币种未确认（可能为元，未验证）。 |
| 12 | `close_price` | `DECIMAL(20,6)` | YES | close_price_raw 严格数值解析；无法解析→NULL；价格单位/币种未确认（unit_confidence=low）｜单位审计 2026-12-20：close 2.93 = K线 close（元/股，high） | MAIN_CURRENCY；不擅自当作元；确认前不与 canonical 价格混算。 |
| 13 | `pre_close_price_raw` | `VARCHAR` | YES | 昨收价源值原文（gginfo.pre_close_price） |  |
| 14 | `pre_close_price` | `DECIMAL(20,6)` | YES | pre_close_price_raw 严格数值解析；单位/币种未确认（unit_confidence=low）｜单位审计：LHB rows2 原始列根本没有 pre_close_price（4只样本 key 一致），恒 NULL → 保持 UNKNOWN/SOURCE_ABSENT；需要时派生 close/(1+zdf/100) 并标 DERIVED，不得回填本字段。 | UNKNOWN |
| 15 | `sbcje_raw` | `VARCHAR` | YES | 源 sbcje 原文（字段含义未在源码注释说明，疑与上榜成交金额相关但不命名；不做单位换算） | 不编造业务名；待确认后可在视图重命名。 |
| 16 | `sbcje` | `DECIMAL(24,4)` | YES | sbcje_raw 严格数值解析；单位未确认（unit_confidence=low）｜单位审计 2026-12-20：39,850,684 = 当日成交额（元，high） | MAIN_CURRENCY |
| 17 | `sbmc` | `VARCHAR` | YES | 源 sbmc 原值（字段含义未确认，不强行起业务名） |  |
| 18 | `zdf_raw` | `VARCHAR` | YES | 涨跌幅源值原文（gginfo.zdf；可能带 % 或为字符串/数字） | 单位/格式未确认。 |
| 19 | `zdf` | `DOUBLE` | YES | zdf_raw 去尾部 %/空白后的严格数值解析；无法解析→NULL；是否为百分点未确认（unit=UNKNOWN，若验证为百分比可改 PCT）｜单位审计 2026-12-20：−23.90 = (2.93/3.85−1)×100（百分点，high） | PCT；不擅自缩放。 |
| 20 | `extra` | `JSON` | YES | 保真与上下文：raw_row（rows2 原始行 dict）、未投影列、query 参数、reconstructed_row_index 标记、同日覆盖关系备注 | 客户端只投影 8 个 gginfo 键，其余列仅在原始响应/raw_row 中。 |

#### `web.lhb_trade`

龙虎榜席位/营业部交易统一事实表：归并 get_lhb_detail 的 rows1（yybxq 席位明细，dr/3r×buy/sale）、get_yyb_detail 的 list（tjyyb 营业部×日期×个股×sblx 汇总行，无 dealtype）、get_yz_detail 的 list（yzxq 游资查询下的交易明细行），不为三个方法建三套同构表。金额 mrje/mcje 同时保留源原文（*_raw）与严格数值转换（单位未确认→unit=UNKNOWN）；sblx/dealtype/deallevel/sc 等枚举保留源值，方向归一为 BUY/SELL/UNKNOWN（不沿用源“非 B 即 sale”的猜测）。成交日期、方向、榜单等按源行/分组键恢复。

- 主键：`source_protocol, query_key, source_table_index, source_row_index`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `source_protocol` | `VARCHAR` | YES | 产生该行的方法：web.lhb.get_lhb_detail（yybxq rows1）/ web.lhb.get_yyb_detail（tjyyb）/ web.lhb.get_yz_detail（yzxq list） | 不同方法的同质行并存，不互相覆盖；下游按需去重/择优。 |
| 2 | `query_key` | `VARCHAR` | YES | 请求上下文键：`symbol={symbol}&stime={stime}&etime={etime}` / `yybmc={yybmc}&stime={stime}&etime={etime}` / `code={code}&stime={stime}&etime={etime}`（原样参数，含空串） | 同一事实可由不同查询/方法重复观测；参与主键。 |
| 3 | `source_table_index` | `SMALLINT` | YES | 源 ResultSets 表下标（0-based）：yybxq rows1=0；tjyyb tables[0]=0；yzxq list=tables[0]=0 | 保留原始表位置，便于回溯（LHB 按表下标硬编码，WEB-33）。 |
| 4 | `source_row_index` | `INTEGER` | YES | 该源表 Content 行的 0-based 行序号（yybxq rows1 / tjyyb tables[0] / yzxq tables[0]） | COUNT；客户端分组/列表会丢失原始行号（yybxq rows2 同日覆盖、yzxq 分组）；ETL 应基于原始 ResultSets 行序。若只能从客户端输出恢复，按分组内出现顺序重构并在 extra.reconstructed_row_index=true 标记。 |
| 5 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键；同 query_key 重抓更新该时间并覆盖同位置行（同源同查询幂等快照）。 |
| 6 | `trade_date` | `DATE` | YES | 交易日（由 rq 严格解析 YYYY-MM-DD / YYYYMMDD；空/非法→NULL，rq_raw 保留） | 客户端 `_fmt_date` 对斜杠等会产出脏串（如 2025-/0-1/，WEB-45）；canonical 不沿用脏解析。yybxq 的 rq 由分组日期键恢复；tjyyb/yzxq 取行 rq。 |
| 7 | `rq_raw` | `VARCHAR` | YES | 源 rq 原值（客户端输出为 `_fmt_date` 后的字符串，可为空串） | yybxq 分组后 item 未含 rq，取分组日期字符串；原始响应中的 rq 建议另存 extra/ops.raw_payload。 |
| 8 | `yyb` | `VARCHAR` | YES | 营业部/机构名称文本：yybxq/yzxq 取客户端 `str(item.yyb)`；tjyyb 源行无 yyb，取请求参数 yybmc | yyb_origin（ROW/REQUEST）记入 extra；yybxq 的 `_yyb` 原值重复字段保存在 extra.raw_item 中不另建列。 |
| 9 | `yzmc_raw` | `VARCHAR` | YES | 源 yzmc 原值（语义未确认：游资名称/营业部名称等，不强行命名） | yybxq 与 yzxq list 有；tjyyb 行无→NULL。 |
| 10 | `gpdm` | `VARCHAR` | YES | 股票代码原值（文本，保留前导零；未与 ref.instrument 强绑定，instrument_id 可后派生） | 代码可能为 '000066' 形式；市场归属靠 sc/代码规则，未确认前保留 raw。 |
| 11 | `gpmc` | `VARCHAR` | YES | 股票名称原值 |  |
| 12 | `sc_raw` | `VARCHAR` | YES | 源 sc 原值（疑为市场标识；取值枚举/与交易所对应未确认） | yybxq rows1 客户端未投影 sc，原始响应若有则在 extra/ops.raw_payload；不凭 sc 猜 instrument_id。 |
| 13 | `sblx_raw` | `VARCHAR` | YES | 榜单类型源值（如 dr/3r；yybxq 由分组键恢复，缺键默认 'dr'、显式 null 保持 NULL；tjyyb/yzxq 取行 sblx） | 源码只预置 dr/3r，未知值/显式 null 使 _group_lhb_data KeyError 整单失败（WEB-32）；canonical 保留任意原始值不崩溃。完整枚举未确认。 |
| 14 | `dealtype_raw` | `VARCHAR` | YES | 买卖方向源值（仅 yybxq rows1 由分组键恢复：'B'/'S'/其他/null；tjyyb、yzxq 行无该列→NULL，且同时给 mrje/mcje） | 源码 `dealtype == 'B'` 才归 buy，其余（含 'S'/None/未知）全归 sale；canonical 不改写 raw，只影响 direction 归一。 |
| 15 | `direction` | `VARCHAR` | YES | 规范化方向枚举：dealtype_raw='B'→BUY；='S'→SELL；其他/缺失→UNKNOWN（tjyyb/yzxq 无方向列亦为 UNKNOWN，其买卖金额并列于 mrje/mcje） | 由 dealtype_raw 派生；不沿用源“非 B 即 sale”猜测（WEB-32）。 |
| 16 | `deallevel_raw` | `VARCHAR` | YES | 源 deallevel 原值（仅 yybxq rows1 有；枚举/语义未确认） | 客户端原样 Any；不强转数字。 |
| 17 | `mrje_raw` | `VARCHAR` | YES | 买入金额源值原文（保留字符串原样，如 '123.45'/'1.2万'；不做单位换算） | 三种方法均有；源值可为字符串/数字/None；canonical raw 为文本化原值（None→NULL）。 |
| 18 | `mrje` | `DECIMAL(24,4)` | YES | mrje_raw 去千分位逗号/空白后严格数值解析；无法解析→NULL；金额单位未确认（元/万元/亿元等），unit_confidence=low，禁止直接与元混算｜单位审计 2026-12-20：龙虎榜席位买入金额（元）；920575 最高买 765,558.6 元占日额 39.85M 的 1.92%；10 席位买卖合计 11.32M = 28.4%（high） | MAIN_CURRENCY；仅当 raw 为纯数值/千分位格式时可解析；带中文单位（万/亿）不猜换算，保留 raw 并置 NULL。 |
| 19 | `mcje_raw` | `VARCHAR` | YES | 卖出金额源值原文（保留字符串原样，不做单位换算） |  |
| 20 | `mcje` | `DECIMAL(24,4)` | YES | mcje_raw 严格数值解析；无法解析→NULL；金额单位未确认（unit_confidence=low），禁止与元混算｜单位审计 2026-12-20：龙虎榜席位卖出金额（元）；与 mrje 同量级/同表现（high） | MAIN_CURRENCY |
| 21 | `extra` | `JSON` | YES | 保真与上下文：raw_item（客户端输出的原始 dict，含 _yyb 等）、yyb_origin（ROW/REQUEST）、原始行（若从 ResultSets 取得）、未投影列、重建行号标记等 | 键用源字段名；未识别的服务端列不丢。 |

#### `web.mrfp_base_row`

MRFP 基础复盘行表：get_base 的四个输出列表（zqxy 赚钱效应、scrqg 市场人气股、zfqs 涨幅趋势/概念、zxzt 最新专题/热点）客户端不做任何字段映射/类型归一，行是 ColName/ColDes 键的原始 dict（拼音/未知列）。采用 typed 信封（trade_date/base_kind/source_table_index/source_row_index）+ payload_json 整行，不逐列建列、不猜拼音语义。

- 主键：`trade_date, base_kind, source_row_index`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `trade_date` | `DATE` | YES | 数据归属交易日：请求 date（空串=今日）或采集当地日期 | 四表输出键不含日期字段；需 ETL 上下文注入（本地时钟，非交易日/跨零点风险见 open_questions）。 |
| 2 | `base_kind` | `VARCHAR` | YES | 列表种类枚举：ZQXY=赚钱效应（zqxy, tables[1]）；SCRQG=市场人气股（scrqg, tables[2]）；ZFQS=涨幅趋势/概念（zfqs, tables[3]）；ZXZT=最新专题/热点（zxzt, tables[4]） | 中文含义来自源码注释；列表名拼写为拼音缩写。 |
| 3 | `source_table_index` | `SMALLINT` | YES | 源 ResultSets 表下标：ZQXY=1、SCRQG=2、ZFQS=3、ZXZT=4 | tables[0] 被客户端丢弃，tables[5+] 忽略。 |
| 4 | `source_row_index` | `INTEGER` | YES | 该列表表内 Content 行的 0-based 行序号（保留源顺序） | COUNT；参与主键。 |
| 5 | `payload_json` | `JSON` | YES | 原始行 dict 原样（键为 ColName 或 ColDes[].Name；值保持源类型/字符串），覆盖所有动态输出键 | COLUMN_MAP（zqdm/zqjc/zqsc/now/zdf/...）定义但全仓未引用（WEB-42），仅可作为候选语义；在实机确认前不提升 typed 列。 |
| 6 | `extra` | `JSON` | YES | 保真/上下文：列名清单（ColName/ColDes）、请求参数、raw_row（位置数组，若需）、parse flags |  |
| 7 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.mrfp.get_base |  |
| 8 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键。 |

#### `web.mrfp_chart_row`

今日盘面（jrpm）图表原始行表：get_jrpm / get_jrpm_semantic 的 charts 五个键（lb_data 连板数据、dbcrcgl 打板成功率、qxqg 情绪曲、zdfp 涨跌分布、zdfp_count 涨跌分布统计）在源码未语义化、列集合动态（ColName/ColDes 拼音/未知）；采用 typed 信封（trade_date/chart_kind/source_table_index/source_row_index）+ payload_json 整行，不为每列建列。

- 主键：`trade_date, chart_kind, source_row_index`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `trade_date` | `DATE` | YES | 数据归属交易日：请求 date（空串=今日）/采集当地日期；与同日 jrpm 表一致 | charts 行本身无日期列；由 ETL 上下文注入。 |
| 2 | `chart_kind` | `VARCHAR` | YES | 图表种类枚举：LB_DATA=连板数据（lb_data, tables[2]）；DBCRCGL=打板成功率（tables[3]）；QXQG=情绪曲（tables[4]）；ZDFP=涨跌分布（tables[5]）；ZDFP_COUNT=涨跌分布统计（tables[6]） | 映射自 charts 字典的 5 个输出键；仅当 tables 为空时 charts 才为 {}（此时无行）。 |
| 3 | `source_table_index` | `SMALLINT` | YES | 源 ResultSets 表下标（2..6，对应 lb_data..zdfp_count） | 保留原表位；表不足时对应空列表。 |
| 4 | `source_row_index` | `INTEGER` | YES | 该图表表内 Content 行的 0-based 行序号（保留源顺序） | COUNT；参与主键。 |
| 5 | `payload_json` | `JSON` | YES | 原始行 dict 原样（键为 ColName 或 ColDes[].Name；值保持源类型/字符串）；不建语义列 | 列集合随服务端变化，未文档化；要类型化需先实机确认列名/单位。 |
| 6 | `extra` | `JSON` | YES | 保真/上下文：列名清单（ColName/ColDes）、请求参数、raw_row（若需保留位置数组）、parse flags |  |
| 7 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.mrfp.get_jrpm（get_jrpm_semantic 原样透传 charts，不语义化；WEB-42） |  |
| 8 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键。 |

#### `web.mrfp_jrpm_stats`

今日盘面（jrpm）统计语义表：一行/交易日，承载 get_jrpm_semantic.stats 全部输出键（date、market_heat、昨日涨停基数、涨跌停/炸板、涨停增加率、封板成功率、昨日涨停分布 5 桶、涨跌分布 23 桶）。字段为源码公式派生（硬编码权重 50/20/30、T057 未文档化）；原始 stats T 码 dict 整行存 payload_json，不逐 T 建列、不另建 raw 表。

- 主键：`trade_date`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `trade_date` | `DATE` | YES | 数据归属交易日：优先解析 stats.T001；否则请求 date（空串=今日）/采集当地日期；与 timeseries 同日一致 | T001 实际格式未验证。 |
| 2 | `date_raw` | `VARCHAR` | YES | 源输出 stats.date = stats.T001 原值（未格式化；可 None/数字/字符串） | 对应 get_jrpm_semantic.stats.date 输出键；保留 raw。 |
| 3 | `market_heat` | `INTEGER` | YES | 派生综合市场热度分：50*up_sum/(up_sum+down_sum) + 20*heat_limit_up/(heat_limit_up+heat_blast) + 30*heat_up/(heat_up+heat_down+heat_flat)，各分母 0 时该项为 0，最后 Python round（银行家舍入） | 权重 50/20/30 源码硬编码、业务出处未确认；up_sum=ΣT031..T040，down_sum=ΣT042..T051，heat_limit_up=max(0,T030-T057)，heat_blast=T055，heat_up=ΣT004..T013，heat_down=ΣT015..T024，heat_flat=T014；T057 未文档化（WEB-37）；量纲/满分未确认。 |
| 4 | `yesterday_limit_up_base` | `INTEGER` | YES | 昨日涨停基数：源 stats.T002（`_to_int`） | COUNT；缺失/非法→NULL（源→0）。 |
| 5 | `limit_up_count` | `INTEGER` | YES | 当日涨停家数：stats.T030（`_to_int`）；T030 缺失/非法时回退语义化 time_series 最后一行的 limit_up_count（T006） | COUNT；回退逻辑源自带；两者皆无→NULL（源→0）。 |
| 6 | `limit_down_count` | `INTEGER` | YES | 跌停家数：stats.T052；缺失/非法回退 time_series 最后一行 limit_down_count（T007） | COUNT；回退逻辑源自带。 |
| 7 | `blast_count` | `INTEGER` | YES | 炸板家数：stats.T055；缺失/非法回退 time_series 最后一行 blast_count（T008） | COUNT；回退逻辑源自带。 |
| 8 | `limit_up_increase_rate` | `DOUBLE` | YES | 涨停增加率（派生）：(limit_up - base) / base * 100；base 缺失/0→NULL（源返回 0） | PCT；源公式硬编码；base=0 时源 0 与真实 0% 不可分（WEB-37），canonical 用 NULL。 |
| 9 | `seal_success_rate` | `DOUBLE` | YES | 封板成功率（派生）：limit_up / (limit_up + blast) * 100；分母缺失/0→NULL（源返回 0） | PCT；源公式硬编码；缺失→0 的一致性问题见 WEB-37。 |
| 10 | `yesterday_limit_up_gte_7` | `INTEGER` | YES | 昨日涨停分布 gte_7：Σ _to_int(T004..T006) | COUNT；分桶边界 7/3/0/-3 与 T 区间源码硬编码（WEB-37）；部分缺按 0 计、全缺→NULL。 |
| 11 | `yesterday_limit_up_between_3_7` | `INTEGER` | YES | 昨日涨停分布 between_3_7：Σ _to_int(T007..T010) | COUNT；同上。 |
| 12 | `yesterday_limit_up_between_0_3` | `INTEGER` | YES | 昨日涨停分布 between_0_3：Σ _to_int(T011..T013) | COUNT；同上。 |
| 13 | `yesterday_limit_up_between_minus_3_0` | `INTEGER` | YES | 昨日涨停分布 between_minus_3_0：Σ _to_int(T015..T017) | COUNT；同上；T014 不参与昨日涨停分布（仅作 heat_flat）。 |
| 14 | `yesterday_limit_up_lte_minus_3` | `INTEGER` | YES | 昨日涨停分布 lte_minus_3：Σ _to_int(T018..T024) | COUNT；同上。 |
| 15 | `rise_fall_limit_up` | `INTEGER` | YES | 涨跌分布 limit_up：_to_int(T030) | COUNT；raw 值，缺失→NULL（源输出 0）；与 limit_up_count 的 fallback 不同。 |
| 16 | `rise_fall_up_1` | `INTEGER` | YES | 涨跌分布 up_1：_to_int(T031) | COUNT；原始 T031；缺失→NULL（源→0）。 |
| 17 | `rise_fall_up_2` | `INTEGER` | YES | 涨跌分布 up_2：_to_int(T032) | COUNT |
| 18 | `rise_fall_up_3` | `INTEGER` | YES | 涨跌分布 up_3：_to_int(T033) | COUNT |
| 19 | `rise_fall_up_4` | `INTEGER` | YES | 涨跌分布 up_4：_to_int(T034) | COUNT |
| 20 | `rise_fall_up_5` | `INTEGER` | YES | 涨跌分布 up_5：_to_int(T035) | COUNT |
| 21 | `rise_fall_up_6` | `INTEGER` | YES | 涨跌分布 up_6：_to_int(T036) | COUNT |
| 22 | `rise_fall_up_7` | `INTEGER` | YES | 涨跌分布 up_7：_to_int(T037) | COUNT |
| 23 | `rise_fall_up_8` | `INTEGER` | YES | 涨跌分布 up_8：_to_int(T038) | COUNT |
| 24 | `rise_fall_up_9` | `INTEGER` | YES | 涨跌分布 up_9：_to_int(T039) | COUNT |
| 25 | `rise_fall_up_10` | `INTEGER` | YES | 涨跌分布 up_10：_to_int(T040) | COUNT |
| 26 | `rise_fall_flat` | `INTEGER` | YES | 涨跌分布 flat：_to_int(T041) | COUNT |
| 27 | `rise_fall_down_1` | `INTEGER` | YES | 涨跌分布 down_1：_to_int(T042) | COUNT |
| 28 | `rise_fall_down_2` | `INTEGER` | YES | 涨跌分布 down_2：_to_int(T043) | COUNT |
| 29 | `rise_fall_down_3` | `INTEGER` | YES | 涨跌分布 down_3：_to_int(T044) | COUNT |
| 30 | `rise_fall_down_4` | `INTEGER` | YES | 涨跌分布 down_4：_to_int(T045) | COUNT |
| 31 | `rise_fall_down_5` | `INTEGER` | YES | 涨跌分布 down_5：_to_int(T046) | COUNT |
| 32 | `rise_fall_down_6` | `INTEGER` | YES | 涨跌分布 down_6：_to_int(T047) | COUNT |
| 33 | `rise_fall_down_7` | `INTEGER` | YES | 涨跌分布 down_7：_to_int(T048) | COUNT |
| 34 | `rise_fall_down_8` | `INTEGER` | YES | 涨跌分布 down_8：_to_int(T049) | COUNT |
| 35 | `rise_fall_down_9` | `INTEGER` | YES | 涨跌分布 down_9：_to_int(T050) | COUNT |
| 36 | `rise_fall_down_10` | `INTEGER` | YES | 涨跌分布 down_10：_to_int(T051) | COUNT |
| 37 | `rise_fall_limit_down` | `INTEGER` | YES | 涨跌分布 limit_down：_to_int(T052) | COUNT；缺失→NULL（源→0）。 |
| 38 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.mrfp.get_jrpm（底层远程方法；get_jrpm_semantic 为本地语义视图） |  |
| 39 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键。 |
| 40 | `payload_json` | `JSON` | YES | 原始 stats T 码行 dict 原样（tables[1].rows[0]；含 T001..T057 等所有 T 码、原始缩放/类型） | 保留未映射 T 码（T053/T054/T057 等）与缺失信息；raw 与 semantic 不重复落两份。 |
| 41 | `extra` | `JSON` | YES | 派生元数据：derived_by、fallback_used 标记、sum_missing_codes、weights、notes（缺失→0 vs NULL） |  |

#### `web.mrfp_jrpm_timeseries`

今日盘面（jrpm）分时语义表：由 get_jrpm_semantic 的 time_series[] 语义字段构成规范视图（涨跌/平盘家数、涨跌停、炸板、6 档市值涨幅、昨日涨停股平均涨幅），一行一个分时序号（250 分钟口径未强制，源注释 1~240；09:30–11:29 + 13:00–14:59 由派生 time_label 表示）。原始 T 码不另建 raw 表/不逐 T 建列：整行 raw T 码 dict 存 payload_json（含未映射的 T009/T017+ 等）。source_protocol 记底层远程方法 web.mrfp.get_jrpm（get_jrpm_semantic 为本地视图）。

- 主键：`trade_date, source_row_index`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `trade_date` | `DATE` | YES | 数据归属交易日：优先解析 stats.T001（源注释“date”）；不可解析时用请求 date（get_jrpm_semantic(date=...)；空串=今日）或采集当地日期；由 ETL 在整批一致地确定 | T001 实际格式（YYYYMMDD/YYYY-MM-DD/带时间）未验证；trade_date 必须对同日所有 jrpm 行一致。请求 date 为空时需采集上下文补日期（本地时钟，非交易日/跨零点风险）。 |
| 2 | `source_row_index` | `INTEGER` | YES | 该行在本日 tables[0].rows 中的 0-based 源行序；作为保真/PK 键，防止 T002 缺失回退行号与显式 T002 相撞或重复 T002 覆盖丢行。 | COUNT；由采集层按响应行序赋值；同一响应重放同值（幂等）。 |
| 3 | `time_index` | `INTEGER` | YES | 分时序号属性：源 T002（`_to_int(T002, index+1)`）；T002 缺失/非法时回退为行号 index+1（0-based→1）。**不单独承担唯一性**：T002 未验证，可能与回退值/其他行重复；(`trade_date`,`time_index`) 唯一性仅作 DQ 校验。 | 源注释 1~240；T002 实际范围/是否连续未验证；不强制夹紧到 240（源 time 标签函数会夹紧）。参与主键。 |
| 4 | `time_label` | `TIME` | YES | 派生分时标签 `_mrfp_time_label(time_index)`：1→09:30、120→11:29、121→13:00、240→14:59（越界夹紧到 1/240，产生重复标签） | 源码写死 09:30 起、不含 11:30/15:00；若服务端 240 根为 09:31–11:30/13:01–15:00，则整体早 1 分钟且缺收盘点（WEB-38，未验证）。 |
| 5 | `rise_count` | `INTEGER` | YES | 上涨家数：源 T003（`_to_int`） | COUNT；源缺失/非法→0；canonical 缺失/非法→NULL（raw 在 payload_json）。 |
| 6 | `flat_count` | `INTEGER` | YES | 平盘家数：源 T004 | COUNT；缺失→NULL（源 helper→0）。 |
| 7 | `fall_count` | `INTEGER` | YES | 下跌家数：源 T005 | COUNT；缺失→NULL（源 helper→0）。 |
| 8 | `limit_up_count` | `INTEGER` | YES | 涨停家数：源 T006 | COUNT；缺失→NULL（源 helper→0）。 |
| 9 | `limit_down_count` | `INTEGER` | YES | 跌停家数：源 T007 | COUNT；缺失→NULL（源 helper→0）。 |
| 10 | `blast_count` | `INTEGER` | YES | 炸板家数：源 T008 | COUNT；缺失→NULL（源 helper→0）。 |
| 11 | `mcap_rise_above_100b_pct` | `DOUBLE` | YES | 市值分档涨幅：源 T010 / 100（对应语义键 market_cap_rise.above_100b；按键名疑为 >1000 亿档） | PCT；T010..T016 源码注释“百分比*100”，除 100 得百分点；档位边界/币种仅按英文键推断，未确认；缺失/非法→NULL（源 _to_float→0）。 |
| 12 | `mcap_rise_between_50b_100b_pct` | `DOUBLE` | YES | 市值分档涨幅：源 T011 / 100（market_cap_rise.50b_100b） | PCT；档位边界未确认（见上）。 |
| 13 | `mcap_rise_between_20b_50b_pct` | `DOUBLE` | YES | 市值分档涨幅：源 T012 / 100（market_cap_rise.20b_50b） | PCT；档位边界未确认（见上）。 |
| 14 | `mcap_rise_between_10b_20b_pct` | `DOUBLE` | YES | 市值分档涨幅：源 T013 / 100（market_cap_rise.10b_20b） | PCT；档位边界未确认（见上）。 |
| 15 | `mcap_rise_between_5b_10b_pct` | `DOUBLE` | YES | 市值分档涨幅：源 T014 / 100（market_cap_rise.5b_10b） | PCT；档位边界未确认（见上）。注意 stats 里 T014 另被当作 heat_flat（语义复用存疑，WEB-37）。 |
| 16 | `mcap_rise_below_5b_pct` | `DOUBLE` | YES | 市值分档涨幅：源 T015 / 100（market_cap_rise.below_5b） | PCT；档位边界未确认（见上）。 |
| 17 | `yesterday_limit_up_avg_rise_pct` | `DOUBLE` | YES | 昨日涨停股平均涨幅：源 T016 / 100（源注释“百分比*100”） | PCT；缺失/非法→NULL（源 _to_float→0）；缩放假设未在所有日期验证。 |
| 18 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.mrfp.get_jrpm（底层远程方法；get_jrpm_semantic 为本地语义视图，记录在 extra.derived_by） | 同一逻辑行可能由 get_jrpm 原始输出或 get_jrpm_semantic 视图写入；统一记远程方法避免双行。 |
| 19 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键；同 trade_date+time_index 重抓 upsert 更新。 |
| 20 | `payload_json` | `JSON` | YES | 原始 T 码行 dict 原样（tables[0].rows 元素，如 {"T002":...,"T003":...}）；保留全部原始值、原始缩放与未映射 T 码（T009/T017+ 等） | raw 与 semantic 不重复落两份：semantic 为规范列，raw T 码在此列保存。源为 None 的 T 码保留 null。 |
| 21 | `extra` | `JSON` | YES | 语义化派生元数据：derived_by='web.mrfp.get_jrpm_semantic'、derivation_version、t002_fallback、missing_t_codes、notes（如 0/缺失区分） | 不要在此重复整行 raw；raw 在 payload_json。 |

#### `web.mrfp_latest_rq`

MRFP 最新可用复盘日期观察表：get_latest_rq 从 tables[0].rows[0] 依列顺序取第一个 truthy 值 → str(v)[:10].replace('-','') → 字符串（失败/空/异常→''）。保留 raw 字符串、严格解析的 DATE、原始首行 payload 与错误/空标记；不用它替代 ref.trading_day。

- 主键：`source_protocol, request_key, observed_at`
- 分区：`year(observed_at), month(observed_at)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 参与主键；无缓存每次网络。 |
| 2 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.mrfp.get_latest_rq |  |
| 3 | `request_key` | `VARCHAR` | YES | 请求上下文键 `type=rq&limit=30`（Params ['0','rq','',0,30] 固定） | 参与主键。 |
| 4 | `latest_rq_raw` | `VARCHAR` | YES | 客户端输出字符串：首行首个 truthy 值 → str(v)[:10].replace('-','')；无行/空/异常→'' | 首列不一定是日期（WEB-36）；'' 既可能空也可能异常，见 extra.status。非日期值也原样保存不校验。 |
| 5 | `latest_trade_date` | `DATE` | YES | latest_rq_raw 严格 8 位 YYYYMMDD 解析成功时的日期；否则 NULL | 派生列；不把非日期值强行当交易日。 |
| 6 | `payload_json` | `JSON` | YES | tables[0].rows[0] 原始行 dict（所有列；无行/异常→NULL） | 用于追溯首个 truthy 值来自哪列及原始列序。 |
| 7 | `extra` | `JSON` | YES | 采集/解析补充：status（OK/EMPTY_OR_ERROR）、column_count、异常信息、首个 truthy 列名等 | 客户端捕获异常只 log.error 不重抛；异常信息可由采集侧补充。 |

#### `web.mrfp_rdgl_row`

热点概览（rdgl）原始行表：get_rdgl 返回 {rdgl_dict, list}，list 为 tables[0] 的 T 码原始行（列名/含义未文档化）；rdgl_dict 是 list 按 T003[:5] 建的派生映射（重复键后者覆盖）。canonical 保留全部源行（不因 dict 覆盖丢行），提升 rdgl_key/t003_raw，其余 T 码整行进 payload_json；rdgl_dict 可由视图重建。

- 主键：`trade_date, source_row_index`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `trade_date` | `DATE` | YES | 数据归属交易日：请求 date（空串=今日）或采集当地日期 | 行内 T003 被客户端当字典键（截前 5 字符），其语义未确认（可能为时间/代码），不用于推日期。 |
| 2 | `source_row_index` | `INTEGER` | YES | tables[0].rows 的 0-based 行序号（保留源顺序；重复 rdgl_key 的多行全部保留） | COUNT；参与主键；派生的 rdgl_dict 取 (trade_date, rdgl_key) 下最大 source_row_index 的行。 |
| 3 | `rdgl_key` | `VARCHAR` | YES | 源 rdgl_dict 的键 = `(T003 or '')[:5]`；T003 缺失/空→''（源保留空串键） | 第 6 字符起不参与键；重复键在源 dict 中后出现覆盖先出现（WEB-40）；canonical 不丢行。 |
| 4 | `t003_raw` | `VARCHAR` | YES | 源 T003 原值（语义未确认；仅知客户端用其前 5 字符作 rdgl_dict 键） | 可能为时间或代码等；不擅命名为 time。 |
| 5 | `payload_json` | `JSON` | YES | 源行 dict 原样（全部 T 码列 T001..Txxx 与值；保持原始类型/字符串） | 列名/单位未文档化，不逐 T 建列。 |
| 6 | `extra` | `JSON` | YES | 保真/上下文：请求参数、列名清单、是否 rdgl_dict 胜出（dict_winner）、parse flags |  |
| 7 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.mrfp.get_rdgl |  |
| 8 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键。 |

#### `web.mrfp_ztfx_snapshot`

涨停分析（ztfx）快照元信息表：承载 get_ztfx 输出的 total（=len(stock_rows)）与 columns（raw.ResultSets[1].ColName 原数组，不走 ColDes 回退）。行数据在 web.mrfp_ztfx_stock；groups 为派生视图。

- 主键：`trade_date`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `trade_date` | `DATE` | YES | 数据归属交易日：请求 date（空串=今日）或采集当地日期；与 web.mrfp_ztfx_stock 一致 |  |
| 2 | `total` | `INTEGER` | YES | 源输出 total = len(tables[1].rows)（含未分组/并入其他组的股票行） | COUNT；应与同日 web.mrfp_ztfx_stock 行数一致；用于对账。 |
| 3 | `columns_json` | `JSON` | YES | 源输出 columns = raw.ResultSets[1].ColName 原数组（可能 [] 或 NULL→[]；客户端只取 ColName，不取 ColDes 回退，与 _format_tables 不一致） | 保存为 JSON 数组；为空时仍保留 []，不从 payload_json 猜列名。 |
| 4 | `extra` | `JSON` | YES | 上下文：请求参数、rows2?（无）、table_count、error_info/空表标记、分组阈值/排序备注 | 不重复存行。 |
| 5 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.mrfp.get_ztfx |  |
| 6 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键。 |

#### `web.mrfp_ztfx_stock`

涨停分析（ztfx）个股行表：tables[1] 每行是拼音/未知列 dict（如 ztzt/ztyy/scfb 等），客户端额外派生 fmtZtyy 并原地写入行。canonical 只提升源码明确读取的三类字段（ztzt→theme/ztzt_raw、ztyy→ztyy_raw/fmt_ztyy、scfb→scfb_raw），其余全部保留在 payload_json/extra；按主题分组（groups/is_header/组序/其他组）是从本表派生的视图，不重复落物理表。

- 主键：`trade_date, source_row_index`
- 分区：`year(trade_date), month(trade_date)`
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `trade_date` | `DATE` | YES | 数据归属交易日：请求 date（空串=今日）或采集当地日期 | ztfx 行无确定日期列；由 ETL 上下文注入。 |
| 2 | `source_row_index` | `INTEGER` | YES | tables[1].rows 的 0-based 行序号（保留源顺序） | COUNT；参与主键；groups[].stocks 是这些行按主题重排后的引用，不产生新行。 |
| 3 | `theme` | `VARCHAR` | YES | 派生主题：`(ztzt or '').split(',')[0]`（第一个逗号前主题；空→NULL，对应源归入 others） | 由 ztzt_raw 派生；源 groups 的 theme 键；空主题行不建组。 |
| 4 | `ztzt_raw` | `VARCHAR` | YES | 源 ztzt 原值（涨停主题，可能逗号分隔多主题） | 源码 `(row.get('ztzt') or '').split(',')[0]` 取首个；多主题其余段未分组。 |
| 5 | `ztyy_raw` | `VARCHAR` | YES | 源 ztyy 原值（涨停原因，可能逗号分隔多原因） | COLUMN_MAP 标为“涨停原因”，该映射未被源码使用；字段名来自源码读键。 |
| 6 | `fmt_ztyy` | `VARCHAR` | YES | 派生：`','.join((ztyy or '').split(',')[:2])`（源在行 dict 中写入的 fmtZtyy，取前两个原因段） | 源原地修改行，list 与 groups[].stocks 都含此键；canonical 另作 typed 列，payload_json 中也保留（与源输出一致）。 |
| 7 | `scfb_raw` | `VARCHAR` | YES | 源 scfb 原值（get_ztfx 组内排序键；COLUMN_MAP 标“首次封板”但该映射未被源码引用，格式/类型未验证） | 源码 `items.sort(key=lambda r: r.get('scfb',''))` 按字符串升序；显式 null/类型混杂会 TypeError（WEB-39）。canonical raw 保留，不擅转时间。 |
| 8 | `payload_json` | `JSON` | YES | get_ztfx 返回的行 dict 原样（全部源拼音列 + 派生 fmtZtyy）；覆盖所有动态输出键 | zqdm/zqjc/zqsc/now/zdf/zzfb/jt/jb/ztlx/jtjb/lhbpd/ztfhyy/date1/... 等均留在此（COLUMN_MAP 仅候选；未验证）。 |
| 9 | `extra` | `JSON` | YES | 保真/上下文：请求参数、原始列名、被丢弃列（若有 raw 响应）、parse flags、分组派生标记 | groups 分组结果不落物理行；如需可建视图（见 mapping notes）。 |
| 10 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.mrfp.get_ztfx |  |
| 11 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 非主键。 |

#### `web.topic_detail`

主题详情观察表：承载 get_topic_detail 的 topic_id/name/desc/keywords/topic_extra（源字段 extra）。选择独立 web.topic_detail 而不是并入 ref.board.attributes：详情是带 observed_at 的观测且字段有独立语义/类型漂移，ref.board 只保留身份/名称/类型主数据，二者不重复。引用 ref.board.board_id。

- 主键：`source_protocol, request_key, observed_at, source_row_index`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 参与主键。 |
| 2 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.zttz.get_topic_detail |  |
| 3 | `request_key` | `VARCHAR` | YES | 请求上下文键，格式 `code={code}&setcode={setcode}`（原样参数） | 客户端不校验 code/setcode 合法性；参与主键。 |
| 4 | `source_row_index` | `INTEGER` | YES | 响应拍平行 0-based 行序号；通常只有 1 行，但代码不限制 | COUNT |
| 5 | `board_id` | `VARCHAR` | YES | `ICFQS.{setcode}.{code}`；setcode/code 来自响应 row[0]/row[1]，均为 None/空时置 NULL（可回退请求上下文，需在 extra 标记） | 对应 ref.board.board_id；不把详情字段塞入 ref.board.attributes。 |
| 6 | `setcode_raw` | `VARCHAR` | YES | 源 setcode 原值（row[0]；None→''） |  |
| 7 | `code_raw` | `VARCHAR` | YES | 源 code 原值（row[1]；None→''） |  |
| 8 | `topic_id` | `VARCHAR` | YES | 主题内部 ID（row[2] 原值归一为文本；源未 str 归一，可为 None/数字；raw 在 extra.raw_row） | 语义/唯一性/与 code 关系未确认；不假设等于 board_id。 |
| 9 | `board_name` | `VARCHAR` | YES | 主题名称（row[4] name；源未 str 归一，canonical 转文本） | 同步 ref.board.board_name。 |
| 10 | `description` | `VARCHAR` | YES | 主题描述（row[5] desc；源未 str 归一，可 None/数字，canonical 转文本） | 非空文本原样保留。 |
| 11 | `keywords` | `JSON` | YES | 关键词：row[6]。list→JSON 数组；以 '[' 开头的合法 JSON 字符串→解析后的 JSON；其他非空字符串→JSON 字符串（保留原类型漂移）；None/缺列→NULL；非法 '[' 字符串→NULL 且 extra.keywords_parse_error 记录原文 | 源对以 '[' 开头的非法 JSON 直接 json.loads 抛 JSONDecodeError 使整次调用失败（WEB-20）；canonical ETL 不得因解析崩溃，raw 保留。源缺列时输出 []，canonical 记 NULL 并据 raw_row 可辨。 |
| 12 | `topic_extra` | `VARCHAR` | YES | 源字段 row[3] extra（“扩展信息”）；语义/格式未确认，原样保留文本 | 命名为 topic_extra 以区别于 catch-all extra JSON；与 ref.board.attributes 无关。 |
| 13 | `extra` | `JSON` | YES | 保真/解析侧面：raw_row（原始行数组，若从原始 TQL 取得）、keywords_raw、keywords_parse_error、fallback flags 等 | 未投影列/未知列用源字段名/位号；完整响应建议同时落 ops.raw_payload。 |

#### `web.topic_listing`

主题列表统一观察表：归并 get_topic_list_raw（LIST 分页）、search_topics（SEARCH）、get_new_topics（NEW）、get_hot_topics（HOT）、get_top_topics（LEADER）五种列表输出。一行是某次抓取观测中的一个主题条目；同一主题在不同 list_kind/请求/时间下各留观测，不覆盖。主题主数据（board_id/name/type）同步归并/引用 ref.board；本表不存 ref.board 已承载的身份字段副本之外的详情（详情见 web.topic_detail）。

- 主键：`source_protocol, list_kind, request_key, observed_at, source_row_index`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 同一次调用返回的所有行共享同一值；参与主键，用于保留快照版本。 |
| 2 | `source_protocol` | `VARCHAR` | YES | 产生该行的协议 id（catalog.json 原样） | 取值为上述 5 个之一。 |
| 3 | `list_kind` | `VARCHAR` | YES | 列表种类枚举：LIST=主题列表分页；SEARCH=关键词搜索；NEW=新增题材；HOT=热门主题；LEADER=领涨/热门板块榜（get_top_topics） | 由调用方法决定，不是源字段；查询时必须按 list_kind 过滤。 |
| 4 | `request_key` | `VARCHAR` | YES | 规范化请求上下文键（可读、确定、可复现） | 格式：LIST→`page={page}&setcode={setcode}&category={category}`；SEARCH→`keyword={keyword}`；NEW→`-`；HOT→`-`；LEADER→`topn={topn}`。参与主键，用于区分页/筛选/关键词。 |
| 5 | `request_page` | `INTEGER` | YES | 请求页码（仅 LIST；源 1-based，客户端不校验 0/负数） | 其他 list_kind 为 NULL。 |
| 6 | `request_setcode` | `VARCHAR` | YES | 请求的板块类型过滤原值（仅 LIST；空串=不过滤） | 仅影响服务端查询，客户端不做本地过滤；保留原串（含空串）。 |
| 7 | `request_category` | `VARCHAR` | YES | 请求的行业分类过滤原值（仅 LIST；空串=不过滤，如 X11/D01） | 与 setcode 以 `\|` 拼入 Params[1]。 |
| 8 | `request_keyword` | `VARCHAR` | YES | 搜索关键词（仅 SEARCH） | 第三参固定 `"0"` 含义未知。 |
| 9 | `request_topn` | `INTEGER` | YES | get_top_topics 请求的 topn（默认 10，原样发送不夹紧；响应不按 topn 本地截断） | 仅 LEADER。 |
| 10 | `source_row_index` | `INTEGER` | YES | 该行在响应 `_iter_result_rows` 拍平后的 0-based 行序号（保留源顺序与重复项） | COUNT；主键组成部分；不假设业务排名。多 ResultSets 会被拍平（WEB-18），行号按拍平顺序。 |
| 11 | `board_id` | `VARCHAR` | YES | 规范主题/板块 ID：`ICFQS.{setcode}.{code}`；仅当 setcode、code 非空且不为字面量 'None' 时生成 | 空/显式 null setcode 被客户端输出为 ''/'None'（WEB-19）时置 NULL，不伪造 setcode；原始 setcode/code 仍保留。对应 ref.board.board_id。 |
| 12 | `setcode_raw` | `VARCHAR` | YES | 源 setcode 原值（板块类型编码 1/2/4/5/6 或异常/空） | None 由 `str()` 变成 'None' 时无法从客户端输出区分；ETL 应优先取原始 TQL。映射 ref.board.board_type_raw/setcode。 |
| 13 | `board_type` | `VARCHAR` | YES | setcode 规范化类型枚举：1→TOPIC、2→CONCEPT、4→STYLE、5→REGION、6→INDUSTRY；其他/空→UNKNOWN（中文标签可由枚举派生） | 对应客户端 setcode_name（普通主题/概念板块/风格板块/地域板块/行业板块）；不重复存中文字符串。与 ref.board.board_type 对齐。 |
| 14 | `board_symbol_raw` | `VARCHAR` | YES | 源主题/板块代码原值（code） | 保留原字符串；对应 ref.board.board_symbol_raw/board_code。 |
| 15 | `board_name` | `VARCHAR` | YES | 主题/板块名称原值（name） | 对应 ref.board.board_name。 |
| 16 | `category` | `VARCHAR` | YES | 行业分类原值（仅 LIST 的 row[3]，如 X11/有色；SEARCH/NEW/HOT/LEADER 不返回） | 客户端注明“行业分类（有色/化工/石油…）”；源格式/编码未验证。 |
| 17 | `related_board_code_raw` | `VARCHAR` | YES | 关联板块代码（源 row[4] 的 board 扩展 JSON/list 首元素 code，如 BK0599；客户端只取首元素） | 关联板块与主题自身 code 是不同实体；setcode 未随附，不生成 related_board_id。多板块完整值在 extra.board_raw（WEB-27）。 |
| 18 | `related_board_name` | `VARCHAR` | YES | 关联板块名称（board 扩展首元素 name） | 解析失败时客户端返回空串；canonical 空串→NULL，原始值/完整列表进 extra。 |
| 19 | `rank_raw` | `VARCHAR` | YES | 源排名原值（仅 HOT 的 row[0]，字符串） | LEADER 客户端未消费排名列；顺序由 source_row_index 保留。HOT 排名起算值/是否连续未验证。 |
| 20 | `rank` | `INTEGER` | YES | rank_raw 严格整数解析结果（可解析时；否则 NULL） | COUNT；由 rank_raw 派生；0/1-based 未验证。 |
| 21 | `item_date_raw` | `VARCHAR` | YES | 主题日期原值（NEW 的 row[3]、HOT 的 row[4]，注为 YYYYMMDD；LIST/SEARCH/LEADER 无此列） | 客户端不格式化；源格式仅注释说明，未实机验证。 |
| 22 | `item_date` | `DATE` | YES | item_date_raw 严格解析的日期（YYYYMMDD 或 YYYY-MM-DD；不合法→NULL，raw 保留） | 派生列；不改变 raw 值。 |
| 23 | `update_time_raw` | `VARCHAR` | YES | update_time 原值（仅 LIST 的 row[5]；源未说明格式，不擅自解析为 TIMESTAMP） | 格式待确认；缓存方法也用它排序/比较（且增量比较排除该字段，WEB-23）。 |
| 24 | `tag` | `VARCHAR` | YES | 状态标记（仅 HOT 的 row[5]，如 '预'/'热'） | 源码注释专门说明第 6 列是状态标记、不是成分股数量；取值域未枚举。 |
| 25 | `description` | `VARCHAR` | YES | 描述说明（NEW 的 row[4]、HOT 的 row[6] desc） | 原样字符串；无分隔语义。 |
| 26 | `stocks_text` | `VARCHAR` | YES | 关联成分股描述原串（仅 NEW 的 row[5]；未结构化为列表） | 源码注释“关联成分股描述”，格式未定义；不解析为代码，需要时另做文本抽取并记 provenance。 |
| 27 | `url` | `VARCHAR` | YES | 相关链接（仅 HOT 的 row[7]） | 源未校验 URL 合法性。 |
| 28 | `extra` | `JSON` | YES | 未投影/未知列与解析保真：board_raw（完整 board 值）、raw_row（原始行数组，若从原始 TQL 取得）、parse flags 等；键用源字段名/位号 | 客户端只返回 dataclass 投影时，row[6+]、多板块、被丢弃列无法恢复；完整响应建议同时落 ops.raw_payload。 |

#### `web.topic_quote_batch`

get_topic_quotes 响应级元数据表：补 G16 缺口，承载 meta.req_id/meta.date/meta.time/meta.total_num 与 board_count；一次实际调用一行（不按 board 重复）。date/time 的解析结果同时用于 md.board_quote_snapshot.trade_date/quote_at 与 md.quote_snapshot.trade_date/quote_at（md 行不重复存 req_id/total_num）；本表保留响应级 raw 原值（raw_meta）与严格解析列。

- 主键：`source_protocol, request_key, observed_at`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.hq.get_topic_quotes（catalog 原样） | 固定值，参与主键。 |
| 2 | `request_key` | `VARCHAR` | YES | 请求上下文键：`code_list={setcode}:{code}[,{setcode}:{code}...]`（按请求顺序、重复保留；空 code_list 短路不写行） | 参与主键；与 md.board_quote_snapshot/md.quote_snapshot 的 batch_id 同值，用于关联同批 md 行。 |
| 3 | `batch_id` | `VARCHAR` | YES | 批次 id = request_key（与 md.*.batch_id 对齐；同一调用写入的 board_quote/quote 行使用同一值） | 非主键；若上游另有批次 ID 可放 extra.external_batch_id。 |
| 4 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 参与主键；同一次调用所有行（含 md 行）共享。 |
| 5 | `req_id_raw` | `VARCHAR` | YES | 响应 meta.req_id 的文本形式：`str(row0[0])`；meta 行缺失→''（客户端默认 TopicQuotesMeta.req_id=''） | raw 原值/原类型在 raw_meta.req_id；'' 可能来自缺失/空值，不当作真实请求 ID；语义/唯一性待确认。 |
| 6 | `date_raw` | `VARCHAR` | YES | 响应 meta.date 原字符串（`str(row0[1])`；缺失→''） | 格式未验证（YYYYMMDD/YYYY-MM-DD/带时间），不擅自格式化；raw_meta.date 保留原类型值。 |
| 7 | `as_of_date` | `DATE` | YES | date_raw 严格解析的日期（YYYYMMDD 或 YYYY-MM-DD；不合法/空→NULL） | 派生列；md 行的 trade_date 解析失败时回退采集当地交易日（本列仍 NULL，不混淆）。 |
| 8 | `time_raw` | `VARCHAR` | YES | 响应 meta.time 原字符串（`str(row0[2])`；缺失→''） | 格式未验证（HH:MM / HH:MM:SS / 时间戳等）；raw_meta.time 保留原类型值。 |
| 9 | `as_of_time` | `TIMESTAMP` | YES | date_raw+time_raw 严格解析后组合的 TIMESTAMP（交易所当地墙钟；date 或 time 不可解析→NULL） | 派生列；与 as_of_date、time_raw 对应；md quote_at 可直接采用该值（成功时 quote_at_basis='SOURCE'），解析失败回退采集时刻（basis='OBSERVED'）。 |
| 10 | `total_num` | `INTEGER` | YES | 响应 meta.total_num：`int(row0[3]) if str(row0[3]).isdigit() else NULL`（50.0/-1/' 5 '→NULL，WEB-13） | COUNT；语义未验证（总记录数/请求条数/返回条数）；raw 原值在 raw_meta.total_num；空 code_list 短路返回的 total_num=0 不写行。 |
| 11 | `board_count` | `INTEGER` | YES | 本次响应实际输出的 boards 行数 = len(boards)（客户端按请求顺序重排/过滤后；重复请求 code 重复计，未请求/缺失 code 不计） | COUNT；与 md.board_quote_snapshot 本批行数应一致；ResultSets[1] 原始行数可能不同，记 extra.response_board_rows。 |
| 12 | `raw_meta` | `JSON` | YES | 响应 meta 原始值 dict：{"req_id":row0[0]或null, "date":row0[1]或null, "time":row0[2]或null, "total_num":row0[3]或null}（取自 ResultSets[0].Content[0] 原值/原类型，未 str/int 归一） | meta 行缺失→四键 null；row0[4+] 未读取列在 extra.raw_meta_row。 |
| 13 | `extra` | `JSON` | YES | 响应/请求上下文：code_list 有序数组、重复 code 标记、meta_row_present、response_board_rows（ResultSets[1] 原始行数）、raw_meta_row、parse flags 等 | 不重复 raw_meta；完整原始响应可选落 ops.raw_payload。 |

#### `web.tql_raw_response`

未定型 TQLEX 响应原样落库：get_events（ZT_EVENTS 00401）原样返回 _post_tql 的 dict，结构未定义；不虚构列，整个响应 dict 存 response_json，附派生计数与原始 ErrorCode/ErrorInfo 文本。待远端结构确认后再提升 typed 表，本表保留作原始账本。

- 主键：`source_protocol, request_key, observed_at`
- 分区：—
- 现有行数：0

| # | 字段 | 类型 | 可空 | 说明 | 单位/备注 |
|---:|---|---|---|---|---|
| 1 | `observed_at` | `TIMESTAMP` | YES | 采集/入库时刻（UTC）；由采集上下文注入；行情/业务时点见各表对应 date/time 列。 | 参与主键。 |
| 2 | `source_protocol` | `VARCHAR` | YES | 来源协议 id：web.zttz.get_events |  |
| 3 | `request_key` | `VARCHAR` | YES | 请求上下文键，格式 `op=00401&p1=&p2=10`（Params 原样） | 后两参写死，无公开入参。 |
| 4 | `response_json` | `JSON` | YES | 原始 TQLEX 响应整体（`_post_tql` 返回的 dict 逐字保留；含 ResultSets、ErrorCode、ErrorInfo 及任何未知顶层键） | 结构未定义，不拆列；大 payload 注意 JSON 体积。完整 HTTP 原始字节可另存 ops.raw_payload。 |
| 5 | `result_set_count` | `INTEGER` | YES | 派生辅助：len(ResultSets)（为数组时；否则 NULL） | COUNT；不解释表内容/列名；仅便于分区裁剪与监控。 |
| 6 | `error_code_raw` | `VARCHAR` | YES | ErrorCode 原值转文本（保留 JSON 原值于 response_json；不假设数字/字符串类型，也不做成功判定） | 客户端 get_events 不校验 ErrorCode（WEB-01）；成功响应类型未验证。 |
| 7 | `error_info` | `VARCHAR` | YES | ErrorInfo 原值文本（可空） |  |
| 8 | `extra` | `JSON` | YES | 采集侧补充：解析/HTTP 异常、Content 行数统计、结构确认/提升备注；未知顶层键仍在 response_json 中 |  |

## 3. 语义状态库：3 张运行时表

默认文件位置：`data/warehouse/2026_12_semantic.duckdb`。schema 名为 `serve`。这些表由 `cpp_server/src/store.cpp` 创建，不是 Parquet 仓库的一部分。

| 表 | 列数 | 主键 | 用途 |
|---|---:|---|---|
| `serve.snapshots` | 15 | kind, market_key, code, series_key, trade_date, window_start, window_count | 核心数值时序快照元数据、TTL、finalized 状态 |
| `serve.points` | 27 | 同上 + point_index | 核心数值时序的结构化点位 |
| `serve.documents` | 7 | kind, identity | 54 个通用数据协议的命名字段 JSON 文档、TTL、finalized 状态 |

### 3.1 `serve.snapshots`

| # | 字段 | 类型 | 可空 | 主键 | 说明 |
|---:|---|---|---|---|---|
| 1 | `kind` | `VARCHAR` | NO | YES | 快照类型：kline / tick_live / tick_hist / hist_orders |
| 2 | `market_key` | `VARCHAR` | NO | YES | 市场键 CN.SZ/CN.SH/CN.BJ |
| 3 | `code` | `VARCHAR` | NO | YES | 证券代码 |
| 4 | `series_key` | `VARCHAR` | NO | YES | 同一类型内的查询参数串（K线周期、起止参数等） |
| 5 | `trade_date` | `VARCHAR` | NO | YES | 交易日；K线固定为 1970-01-01 |
| 6 | `window_start` | `INTEGER` | NO | YES | 请求窗口起点偏移 |
| 7 | `window_count` | `INTEGER` | NO | YES | 请求窗口数量 |
| 8 | `row_count` | `INTEGER` | NO | NO | points 行数 |
| 9 | `header1` | `BIGINT` | YES | NO | 协议头保留值 1 |
| 10 | `header2` | `BIGINT` | YES | NO | 协议头保留值 2 |
| 11 | `header3` | `BIGINT` | YES | NO | 协议头保留值 3 |
| 12 | `pre_close` | `DOUBLE` | YES | NO | HistoryOrders 的昨收 |
| 13 | `observed_ms` | `BIGINT` | NO | NO | 成功解析/落库的 epoch 毫秒 |
| 14 | `expires_ms` | `BIGINT` | NO | NO | TTL 到期 epoch 毫秒；历史快照为 0 |
| 15 | `finalized` | `BOOLEAN` | NO | NO | 历史冻结标记 |

### 3.2 `serve.points`

| # | 字段 | 类型 | 可空 | 主键 | 说明 |
|---:|---|---|---|---|---|
| 1 | `kind` | `VARCHAR` | NO | YES | 快照类型 |
| 2 | `market_key` | `VARCHAR` | NO | YES | 市场键 |
| 3 | `code` | `VARCHAR` | NO | YES | 证券代码 |
| 4 | `series_key` | `VARCHAR` | NO | YES | 查询参数串 |
| 5 | `trade_date` | `VARCHAR` | NO | YES | 交易日 |
| 6 | `window_start` | `INTEGER` | NO | YES | 窗口起点 |
| 7 | `window_count` | `INTEGER` | NO | YES | 窗口数量 |
| 8 | `point_index` | `INTEGER` | NO | YES | 点序号（0 起） |
| 9 | `date_num` | `BIGINT` | YES | NO | K线原始日期编号（daily YYYYMMDD；分钟编码） |
| 10 | `open_raw` | `BIGINT` | YES | NO | K线开盘原始整数 |
| 11 | `high_raw` | `BIGINT` | YES | NO | K线最高原始整数 |
| 12 | `low_raw` | `BIGINT` | YES | NO | K线最低原始整数 |
| 13 | `close_raw` | `BIGINT` | YES | NO | K线收盘原始整数 |
| 14 | `volume_raw` | `DOUBLE` | YES | NO | K线 float32 成交量（解码后的数值） |
| 15 | `amount` | `DOUBLE` | YES | NO | K线 float32 成交额 |
| 16 | `up_count` | `INTEGER` | YES | NO | K线可选上涨家数 |
| 17 | `down_count` | `INTEGER` | YES | NO | K线可选下跌家数 |
| 18 | `has_counts` | `BOOLEAN` | YES | NO | K线是否带可选涨跌家数尾字段 |
| 19 | `price_delta` | `BIGINT` | YES | NO | 分时/逐笔价格增量 |
| 20 | `avg_delta` | `BIGINT` | YES | NO | 分时/逐笔均价增量 |
| 21 | `volume_delta` | `BIGINT` | YES | NO | 分时/逐笔成交量增量 |
| 22 | `last_raw` | `BIGINT` | YES | NO | HistoryOrders 累计价格原始值 |
| 23 | `avg_scaled` | `BIGINT` | YES | NO | HistoryOrders 缩放均价（×10000） |
| 24 | `price` | `BIGINT` | YES | NO | 分时解码后的当前价格原始值 |
| 25 | `avg_price` | `BIGINT` | YES | NO | 分时解码后的均价原始值 |
| 26 | `volume` | `BIGINT` | YES | NO | 分时解码后的成交量 |
| 27 | `observed_ms` | `BIGINT` | NO | NO | 该点的观测 epoch 毫秒 |

### 3.3 `serve.documents`

| # | 字段 | 类型 | 可空 | 主键 | 说明 |
|---:|---|---|---|---|---|
| 1 | `kind` | `VARCHAR` | NO | YES | 注册 codec 名，如 quotation.QuotesList |
| 2 | `identity` | `VARCHAR` | NO | YES | 归一化请求 hex（去掉 customize 后的完整请求） |
| 3 | `msg_id` | `INTEGER` | NO | NO | 旧客户端消息号 |
| 4 | `document_json` | `VARCHAR` | NO | NO | 命名字段的 JSON 文档（数组、数值、文本 hex、float bits） |
| 5 | `observed_ms` | `BIGINT` | NO | NO | 成功解析/落库的 epoch 毫秒 |
| 6 | `expires_ms` | `BIGINT` | NO | NO | TTL 到期 epoch 毫秒；历史文档为 0 |
| 7 | `finalized` | `BOOLEAN` | NO | NO | 历史冻结标记 |

## 4. DuckDB 视图（不是物理表）

- `md.bar`
- `md.intraday_minute_meta`
- `md.intraday_minute`
- `md.quote_snapshot`
- `md.quote_metric`
- `fund.company_finance`
- `fund.corporate_action`
- `ref.instrument`
- `ref.market`
- `ref.trading_day`
- `ref.trading_session`
- `ops.ingest_run`
- `ops.raw_payload`
- `ops.dataset_manifest`
- `ops.schema_version`
- `ops.replay_frames`

这些视图由 `schema/warehouse_views.sql` 定义，底层是 `data/warehouse/2026_12_parquet/` 的 Parquet 文件；`md.intraday_minute` 视图会按 storage v3 公式重算 `volume_shares` 与 `extra`。
