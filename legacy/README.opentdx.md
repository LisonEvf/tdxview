# opentdx — 语义化 TDX 行情数据服务

这是一个 Windows C++17 实现的 TDX 兼容二进制 Socket 服务，以及配套的 A 股 Parquet 数据仓库和离线回填工具。

当前主链路不是“保存上游响应、遇到相同请求就返回旧帧”，而是：

```text
下游 TDX 请求
  → 解码为市场/代码/日期/协议参数
  → 查结构化快照（历史优先查 canonical 仓库）
  → 缺失或时效过期才访问上游
  → 解析成字段与点序列写入 DuckDB
  → 再按当前请求重新编码 TDX 响应
```

完整数据流见 **[doc/data_flow.md](doc/data_flow.md)**；全部仓库表与运行时状态表的字段、类型、主键见 **[doc/database_schema.md](doc/database_schema.md)**。

## 协议覆盖

以旧客户端实际注册的 **80 个唯一消息号**为基准：

| 类别 | 数量 | 处理方式 |
|---|---:|---|
| 数值时间序列（K 线、实时/历史分时、历史分笔） | 4 | `serve.snapshots` + `serve.points` 结构化点表，专用解析/组装 |
| 其他数据查询协议（报价、列表、逐笔、竞价、板块、公司资料、扩展行情等） | 54 | `serve.documents` 结构化 JSON 文档，按字段解析并在响应时重新编码 |
| 登录、心跳、公告、文件列表/下载、服务器信息等控制或流式通道 | 22 | 不缓存，新鲜透传 |

逐消息清单见 [schema/protocol_coverage.csv](schema/protocol_coverage.csv)。新增的 54 个数据协议全部通过 `register_extra_codec` 注册，解析与组装在 `cpp_server/src/codecs_*.cpp`；它们不再走“未支持协议”分支。

## 实时请求与历史请求

- 显式指定过去交易日的 `HistoryTickChart`（`0x0feb`）和 `HistoryOrders`（`0x0fb4`）：首次抓取成功后写为 `finalized` 历史快照，没有 TTL；`HistoryOrders` 还可以直接读取仓库里已有的 `md.intraday_minute`。
- 带显式日期的标准/MAC/扩展历史交易等协议通过 codec 的 `date_policy` 读取日期，过去日期同样 `finalized`，不带日期或当天的请求按 TTL。
- 不带日期、表示当前交易时段的分时 `TickChart`（`0x0537`），以及相对最新 K 线取窗口的 K 线 `0x0523`：按时效快照处理，默认 TTL 3 秒；过期后重新回源、解析、覆盖快照再组装。
- 54 个通用文档协议按消息内容分多层 TTL：`live` 默认 3 秒（32 个实时协议）；`reference` 默认 300 秒（列表/计数/板块/商品/表格等 11 个）；`reference_long` 默认 3600 秒（XDXR/Finance/F10 Category/Content 4 个）；显式过去日期仍 finalized（3 个始终带日期的协议，以及 6 个 live/history 混合协议的过去日期）；`0x124a` 每次新鲜解析重组、不存快照；`0x1218` 归属板块/资金流按请求 tag 分流。完整映射见 `schema/snapshot_policy.csv`。
- 22 个控制/流式通道：**不缓存**，每次新鲜透传，不能命中旧响应。

旧版 `ops.raw_payload` 原始帧回放不再位于服务读取路径；现有文件只作为历史抓取记录和 `replay_loadtest.py` 的请求样本来源保留。

## 运行

在仓库根目录：

```powershell
.\cpp_server\build\tdx_server.exe `
  --parquet-root data\warehouse\2026_12_parquet `
  --state-db data\warehouse\2026_12_semantic.duckdb `
  --host 127.0.0.1 --port 17777 `
  --realtime-ttl-sec 3
```

状态库会在首次启动时自动创建。常用参数：

| 参数 | 作用 |
|---|---|
| `--parquet-root` | canonical Parquet 仓库，默认 `data\warehouse\2026_12_parquet` |
| `--state-db` | 语义快照 DuckDB，默认位于仓库同级的 `2026_12_semantic.duckdb` |
| `--realtime-ttl-sec` | 时效快照 TTL，默认 3 秒 |
| `--reference-ttl-sec` | 准静态文档 TTL，默认 300 秒 |
| `--reference-long-ttl-sec` | 公司/F10 等长周期文档 TTL，默认 3600 秒 |
| `--max-connections` | 下游连接槽上限，默认 256（满了等待，不无限建线程） |
| `--state-prune-interval-sec` | 自动清理过期非 finalized 状态的周期，默认 60 秒 |
| `--duckdb-memory-limit` | 状态库 DuckDB memory_limit，默认 `1GB` |
| `--upstream-std/mac/ex host:port[,host:port...]` | 替换该族默认上游候选；同参数重复或逗号项追加。默认候选：std 16、mac 3、ex 16（2026-12-21 实测可达的旧主站） |
| `--upstream-pool-size` | 每个上游端点的并发会话池，默认 4（总容量 = 4 × 端点数） |
| `--upstream-min-interval-ms` | 每个上游端点的最小启动间隔，默认 100ms（0 关闭） |
| `--upstream-failure-cooldown-ms` | 端点失败冷却基数，默认 30000ms；连续失败最长冷却 8 倍 |
| `--upstream-max-attempts` | 一次 fetch 最多尝试的不同端点数，默认 2 |
| `--upstream-timeout-ms` | 上游单次连接/读写超时，默认 5000ms |
| `--no-upstream` | 离线；需要回源的请求返回空 body，不返回过期数据 |
| `--forward-ephemeral` | 仅用于批量回填：只代理上游 body，由客户端解析/落库，不写 serve 状态库 |
| `--quiet`、`--stats-interval-sec N` | 日志与周期统计 |

