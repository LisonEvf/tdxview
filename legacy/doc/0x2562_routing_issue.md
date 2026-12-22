# 0x2562（ex.F2562 / mac.GoodsList）路由歧义调查

- 调查日期：2026-12-21（盘后，21:32–21:40 +08:00 采样）
- 范围：`cpp_server` 的 `UpstreamGateway::family_for` 对 0x2562 的固定路由；旧 Python 客户端（git HEAD）的两个 0x2562 实现及调用路径；对 ex / mac 上游的直连实测。
- 约束：**未修改 `cpp_server` 主服务代码**；本文件是唯一新增文件。
- 旧客户端代码来源：`C:\Users\Lison\AppData\Local\Temp\opentdx_legacy_head`（已与 `git show HEAD:<path>` 逐文件比对，忽略 CRLF 后内容一致）。
- 测试工具：`C:\Users\Lison\AppData\Local\Temp\opentdx_review\livecommon.py`（`direct()` / `load_legacy()`）与 `request_catalog.py`。

## 0. 结论摘要

1. **wire 层无法区分**：`ex_quotation.goods.F2562` 与 `mac_quotation.goods_list.GoodsList` 的请求头、消息号和 10 字节 body 完全相同，同一组参数序列化出的字节逐位相同。没有可用的请求头位或 tag 来判别“这是 MAC 客户端的 0x2562”。
2. **cpp_server 当前把 0x2562 路由到 ex 是合理且可用的**：ex 主机 `112.74.214.43:7727` 确实实现了 0x2562。`market=1` 返回期货品种（`count=5` 时 5 行；`count=600` 时 459/466 行，视采样时刻），`market=3` 返回美股（`count=600` 时 600 行）；`market=31` 返回的是**正常的空结果**：响应 body 恰好 2 字节 `0000`（`count=0`）。
3. **mac 主机（`121.36.248.138:7709`）对 0x2562 是“无响应”，不是“这个参数没数据”**：53 个 `EX_MARKET` 枚举值 + `market=0`，共 54 个市场值，配 `(start=0,count=5)` 全部超时；另做 5 个市场 × 6 个 count × 3 个 start 共 90 组参数也全部超时。同一主机的新连接上（std 登录成功后），合法的 MAC/标准请求（`0x1231 BoardList`、`0x122b symbol_quotes`、`0x044e Count`）都在约 0.02–0.03 s 内正常回复。另外两个默认 mac 主机（`123.60.47.136`、`121.37.207.165`）测了 `market∈{1,3,31,74}`、`count=600`，同样全部超时。std 主机 `110.41.147.114:7709` 对 `market=31` 也超时。
4. **旧客户端的高层调用路径并不经过 `121.36.248.138:7709`**。`TdxClient.goods_varieties()` → `eq_client()`（`MacExtendedClient`）→ `MacQuotationMixin.get_goods_list()` → `GoodsList(0x2562)`，而 `MacExtendedClient` 在 `__init__` 里把 hosts 换成了 `mac_ex_hosts`（`116.205.135.205:7727`、`121.37.232.167:7727`），并用 ex 登录（0x2454）。这两个主机实测与 ex 主机行为一致：`market=1/3` 返回数据，`market=31` 返回 `0000`。真正会走到 `121.36.248.138:7709` 的，只有 `MacStandardClient` 继承来的 `get_goods_list()`；它在仓库里**没有任何调用点**。
5. **推荐决策**：**保持 0x2562 → ex，按已确认行为在文档/注释中明确接受 ex 路由；不要加默认的 ex→mac fallback，也不要按 `market` 切换**。如果将来需要可运维地验证 mac，最多增加一个**显式、默认不启用**的 per-message 上游覆盖项；当前证据下它只会把请求送进一个不应答的主机。

---

## 1. 协议事实

### 1.1 两个实现的请求完全同形

旧代码：

