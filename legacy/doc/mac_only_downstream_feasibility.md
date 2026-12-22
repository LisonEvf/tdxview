# 下游只保留 MAC 协议：可行性考察

- 日期：2026-12-21
- 依据：旧客户端基线 `git e023190`（`opentdx/client/standardClient.py`、`extendedClient.py`、`macMixin.py`、`macStandardClient.py`、`macExtendedClient.py`）、当前服务 `schema/protocol_coverage.csv` 与 `cpp_server/src/codecs_*/extra_codecs.cpp`。
- 本文只做考察，不改协议或路由。

## 结论

**不能把下游完全收口为 MAC（`mac_quotation`，0x12xx）协议而仍声称“完整服务”。**

1. **MAC 没有 login；严格 MAC-only 连会话都建立不了。** 旧客户端里 `MacQuotationMixin` 是混入（mixin），不是完整客户端：
   `MacStandardClient(StandardClient, MacQuotationMixin)` 用 `StandardClient.login`（`quotation.Login` 0x000d），
   `MacExtendedClient(ExtendedClient, MacQuotationMixin)` 用 `ExtendedClient.login`（`ex_quotation.Login` 0x2454）。
   MAC 消息号里没有登录/心跳类型的入口。
2. **MAC 只覆盖部分数据协议。** `schema/protocol_coverage.csv` 的 family 归属：80 条中
   `mac_quotation` 15 条 + `ex_quotation/mac_quotation` 共享 1 条（0x2562）；
   58 条数据协议里 MAC 原生 12 条 + 共享 1 条 = **13/58**，其余 45 条是 quotation/ex。
3. **即使把“公共登录/心跳/文件控制”当作所有客户端共用的传输层，加入 MAC 数据协议后也仍有
   明确的业务缺口**（见 §3）；其中公司资料、成交量分布、指数动量/信息、历史逐笔委托单、
   ChartSampling、EX 表格等都是整类缺失，不是字段少一两个。
4. 可行定位：**“MAC 优先/可用”而不是“只保留 MAC”**。完整服务继续保留 std / mac / ex 三族；
   MAC 可作为行情、逐笔、板块、分时等能力的优先/低延迟入口，缺项回退到 std/ex。

## 1. 规模与旧客户端的真实依赖

| family（coverage 的标签） | 全部消息 | 其中数据协议（排除控制/流式透传） |
|---|---:|---:|
| `quotation`（标准） | 42 | 27 |
| `ex_quotation`（扩展） | 22 | 18 |
| `mac_quotation` | 15 | 12 |
| `ex_quotation/mac_quotation`（共享 0x2562） | 1 | 1 |
| **合计** | **80** | **58** |

旧客户端方法数（AST 统计，排除 `_` 开头的内部方法）：

- `StandardClient`：22 个公开方法
- `ExtendedClient`：16 个公开方法
- `MacQuotationMixin`：20 个公开方法

`MacQuotationMixin` 的 20 个方法不包含 `login`，并且两个“Mac 客户端”都继承父类才有登录：

```text
class MacStandardClient(StandardClient, MacQuotationMixin): ...
class MacExtendedClient(ExtendedClient, MacQuotationMixin): ...
```

也就是说，旧库里“用 Mac 客户端”并不等于“只发 MAC 消息”：例如 `MacStandardClient` 依然会通过
`StandardClient` 发 `quotation.K_Line`（0x0523）、`quotation.List` 等，`MacExtendedClient` 也仍会
通过 `ExtendedClient` 发 ex 的 K 线/列表等；Mac 只是增量能力。

还有一个间接依赖：`StandardClient._get_divisor()` 用 `quotation.List`（0x044d）构建 decimal 表，
`quotes_adjustment()` 用 `quotation.Finance`（0x0010）。只留 MAC 后，这些标准方法/单位换算
也不能原样工作，必须先重写或改用 MAC 返回的字段。

## 2. MAC 能覆盖/可能替代的部分

MAC 原生数据协议（12 条）：

| 消息 | 类 | 可用能力 |
|---|---|---|
| 0x1218 | SymbolBelongBoard / SymbolCapitalFlow | 股票归属板块、资金流 |
| 0x122a | SymbolInfo | 个股简要特征 |
| 0x122b | SymbolQuotes | 批量实时报价 |
| 0x122c | BoardMembersQuotes | 板块成分报价 |
| 0x122d | SymbolTickChart | 单日分时 |
| 0x122e | SymbolBar | 多周期 K 线（旧签名支持 `MARKET|EX_MARKET`、period/times/fq） |
| 0x122f | SymbolTransaction | 逐笔成交（旧方法支持 query_date） |
| 0x1231 | BoardList | 板块列表/计数 |
| 0x1237 | Unusual | 市场异动 |
| 0x123d | Auction | 竞价 |
| 0x123e | TickCharts | 多日分时 |
| 0x124a | KlineOffset | K 线可用记录数（旧解析器明确 returned=0，服务已按 no-cache 处理） |

共享的 0x2562（ex.F2562 / mac.GoodsList）覆盖扩展市场品种列表。
控制类还有 0x120f ServerInfo、0x1215 FileList、0x1217 FileDownload。

**候选对应关系**（是“有 MAC 入口”，不等于逐字段、逐市场已验证等价）：