上游默认地址、封包格式、状态库表结构、判定与失败语义都写在 [doc/data_flow.md](doc/data_flow.md)。
上游调度为同族内“最少 busy 会话 + 轮转平手 + 端点级节流 + 失败冷却换点”，不再只依赖单台主机。
80 个消息号“哪些值得存快照、哪些不适合 3 秒 TTL”的完整分级见
[doc/cache_policy_analysis.md](doc/cache_policy_analysis.md) 与机器可读的
[schema/snapshot_policy.csv](schema/snapshot_policy.csv)。

## 数据与目录

```text
cpp_server/
  src/                     C++ 源码：核心时序协议、54 个通用 codec、上游、存储、服务、入口
  tests/                   协议单测 + real-capture 回归 fixture + mock 上游端到端测试
  build.ps1                构建脚本
  third_party/             DuckDB 头文件、miniz
  build/                   构建产物（duckdb.dll、tdx_server.exe）
data/warehouse/
  2026_12_parquet/         canonical Parquet 仓库
  2026_12_semantic.duckdb  语义状态库（运行时生成，默认位置）
schema/
  protocol_coverage.csv    80 个消息号的语义化/透传覆盖矩阵
  snapshot_policy.csv      80 个消息号的快照/缓存价值分级与已实现 TTL 层级
  warehouse_fields.csv     字段字典（维护工具读取）
  warehouse_tables.csv     表摘要/主键（维护工具读取）
  warehouse_views.sql      canonical 仓库的 DuckDB 视图
doc/
  data_flow.md             当前唯一的总流程说明
  cache_policy_analysis.md 快照价值分析、3s TTL 与多客户端内存评估
  database_schema.md       57 张 Parquet 表 + 3 张语义状态表结构
  legacy_client_issues.md  旧 Python 客户端遗留问题、复现与修复建议（C++ 已修 2 处）
  0x2562_routing_issue.md  0x2562 MAC/EX 路由歧义调查与“接受 ex 路由”的结论
  mac_only_downstream_feasibility.md  下游只保留 MAC 协议的覆盖考察（结论：不能完整替代）
tools/
  backfill_3y.py           3 年日线/分钟线批量回填
  finalize_backfill_3y.py  staging 校验与切换
  warehouse_admin.py       Parquet 仓库检查/迁移/压缩
  semantic_state_admin.py  语义状态库查看/校验/清理
  verify_history_orders_canonical.py  历史 HistoryOrders canonical 完整性/抓包对照校验
  verify_preclose_upstream.py   PREV_CLOSE 行抽样直连上游交叉校验（需网络）
  replay_loadtest.py       对服务器做 framing/语义结构压测
```

当前仓库实际有数据的主要是 `md.bar`、`md.intraday_minute`、`md.intraday_minute_meta`、`md.quote_snapshot`、`md.quote_metric`、公司资料/行动、参考表和治理表。字段/主键/分区契约见 `schema/` 与 `_schema/*.parquet`；空数据集目录已清理，但 schema 定义保留。

旧的 Python 客户端、策略、旧文档和迁移残留已移除；当前只保留运行、回填、仓库维护、测试以及总流程文档所需内容。

## 构建与测试

```powershell
.\cpp_server\build.ps1
.\cpp_server\tests\run_tests.ps1
```

`run_tests.ps1` 会先调用 `build.ps1` 重建 `tdx_server.exe`（避免测到旧二进制），再验证：TTL 内命中不回源；TTL 过期后重新抓取并返回新增分时点；明确过去日期的请求冻结、不随 TTL 重新抓取；服务重启后历史快照仍可用；历史 `HistoryOrders` 从 `md.intraday_minute` 组装且 `pre_close` 与上游一致（不再由前日收盘价推算）；不完整的 canonical 日（少于 240 点）必须被拒绝并回源；K 线时效刷新；通用文档协议 `0x044e` 的落库与 TTL 刷新；控制协议无缓存透传；过期时效快照离线时不返回旧数据；三层 TTL 分别生效（live 0.2s / reference 1.0s / reference_long 2.0s）、`0x124a` no-cache 每次回源且不落文档、自动清理过期状态；上游三端点最小负载调度（阻塞端点时请求转去空闲端点）、端点 350ms 节流、死端点失败切换第二端点；54 个通用 codec 的完整注册和 11,279 条历史抓帧 + 真实抓包 fixture 的解析→JSON→重组字节一致性；以及 4 个核心时序（含 TickChart/HistoryTickChart）的真实抓包回归（KLine 逐字节、其余按结构等价）；最后运行 `verify_history_orders_canonical.py --sample 1000`。

## 维护命令

```powershell
# 语义状态库
python tools\semantic_state_admin.py list
python tools\semantic_state_admin.py verify
python tools\semantic_state_admin.py prune-expired --apply
python tools\semantic_state_admin.py clear-live --apply

# canonical Parquet 仓库
python tools\warehouse_admin.py check
python tools\verify_history_orders_canonical.py --sample 1000
python tools\verify_preclose_upstream.py --sample 5000   # 需网络：PREV_CLOSE 抽样直连上游
python tools\warehouse_admin.py compact             # dry-run
python tools\warehouse_admin.py compact --apply

# DuckDB 视图（从仓库根目录）
duckdb -c ".read schema/warehouse_views.sql"
```