- `opentdx/parser/ex_quotation/goods.py:77-98`：`F2562(market:int, start=0, count=600)`，`body = struct.pack('<HII', market, start, count)`；`@register_parser(0x2562, 1)`。
- `opentdx/parser/mac_quotation/goods_list.py:10-37`：`GoodsList(market:int, start=0, count=600)`，同一句 `struct.pack('<HII', ...)`；同样是 `@register_parser(0x2562, 1)`。唯一差别是 `GoodsList` 在构造时校验 `count <= 1000`，`F2562` 不校验；不影响 wire。
- 两者的 `deserialize` 也都按 `count = <H`（前 2 字节）然后每行 48 字节解析；字段名不同（ex 叫 `market`/`trade_switch`/`pre_close`/`extra`，mac 叫 `u`/`switch`/`code`），布局相同。`cpp_server/src/codecs_ex_lists.cpp:744-748` 的注释也说明了这一点，整套代码共用一个 `parse_f2562` / `build_f2562`（`:750-866`、`:1375` 的注册表）。

`opentdx/parser/baseParser.py:15-19` 的序列化：

```python
body = struct.pack('<H', self.msg_id) + self.body
head_flag = 0x1c if self.head == 0xc and self.need_zip else self.head
header = struct.pack('<BIBHH', head_flag, self.customize, 1, len(body), len(body))
```

实测 `F2562(31,0,5).serialize() == GoodsList(31,0,5).serialize()` 为 `True`，完整 22 字节：

```text
0100000000010c000c0062251f000000000005000000
```

拆开看（`<BIBHH` 十字节头 + 消息号 + body）：

```text
01 | 00000000 | 01 | 0c00 | 0c00 | 6225 | 1f00 | 00000000 | 05000000
头   customize  常量1  body长度（压缩/un压缩均为12=0x0c）  msg=0x2562  market=31  start=0  count=5
```

说明：任务描述里说的“请求头 0x0c”在旧客户端真实序列化中是两处 body 长度字段 `0x000c`；**头字节是 0x01，不是可区分客户端的 tag**。两个类注册的 `head=1`、`need_zip=False`、`customize=0` 完全相同；`customize` 按 `cpp_server/src/upstream.cpp:244-246` 还会在转发前被清零。故**按请求头/tag 区分不可行**，并且不是服务器少读了一个字段的问题。

### 1.2 cpp_server 当前路由

`cpp_server/src/upstream.cpp:151-155`：

```cpp
UpstreamGateway::Family UpstreamGateway::family_for(std::uint16_t msg) const {
    if (msg >= 0x23f0 && msg <= 0x25ff) return Family::Ex;
    if (msg >= 0x1200 && msg <= 0x12ff) return Family::Mac;
    return Family::Std;
}
```

- 0x2562 落在 `0x23f0–0x25ff`，因此取 `Family::Ex`，使用 `ex_pool_`、`ex_login_req_` 和 `ex_t`（`upstream.cpp:157-172, 248-257`）。
- 默认目标：`upstream.hpp:33-35`，`std_t=110.41.147.114:7709`、`mac_t=121.36.248.138:7709`、`ex_t=112.74.214.43:7727`。可用 `--upstream-std/--upstream-mac/--upstream-ex host:port` 覆盖（`main.cpp:285-295`）。
- 失败时 `exchange()` 最多尝试 2 次（`upstream.cpp:190-228`）；即一个不应答的上游按默认 5000 ms 超时约耗 10 s。

### 1.3 旧客户端实际有哪些 0x2562 调用路径

| 路径 | 目标主机 / 端口 | 登录 | 备注 |
|---|---|---|---|
| `TdxClient.goods_varieties(market,start=0,count=600)` → `eq_client()` → `MacExtendedClient` → `MacQuotationMixin.get_goods_list` → `GoodsList` | `mac_ex_hosts`：`116.205.135.205:7727`、`121.37.232.167:7727` | ex `0x2454`（`ExtendedClient.login`） | **高层 API 的唯一 0x2562 路径**；`tdxClient.py:825-846`、`macMixin.py:249-254`、`macExtendedClient.py:6-12`，hosts 见 `const.py:180-183` |
| `MacExtendedClient(...).get_goods_list(...)` | 同上 | ex | 与上一行同一方法，直接调用的入口 |
| `MacStandardClient(...).get_goods_list(...)`（继承 `MacQuotationMixin`） | `mac_hosts`：`121.36.248.138:7709`、`123.60.47.136:7709`、`121.37.207.165:7709` | std `0x000d`（`StandardClient.login`） | 方法存在（`hasattr` 为 True），但全仓 grep 不到调用点；这是唯一会到“任务中所说 mac 主机”的旧代码路径 |
| `ExtendedClient(...)._t.send(F2562(...).serialize())` 手工调用 | `ex_hosts`（`112.74.214.43:7727` 等，`extendedClient.py:15`） | ex | `ExtendedClient` **没有** `get_goods_list` 方法；`F2562` 也没被 `ex_quotation/__init__.py` 导出（`mac_quotation/__init__.py:16` 导出了 `GoodsList`）。只能手工 `from opentdx.parser.ex_quotation.goods import F2562` |
| `TdxClient.goods_list(start,count)` | ex | ex | **不是 0x2562**：它调用 `eq_client().get_list()` 即 `ex_quotation.List` 0x23f5（`tdxClient.py:811-823`）。名字相近，勿混 |

