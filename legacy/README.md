# Legacy opentdx archive

这里保存从 `opentdx` 原样迁入的旧服务端实现、协议文档以及依赖上游 Socket 的回填/校验工具，仅用于来源追溯，不属于 TDXView 的运行链路。

## 目录

- `README.opentdx.md` — 原 `opentdx` 的项目说明（原样保留）。
- `cpp_server/` — 原 C++17 TDX 兼容二进制 Socket 服务源码与测试。
- `doc/` — 原 Socket 服务的数据流、缓存策略、表结构等文档。
- `tools/` — 依赖旧 Socket 服务或上游回源的批量回填与校验脚本。
- `schema/protocol_coverage.csv`、`schema/snapshot_policy.csv` — 旧协议覆盖与 TTL 策略。

## 已停用

- TDXView 的 `npm start` / `npm run dev` / 全部生产运行路径都不会构建、启动或导入这里的任何内容。
- 原 `cpp_server/build/` 中编译好的 `tdx_server.exe` 与 DLL 等构建产物已删除，避免被误当作可用服务启动。
- 原 C++ 源码仍可人工查阅；如需重新编译，请自行承担上游协议变化与维护成本。它不是 TDXView 的组成部分。
- 当前客户端的运行方式见仓库根目录的 [README.md](../README.md) 与 [架构说明](../docs/ARCHITECTURE.md)。

## 仍然保留在主目录的数据工具

- `tools/warehouse_admin.py` — canonical Parquet 仓库的离线检查/迁移/压缩。
- `tools/verify_history_orders_canonical.py` — 对仓库分钟线完整性做只读校验。
- `schema/warehouse_*.csv|sql` — 当前仓库字段字典与视图。

旧协议 CSV 与旧文档中的端口、地址、TTL 和表结构均不再被客户端使用。