| 现有能力 | 标准/扩展入口 | MAC 候选 |
|---|---|---|
| 实时报价 | 0x054c Quotes、0x053e QuotesDetail、0x122b SymbolQuotes | 0x122b；0x122a 可补简要特征 |
| 多周期 K 线 | 0x0523/0x052d、ex 0x23ff/0x2489 | 0x122e SymbolBar（支持 fq/period，可能替代） |
| 分时 | 0x0537/0x0feb、ex 0x248b/0x248c | 0x122d/0x123e（单日/多日） |
| 逐笔成交 | 0x0fc5/0x0fb5/0x0fc6/0x2412 | 0x122f SymbolTransaction（含 query_date） |
| 异动/竞价 | 0x0563/0x056a | 0x1237/0x123d |
| 板块/成分 | 0x053f TopBoard 等 | 0x1231/0x122c/0x1218 |
| 文件下载 | 标准文件/区块文件 | 0x1215/0x1217（MAC 文件集，不等价于全部标准文件） |

这些候选要在上线前补齐逐项契约（字段、单位、价格除数、复权、分钟/秒线、A股/港股/美股/期货），
本轮没有把“候选”当作“已验证等价”。

## 3. 没有 MAC 对应入口/不能完整替代的部分

按消息族与旧客户端 API 分类：

1. **公司资料/财务/F10**：`quotation.XDXR`（0x000f）、`Finance`（0x0010）、
   `CompanyCategory`（0x02cf）、`CompanyContent`（0x02d0）。`StandardClient.get_company_info`、
   `quotes_adjustment`、`_get_divisor` 的间接输入都在这里；MAC 没有同类的财务表/公告正文接口。
2. **成交量分布 VolumeProfile**：0x051a。MAC 没有价位量分布（vol_profile）类接口。
3. **指数信息/指数动量**：0x051d IndexInfo、0x051c IndexMomentum。MAC 无直接对应消息。
4. **历史逐笔委托/分钟订单 HistoryOrders**：0x0fb4（正好也是 canonical `md.intraday_minute` 的
   来源）。MAC 的 `SymbolTransaction` 是逐笔成交，不是按分钟聚合的委托单数/买卖单数；
   不能把两者当等价。
5. **ChartSampling**：标准 0x0fd1、ex 0x254d。MacMixin 没有取数方法。
6. **标准全量证券列表/计数/清单**：`quotation.List`（0x044d）、`Count`（0x044e）、`List2`（0x0450）。
   MAC 只有 `BoardList`（板块表）/`GoodsList`（ex 品种表），不是旧 `quotation.List` 的全 A
   证券清单语义；`StandardClient.get_list/get_count` 以及 decimal/除数的缓存会受影响。
7. **标准 Quote 相关的其他专用包**：QuotesDetail 0x053e、TopBoard 0x053f、QuotesEncrypt 0x0547、
   QuotesList 0x054b、Quotes 0x054c。可能用 `SymbolQuotes`/`BoardMembersQuotes` 得到部分字段，
   但消息边界、分页、字段位图/排序和返回结构不同，不是原接口的完整替代。
8. **EX 的元数据/表格**：0x23f4 CategoryList、0x23f5 List、0x23f6 F23F6、0x2422 Table、
   0x2423 TableDetail、0x2484 QuotesList、0x2487/0x2488 专用包、0x248a Quotes 等。
   `SymbolQuotes`/`SymbolBar` 对部分 EX 标的可按签名使用，但 GoodsList 不能替代 EX 的全部
   分类/列表/表格。`ExtendedClient.get_table/get_table_detail` 没有 MAC 版本。
9. **旧客户端文件/文本能力**：`get_block_file`、`get_text_file`、标准 `download_file` 的
   block/text 文件类型；MAC 的 `download_mac_file` 是另一套 file 列表/下载流程，不保证文件集相同。
10. **登录/心跳**：见 §0；严格只发 0x12xx 时连 login 都没有。至少要保留
    std 的 0x000d/0x0004 或 ex 的 0x2454/0x2455 控制通道（按客户端类型）。

因此 0x122e `SymbolBar` 即使被验证为 K 线的替代，也不能覆盖 1–9 的整类缺口；
“MAC-only”最多能完整覆盖行情/逐笔/板块这条主线，无法覆盖资料、研究指标、订单结构和
EX 元数据。

## 4. 如果要强行收缩到 MAC，需要什么代价

- 先补一个**公共传输层**（登录、心跳、重连、文件流）并说明它不属于 MAC 消息号；
- 对 §2 的候选逐项验证等价性（特别是 SymbolBar 的周期/复权/秒线和 EX 市场、SymbolQuotes
  的字段位图、SymbolTransaction 的历史口径）；
- 接受 §3 的功能缺口，或另立扩展消息/新 API（那就已经不是“只保留 MAC”了）；
- 更新 `StandardClient/ExtendedClient` 或下游 SDK，否则旧调用方会大面积无协议可用。

结论：**当前不建议也不能直接把下游改成 MAC-only。** 推荐做法是保留三族协议，在网关/客户端
侧标出“MAC 可用的优先路径 + std/ex 回退”；MAC-only 只能作为裁剪产品范围后的子集方案，
不能作为兼容原服务的完整替代。