补充证据（旧客户端 MRO / 属性直接检查，采样输出）：

```text
TdxClient.eq_client() -> MacExtendedClient
eq hosts = [('扩展行情1','116.205.135.205',7727), ('扩展行情2','121.37.232.167',7727)], port 7727
TdxClient.q_client()  -> MacStandardClient
q  hosts = [('行情主站1','121.36.248.138',7709), ..., ...], port 7709
get_goods_list owner = MacQuotationMixin.get_goods_list
hasattr(MacStandardClient, 'get_goods_list') == True
hasattr(ExtendedClient, 'get_goods_list') == False
```

文档层面也一直是“跨家族”状态：旧 `doc/parser_reference.md` 把 `F2562` 列在 **ex_quotation** 小节（第 119 行），而 `doc/tdxclient_guide.md:246` 的示例写 `varieties = client.goods_varieties(30)  # 市场代码 30=上海期货`，把它称作 MAC 协议。这两处不能作为路由判据，只能说明历史归类不一致。

### 1.4 `market` 参数从哪里来

- `TdxClient.goods_varieties(market: int, start=0, count=600)` 把 `market` 原样传给 `self.eq_client().get_goods_list(market, start, count)`（`tdxClient.py:846`）。
- `MacQuotationMixin.get_goods_list(market: int, start=0, count=600)` 直接 `self.call(GoodsList(market,start,count))`（`macMixin.py:250-254`），**不做枚举校验、不做映射、不区分调用者**。
- CLI：`opentdx goods-list <market> --count N` 的 `market` 是 `click.argument(..., type=int)`，直接传给 `goods_varieties`（`cli.py:258-269`）。CLI 文档示例与 guide 也不一致：`goods-list 1 ... (上期所)`、`goods-list 30 ... (橡胶)`（`cli.py:265-266`），而 guide 写 `30=上海期货`。**“market”到底是 EX_MARKET 交易所码还是别的选择器，旧代码没有约束。**
- 实测 ex 主机的 `market` 也**不是** `EX_MARKET` 枚举含义：`market=1` 返回的 466 行里行内 `market` 字段出现 12、14、15、32 等多个值（category=29，期货品种）；`market=3` 返回 category=74 的美股（行内 `market` 仍多变），而 `market=31`（HK_MAIN_BOARD）空。故按 `market` 数值做跨主机分流并没有可靠语义。

---

## 2. 实测结果（2026-12-21 21:32–21:40 +08:00）

### 2.1 最小复现

```powershell
$env:PYTHONIOENCODING = 'utf-8'
python C:\Users\Lison\AppData\Local\Temp\opentdx_review\probe_2562_min.py
```

`probe_2562_min.py` 的核心（等价的最小片段；`probe_2562_step1.py` 是带登录回包/响应头明细的版本）：

```python
import sys, os
sys.path.insert(0, os.path.join(os.environ['TEMP'], 'opentdx_review'))
import livecommon as L
C, q, mq, eq = L.load_legacy()
from opentdx.parser.ex_quotation.goods import F2562   # F2562 不在 ex_quotation.__all__ 里

raw = F2562(31, 0, 5).serialize()       # 22B，见 1.1

for name, host, port, login in [
    ('ex ', '112.74.214.43', 7727, L.LOGIN_EX),
    ('mac', '121.36.248.138', 7709, L.LOGIN_STD),
]:
    try:
        msg, cust, body = L.direct(raw, host, port, login, timeout=4)
        print(name, hex(msg), len(body), body.hex())
    except Exception as e:
        print(name, type(e).__name__, e)
```

实际输出：

```text
ex  0x2562 2 0000
mac TimeoutError timed out
```

（ex 侧响应帧 `msg=0x2562`、`zipsz==unzsz==2`、body=`0000`；mac 在 4s 的 read 超时内连一个 16 字节响应头都没有。）

### 2.2 ex 主机（`112.74.214.43:7727`，ex 登录）不是只会回空

| `market` | `start` | `count` | 响应 | 说明 |
|---:|---:|---:|---|---|
| 31 | 0 | 5 | body=`0000`，2B | 正常空结果，`count=0` |
| 1 | 0 | 5 | 解压后 242B，count=5 | 首行 `A2703`（category=29），随后 `EB2701`、`EB2702`... |
| 1 | 0 | 600 | 解压后 22,034B，count=459（首次）/466（重试） | 期货品种列表；`index` 从 0 连续；`count` 会随采样变化 |
| 1 | 0 | 2000 | count=461 | 同上；`start/count` 是分页参数 |
| 3 | 0 | 5 | 解压后 242B，count=5 | 首行 `XLC`（category=74, market=31），`SOXS`、`ANT`... |
| 3 | 0 | 600 | count=600 | 美股列表（category=74） |
| 0..120 全扫 | 0 | 5 | 120/121 有响应（剩 1 个超时后重试返回 `0000`） | **仅** `market=1` 与 `market=3` 非空；其余全部 `count=0`，没有其他非空值 |
| `EX_MARKET` 的 53 个枚举值 + `market=0`（共 54 个） | 0 | 5 | 52 个 ok、2 个瞬时超时；重试 48/68 均 `0000`（另 0..120 扫描的 50 重试也 `0000`） | 枚举集合不含 3，故枚举扫描只看到 `market=1` 非空 |

注意：请求 `market=31` 返空只说明 ex 主机在这个选择器下没有数据，**不说明 ex 主机不实现 0x2562**；同一个 ex 主机用 `market=1/3` 马上回完整记录。ex 侧 `count=0` 时也确实是立刻返回 2 字节 `0000`（0.11–0.23s），不是超时。

### 2.3 mac 主机（`121.36.248.138:7709`，std 登录）全部超时

| 测试矩阵 | 请求数 | 结果 |
|---|---:|---|
| `EX_MARKET` 的 53 个枚举值 + `market=0`（共 54 个），`start=0,count=5`，超时 3.5 s | 54 | **54/54 `TimeoutError`**，无任何响应，也没有 `count=0` 的 `0000` |
| `market ∈ {1,3,30,31,74}` × `count ∈ {0,1,5,600,1000,2000}` × `start ∈ {0,1,100}`，超时 2.5 s | 90 | **90/90 `TimeoutError`**（包括 count=0） |
| 另外两个 mac 主机 `123.60.47.136`、`121.37.207.165`：`market ∈ {1,3,31,74}`，`count=600` | 8 | **8/8 `TimeoutError`** |

对照（证明不是主机不活、登录坏或端口错）：

| 同一 mac 主机上的请求 | 结果 |
|---|---|
| `mac.board_list`（0x1231） | 0x1231，body 804B，约 0.03 s |
| `quotation.Count`（0x044e） | 0x044e，body 2B，约 0.02 s |
| `mac.symbol_quotes`（0x122b） | 0x122b，body 434B，约 0.02 s |
| 0x2562 后同一连接等待 recv 1.5 s 超时，再发合法请求 | 读到 `ConnectionResetError: [WinError 10054]` |
| 发送 0x2562 后用 `select` 等 20 s | 无可读事件（连关闭/错误都读不到） |
| 用 ex 登录（0x2454）向 mac 主机连接 | 4 s 内登录都无响应（mac 主机只接受 std 登录） |

结论：**mac 主机不是“0x2562 这个参数没数据”**——同一个 0x2562 在 ex 上的空结果语义是 2 字节 `0000`，而 mac 主机对所有参数一律沉默，同一主机上非 0x2562 的合法请求却畅通。它（在这组 host/端口/登录组合下）不服务 0x2562。

### 2.4 `mac_ex_hosts` 与 ex 主机同行为（旧高层路径其实走的是 ex 协议）

| 主机（7727） | 登录 | `market=1,count=5` | `market=3,count=5` | `market=31,count=5` |
|---|---|---|---:|---:|
| 116.205.135.205（mac_ex_hosts） | ex 0x2454 | count=5（242B） | count=5（242B） | `0000`（count=0） |
| 121.37.232.167（mac_ex_hosts） | ex 0x2454 | count=5（242B） | count=5（242B） | `0000`（count=0） |
| 112.74.214.43（默认 ex_t） | ex 0x2454 | count=5 | count=5 | `0000` |

且：

- 用 std 登录（0x000d）连 ex 主机：连接在登录回包前关闭（`ConnectionError: closed after 0/16`）。
- 用 ex 登录（0x2454）连 mac 主机：登录阶段超时。
- 用 std 登录（0x000d）连 mac_ex_hosts：连接关闭；用 ex 登录正常。

这也说明旧 `TdxClient.goods_varieties()` 的高层路径（mac_ex_hosts:7727）与 cpp_server 当前默认 ex_t 是**同协议、同行为**的，只有具体主机列表不同。当前 cpp_server 的 ex 路由对这条路径不是回归。

### 2.5 std 主机

`110.41.147.114:7709`（cpp_server 默认 `std_t`，std 登录）发送 `market=31,start=0,count=5` → `TimeoutError`（3.5s）。std 主机和 0x2562 不匹配，旧代码也不会把 0x2562 发到 std。

### 2.6 证据文件（均在 `C:\Users\Lison\AppData\Local\Temp\opentdx_review`）

| 文件 | 内容 |
|---|---|
| `probe_2562_min.py` | 2.1 的最小 ex/mac 对比脚本 |
| `probe_2562_step1.py` | 带登录回包、响应头、耗时明细的 ex/mac 对比 |
| `probe_2562_serialize_equal.py` | 两实现序列化逐位相等、head/customize/need_zip 属性 |
| `probe_2562_markets.py` → `probe_2562_markets.json` | 54 个市场值（53 个枚举 + 0）× ex/mac |
| `probe_2562_ex_m1.py`、`probe_2562_ex_m3.py` | ex m1/m3 解码样例、count 分页 |
| `probe_2562_ex_scan_0_120.py` → `probe_2562_ex_scan_0_120.json` | ex market 0..120 全扫 |
| `probe_2562_mac_args_grid.py` → `probe_2562_mac_args_grid.json` | mac 5 市场 × 6 count × 3 start = 90 组全超时 |
| `probe_2562_hostlogin.py` → `probe_2562_hostlogin.out.txt` | host × login 对照（ex/mac/mac_ex/std） |
| `probe_2562_mac_select.py`、`probe_2562_mac_health.py` | mac 0x2562 后 select 20s / 连接复用的 ConnectionReset |
| `probe_2562_mac_other_hosts.py` | 另两个 mac 主机 |
| `probe_2562_mac_ex_hosts.py` | mac_ex_hosts = ex 协议同行为 |
| `probe_2562_legacy_routes.py` | `TdxClient.eq_client()` / `q_client()` 的 hosts 与 MRO 直查 |
| `probe_2562_retest.py` | 瞬时超时 48/68/50 重试均为 `0000`；ex 不接受 std 登录 |

重跑方式（PowerShell）：

```powershell
$env:PYTHONIOENCODING = 'utf-8'
cd $env:TEMP\opentdx_review
python probe_2562_serialize_equal.py
python probe_2562_markets.py
python probe_2562_mac_args_grid.py
python probe_2562_hostlogin.py
```

---

## 3. 候选修复方案与利弊

### 方案 A（推荐）：明确接受 ex 路由，0x2562 归 ex 家族

做法：不改 `family_for`（0x2562 继续在 `0x23f0–0x25ff → Ex`）；在本文件与 `cpp_server/src/upstream.cpp` / `codecs_ex_lists.cpp` 的 0x2562 注释中写明：“F2562/GoodsList 共用同一 wire；ex 是唯一实测应答的家族，mac family 不服务此 msg”。可补一个不联网的单测：断言两个旧类的 `serialize()` 相等，且 0x2562 的 family 是 ex。旧客户端若仍保留 `MacStandardClient.get_goods_list`，可在旧仓库标注 deprecated / 指向 `eq_client().get_goods_list`（本仓库不涉及）。

- 利：与唯一实测可用的上游一致；ex 对 `market=1/3` 能返回大量真实行，不是“空路由”；无额外延迟；`TdxClient.goods_varieties` 原本实际走的就是 7727 ex 协议主机，无回归；不发明协议里不存在的判别。
- 弊：旧 `MacStandardClient.get_goods_list` 这个无调用点的历史入口仍然会去 mac 主机并挂起（客户端历史问题，不是 cpp_server 能修的）；`goods_varieties(30)` 之类的旧文档示例在 ex 上多数是空；未来上游若真的给 mac 主机加了 0x2562，需要重新评估。
- 判定：**采纳**。这是“文档明确接受”、行为不回归的方案。

### 方案 B：给 0x2562 一个显式的 per-message 上游覆盖开关（可选，默认 ex）

设想：`UpstreamGateway` 增加 `std::unordered_map<uint16_t, Family> overrides`，`family_for` 先查 override；`main.cpp` 解析 `--upstream-route 0x2562=mac`（可重复）或 `--upstream-2562-host host:port`。默认仍 Ex。还要加日志/计数器（ex vs mac、timeout）。注意：把 0x2562 指到 Mac 后 `login_for(Mac)` 是 `std_login_req_`，mac 主机能正常 std 登录，然后 0x2562 超时（我们实测）。该开关只应当作运维/实验阀门，不能在默认路径打开。

- 利：一旦上游行为改变，不需要改代码重新编译；也能 A/B 验证。把“路由假设”显式化，而不是靠 `family_for` 范围隐式决定。
- 弊：新增配置面、测试和误配置风险；当前设成 mac 的结果是稳定超时（按 `exchange()` 两次尝试，约 10s），不是可用上游；对普通用户无收益。
- 判定：**可选、非默认**；本轮不改代码。

### 方案 C：ex→mac fallback（ex 空/超时就试 mac）

设想：`upstream.cpp::fetch` 或 `service.cpp` 对 `expected_msg==0x2562` 的请求，先在 ex 取；如果 transport 失败/超时或 body 恰好 `0000`，再走 `mac_pool_` 与 `std_login_req_` 取一次。要注意 `fetch` 里已对单家族 `exchange()` 做 2 次尝试。

- 利：理论上如果 ex 某天空了而 mac 有数据，可以自动补；对上游临时故障多一条路。
- 弊（当前实测全部命中坏路）：
  - mac 侧在 54 个市场值 + 90 组参数下 **0 成功率**，全为超时；加 fallback 不会得到任何一行数据。
  - 每次 ex 正常返回的空结果（如 `market=31`、`count=0`、绝大多数测试的 EX_MARKET 值）都会多等一次 mac 重试；按默认 `upstream-timeout-ms=5000` 与 `exchange()` 的 2 次尝试估算，**单个慢请求最坏会从秒级升到约 20s 量级**（ex 2 次 + mac 2 次）。还会占着 ex_pool_ 的 slot，期间其他 ex 请求排队。
  - 空结果 `0000` 是合法“无数据”，不是错误；无法区分“该 market 没数据”与“ex 不实现”，因此 fallback 触发条件本身不可靠。
  - 同一个请求可能由两家主机分别成功，缓存变成谁先回来用谁，结果/来源不稳定；需要额外 source metadata 才能解释。
- 判定：**不推荐默认开启**。只有在拿到 mac 主机实际支持 0x2562 的证据（换端口/登录/新版本）之后才值得重新考虑，并且应限定为 opt-in 的“transport error fallback”，不要对 `count=0` 无条件回退。

### 方案 D：按 `market` 分流（例如 1/3→ex，其余→mac）

- 事实：ex 对 `market=1/3` 有数据，对 31 等为空；mac 对**所有**测过的 market 都是超时，所以当前分流只会把 31/74/30 等推向更差的宿主。
- 语义上，ex 的 `market` 不是 `EX_MARKET` 枚举（1 的 466 行里行内 market 五花八门，3 返回 category 74 的美股，31 反而空）；旧文档对同一整数也有“上期所/橡胶/上海期货”多种解释。按数值做跨家族地图属于凭空发明协议语义。
- 判定：**不推荐**。

### 方案 E：加请求头 / tag / customize 位来区分

- 两实现序列化完全逐位相同，`head=1`、`need_zip=False`、`customize=0` 一样；不存在可读取的 tag（见 1.1）。
- `cpp_server/src/upstream.cpp:244-246` 转发前会把 customize 清零；即便新客户端设置它，旧客户端也不会设，服务端无法回溯判别。
- 改客户端的 customize/头字段，需要同时验证两端上游是否接受/保留，且不能覆盖存量旧客户端；本质不是“修路由”，而是“新协议+新客户端”。
- 判定：**不可行**（对存量流量）。

### 方案 F：不要 0x2562，改用其他协议

- 旧高层 `goods_list` 用的是 `ex.List` 0x23f5（另一条协议，返回的是不同结构），不能拿它替代 F2562 的品种列表；改 API 属于产品变更，不在本路由问题范围。
- 判定：**不推荐作为路由修复**（可另立需求）。

---

## 4. 推荐决策（给 lead）

1. **接受 ex 路由，不做自动 fallback。** `UpstreamGateway::family_for` 保持现状：0x2562 → Ex。理由按证据排序：
   - ex 主机是唯一实测实现 0x2562 的上游（m1/m3 有真实列表，m31 有规范的 `0000` 空应答）；
   - 旧高层路径 `TdxClient.goods_varieties` 实际落到 `mac_ex_hosts:7727`，其 wire/login/行为与 `ex_t` 完全一致，因此“当前 ex 路由”并没有切断一个原本可用的 mac 路径；
   - 会到 `121.36.248.138:7709` 的只有 `MacStandardClient` 继承的 `get_goods_list`，它没有调用点，且对 0x2562 全参数超时；
   - 请求头/tag 相同，无法从请求本身判定“MAC 客户端的意图”。
2. **在文档中明确“0x2562 是共享 wire，ex 是 canonical 上游；mac family 不服务此号”**，并尽量在 `codecs_ex_lists.cpp:742-748` 的注释和 `upstream.cpp:151-155` 附近补一句指向本文件（只加注释，不改逻辑）。若可写测试，加“F2562/GoodsList 序列化字节相等”和“0x2562 family=Ex”的断言。
3. **不增加默认的 ex→mac fallback / 按 market 分流。** 它们是负收益：mac 0 命中、最坏延迟约 20s、缓存/来源语义变复杂。若要保留未来验证能力，最多做**方案 B**的 opt-in 显式覆盖（默认 ex），并把观测指标（每 msg family 成功/超时/空结果计数）暴露出来。
4. **旧客户端侧**（若还维护）：`MacStandardClient` 继承来的 `get_goods_list` 应删除或标明不支持，或改成 `eq_client().get_goods_list(...)`；避免用户以为它走 mac 主机。`goods_varieties(market)` 的文档应说明 `market` 在 ex 0x2562 上是选择器（实测 1/3 有数据）而不是 `EX_MARKET` 枚举，示例 `30` 很可能一直为空。
5. **若未来要重新评估 mac**：需要供应商/新版本给出 mac 主机真正应答 0x2562 的证据（或新的端口/登录/消息号/头标志），先做直连复现，再考虑 fallback 或覆盖开关；目前不应把“旧代码把 0x2562 发到 121.36.248.138:7709”当作 mac 主机可用的证据。

---

## 5. 局限

- 结果只是 2026-12-21 盘后一次网络采样；`market=1` 的 600 行 count 在两次采样间从 459 变 466，列表本身会更新，具体行数/名称不应硬编码为断言。
- 对 mac 主机的“无响应”只覆盖默认的 `mac_t` 与另两个默认 mac host、std 登录、`start/count` 测试矩阵和 `market` 0..120/枚举；未测试非默认端口、其他登录握手或 UDP/其它协议。但就本仓库默认配置与旧客户端两条路径而言，证据已足够。
- 未修改 `cpp_server` 的任何源代码；以上方案的可执行改动均为建议，需要 lead 另行决定是否落地。
