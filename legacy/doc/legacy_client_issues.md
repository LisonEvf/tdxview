# 旧 Python 客户端遗留问题：核对、复现与修复建议

- 日期：2026-12-21
- 旧客户端基线：git HEAD `e023190700b0b14d39d2ebe3ac5ea9509147eb06`。工作树里 `opentdx/` 已删除；本轮用 `git show HEAD:<path>` 和 `%TEMP%\opentdx_legacy_head` 双份核对，相关文件内容一致。
- 实测上游：标准行情 `110.41.147.114:7709`（与旧客户端 `main_hosts[0]` 相同），标准登录包。
- 约束与后记：本文最初由子会话只新增本文件、未改 `cpp_server/` 源码。随后主会话在本轮已应用两个低风险 C++ 修复：`codecs_standard_series.cpp::transaction_action` 增加 `buy_sell=5 -> AFTER_HOURS`；`parse_volume_profile` 对 `price_delta` 做 int32 二补码还原后累加（保留 `price_delta_hex`，回包字节不变）。其余旧 Python 修复仍是建议补丁、未应用；`opentdx/` 未恢复。§1.4 与 §3.3 的 Python 片段已用临时副本套用并跑过对应 fixture（20 bars / 修正后的 VolumeProfile 数值）。

## 0. 结论速览

1. **PERIOD.SECONDS（13）K 线**：旧 Python 与 C++ `parse_kline` 都会失败，已用 482 字节真实响应复现。根因是 period=13 的 `date_num` 不是分钟线那套“高位分钟 + 低位压缩年月日”，而是**从 2003-12-31 00:00:00 起算的线性秒数**。C++ 把旧客户端同一个 `minute_category` 判断原样移植了过来，后续的 up/down 计数探测因此把下一根 bar 的日期吞成计数，最终报 `K-line float tail truncated`；这是旧客户端解码缺陷的移植结果，不是网关新引入的问题。
2. **`get_transaction` IndexError**：真实数据里有 `buy_sell = 5`（15:05 之后的盘后固定价格交易）。旧代码只认 0/1/2，直接用 3 元素列表下标。`Transaction`、`HistoryTransaction`、`HistoryTransactionWithTrans` 都有这个写法；`get_transaction` 带日期和不带日期都会中招。文档本就写明 `5=盘后`，C++ 原来对 5 不崩但输出成 `UNKNOWN`；主会话已把 C++ 修成 `AFTER_HOURS`。
3. **`get_vol_profile` AttributeError**：`VolumeProfile.deserialize()` 返回的是**一个 dict**，而 `get_vol_profile` 把它当成 quote list 传给 `quotes_adjustment`；遍历 dict 得到的是 key 字符串，于是 `quotes.get(...)` 报 `'str' object has no attribute 'get'`。
4. **5 个控制消息超时**：0x264b / 0x26ac / 0x26ad / 0x26ae / 0x26b1 在同一连接基线 HeartBeat 正常的条件下，直连上游仍各自 5 秒超时。它们在旧客户端里只是未实现的 parser 桩（`BaseParser.deserialize` 原样返回 bytes），没有导出、没有 client 调用点，所以**没有“旧客户端实际调用路径”需要修**；超时原因只能标为待确认，不能算 C++ 网关回归。
5. **新增发现（不在最初 3 组现象里）**：`VolumeProfile.deserialize` 还有两个独立的旧客户端缺陷——
   - 循环变量 `price` / `vol` 覆盖了报价头部的基价/总量，返回的 `close/open/high/low/pre_close/vol` 实际是最后一根 vol_profile 的 delta/vol；
   - vol_profile 的负 `price_delta` 在线上以 32 位二补码 varint 出现（`bf ff ff ff 1f` → 4294967295），旧 `get_price` 没有做 int32 符号还原，累积价变成几十亿。C++ 归一化后的 `serve.documents` 里也复现了同样的 4294968468 / 8589935763 价格。

### 0.1 问题清单

| 编号 | 问题 | 根因所在 | 归属 / 影响面 | 建议 |
|---|---|---|---|---|
| I1 | `PERIOD.SECONDS` K 线：旧 Python `ValueError: year is too large`；C++ `K-line float tail truncated` | `quotation/kline.py:22` 的 period 集合不含 13，且 13 的日期编码不同于分钟线 | 旧 Python 自身缺陷；C++ 同规则移植后也失败。影响 0x0523 多秒 K 线（0x052d 同源） | 新增独立 seconds 解码分支，零点 2003-12-31，见 §1.4；C++ 同步见 §1.5 |
| I2 | `get_transaction` / `get_transaction(date=...)` IndexError | `quotation/transaction.py:38` 等的 3 元素列表下标 | 旧 Python 自身缺陷；上游的 `5=盘后` 是合法值 | 改为映射 `0..2 + 5 -> AFTER_HOURS`，未知值回退 `UNKNOWN`，见 §2 |
| I3 | `get_vol_profile` AttributeError | `standardClient.py:116-117` 把单个 dict 传给期望 quote list 的 `quotes_adjustment`（其 `:58-66` 还依赖 `rise_speed`） | 旧 Python 自身缺陷；C++ 文档模型不会崩 | 不要再走 `quotes_adjustment`；写专门的 volume-profile 换算函数，返回 dict，见 §3.4 |
| I4 | 5 个控制消息直连上游超时 | 上游无响应或这些请求体/会话条件不成立，未知 | 不是 C++ 网关引入；旧客户端也没有高层调用路径 | 维持“未实现/不保证可用”，不做盲修，见 §4 |
| A1（新） | `VolumeProfile.deserialize` 返回的 `close/open/high/low/pre_close/vol` 是垃圾值 | `volume_profile.py:62-76` 把头部 `price`/`vol` 同名覆盖 | 旧 Python 缺陷；C++ 注释已提到这一覆盖，但 C++ 自己保存了 wire 字段 | 循环内改名为 `price_delta` / `row_vol`，见 §3.3 |
| A2（新） | `vol_profile[*].price` 变成 4294968468、8589935763 … | `get_price` 对 `bf ff ff ff 1f` 返回 4294967295；正确语义是 int32 的 -1 | 旧 Python 缺陷；C++ 的 `parse_volume_profile` 也曾同样累加（主会话已修，回包 hex 不变） | 对 `price_delta` 做 int32 符号还原，Python 与 C++ 同步，见 §3.3 |

> 补充（同模式，未观察到崩溃）：`ex_quotation/history_transaction.py:32` 也用了 `['BUY','SELL','NEUTRAL'][buy_sell]`；本轮 ex 的 120 条样本只有 0/1/2，没有 5。建议同样改成映射。`quotation.K_Line_Offset` Python 直接继承 `K_Line`，因此 period=13 的修复对它同样有效；C++ 的 `0x052d` 另有一份解码，见 §1.5。

---

## 1. I1 — `quotation.K_Line` 的 PERIOD.SECONDS（13）

### 1.1 复现

**上游原始响应**：`C:\Users\Lison\AppData\Local\Temp\opentdx_review\sec_body.txt`（第 1 列 `13` 为 period，第 2 列是 body hex）。

- 请求：`K_Line(MARKET.SZ, '000001', PERIOD.SECONDS, 1, 0, 20, ADJUST.NONE)` 的 `serialize()` 直发上游。
- 响应 body：**482 字节**；`<H count = 20`；`2 + 20 × 24 = 482`，每根恰好 24 字节 = `u32 date_num + 4 个 varint + f32 vol + f32 amount`。
- 20 根都能按 `get_price` 顺序走完，最后 `pos == 482`，无 up/down 计数尾巴。

**旧 Python（直连真实客户端 `StandardClient`）**：

```
get_kline(SZ, '000001', PERIOD.SECONDS, count=20)
  -> ValueError: year is too large
     baseClient.py:78 call -> kline.py:28 -> help.py:172
```

单独跑 `K_Line(...).deserialize(sec_body)` 同样报 `ValueError: year is too large`。

**C++（本轮用旧的 parse_kline_dbg.exe，输入 `13 <fixture hex>`）**：

```
period=13 ok=0 bars=19 err=K-line float tail truncated
bodylen=482
```

### 1.2 源码位置与直接原因

`opentdx/parser/quotation/kline.py`（HEAD）：

```python
22  minute_category = self.period.value < 4 or self.period.value == 7 or self.period.value == 8
...
26  date_num, = struct.unpack('<I', data[pos: pos + 4])
...
28  date_time = to_datetime(date_num, minute_category)
...
43  try_date_time = to_datetime(try_date, minute_category)
```

- period=13 → `minute_category=False` → `help.py:167-170` 走“YYYYMMDD 整数”分支：`year = 0x2b372c87 // 10000 = 72503` → `year > datetime.now().year` → `raise ValueError("year is too large")`。
- C++ 的等价代码在 `cpp_server/src/protocol.cpp:15-36`（`is_minute_period` / `decode_date_num`）。period=13 → 非分钟分支 → `y=72503`，超出 `1990..2200` → `decode_date_num` 返回 false。`parse_kline`（`protocol.cpp:509`）里的可选 up/down 尾巴判断（约 `:541-558`）于是把下一根 bar 的 4 字节 date 当成两个 u16 count 吃掉，后续 bar 全部错位，最终在 `protocol.cpp:535` 报 `K-line float tail truncated`。**“float tail” 是错位后的次生现象，不是响应真的少了 float。**
- 调用链：`service.cpp:257` → `parse_kline(ur.body, spec.period, ...)`。错误字符串与实际打印一致。`protocol.cpp:275` 已从请求 `body[10:12]` 正确读出 period=13 并原样传入，不是周期字段丢失或错位。

> **不能只把 13 加进 `minute_category`。** 实测 `to_datetime(0x2b372c87, True)` 会得到 `year=2009`、`md=1159`（month=11, day=59），改报 `ValueError: day is out of range for month`。period=13 必须走独立的 seconds 分支。

### 1.3 实测日期编码：2003-12-31 零点起的秒数

对 `sec_body.txt` 的 `date_num` 做两种假设比较：

| bar | `date_num` | `datetime(2003,12,31) + timedelta(seconds=date_num)` | 与上一根差 |
|---:|---:|---|---:|
| 0 | `0x2b372c87` | 2026-12-21 14:56:07 | — |
| 1 | `0x2b372c8a` | 2026-12-21 14:56:10 | +3 s |
| 18 | `0x2b372cbd` | 2026-12-21 14:57:01 | +3 s |
| 19 | `0x2b372d70` | 2026-12-21 15:00:00 | +179 s |

- `date_num % 86400` 正好是当天的秒数（最后 `0x2b372d70 % 86400 = 54000 = 15:00:00`）；`date_num // 86400 - 1` 是自 2004-01-01 起的天数。
- 换 `times` 实测（每档取最近 10 根，最后一根都跳到 15:00:00）：除最后一个 15:00 的收盘跳变外，`times=5/15/30/60` 时相邻 `date_num` 的差恰好为 5/15/30/60 秒；`times=1` 时相邻差为 3 秒（本轮样本如此，疑似最小粒度）。说明 `date_num` 的单位确实是“秒”，`times` 决定取样间隔。
- **零点校准**：用 `times=60、count=800` 连续取 5 页（`start=0,800,1600,2400,3200`），按“2003-12-31 零点”换算出的交易日跨 2026-11-27 至 2026-12-21，全部只落在工作日；例如 `start=0` 一页是 12-16(三)、12-17(四)、12-18(五)、12-21(一)，`start=800` 是 12-11(五)、12-14(一)、12-15(二)、12-16(三)。若按直觉用 **2004-01-01** 零点，`start=0` 会变成 12-17(四)、12-18(五)、**12-19(六)**、12-22(二)，出现周六——显然不对。因此零点应取 **2003-12-31 00:00:00**（等价于 `datetime(2004,1,1) + timedelta(seconds=date_num - 86400)`；可视作协议按“第 1 天”计日造成的固定 +1 天偏差）。
- 该结论来自 2026-11-27 … 2026-12-21 的五页数据，更早历史日期未取到样本；按线性秒计数推断应同样成立。

### 1.4 旧 Python 修复建议（示意 diff，未应用）

```diff
--- a/opentdx/parser/quotation/kline.py
+++ b/opentdx/parser/quotation/kline.py
@@
 import struct
+from datetime import datetime, timedelta
 from typing import override
@@
 from opentdx.utils.help import get_price, to_datetime
 
 
+SECONDS_EPOCH = datetime(2003, 12, 31)   # 不是 2004-01-01，见 §1.3
+
+
+def _decode_seconds_datetime(num: int) -> datetime:
+    """period=13 的 date_num 是从 2003-12-31 00:00:00 起算的秒数。"""
+    if not 0 < num <= 0xFFFFFFFF:
+        raise ValueError("invalid seconds date_num")
+    dt = SECONDS_EPOCH + timedelta(seconds=int(num))
+    if dt.year > datetime.now().year:      # 保持 to_datetime 的越界约定
+        raise ValueError("year is too large")
+    return dt
+
+
 @register_parser(0x523)
 class K_Line(BaseParser):
@@
         minute_category = self.period.value < 4 or self.period.value == 7 or self.period.value == 8
+        seconds_category = self.period.value == 13
+
+        def decode_date(num: int) -> datetime:
+            if seconds_category:
+                return _decode_seconds_datetime(num)
+            return to_datetime(num, minute_category)
 
         bars = []
         for _ in range(count):
             date_num, = struct.unpack('<I', data[pos: pos + 4])
             pos += 4
-            date_time = to_datetime(date_num, minute_category)
+            date_time = decode_date(date_num)
@@
-                    try_date_time = to_datetime(try_date, minute_category)
+                    try_date_time = decode_date(try_date)
```

要点和边界：

- **两处调用都要改**：`date_time` 与 `try_date_time`。up/down 尾部判定复用同一个日期解码结果；只改一处会让每个非末尾 bar 的“下一根日期”被误当计数。
- 保留原来的 `try/except ValueError` 分支：`num <= 0`、换算年份超过当前年等继续抛 `ValueError`，这样小的 up/down 打包值（如 0、或年份 < 当前 bar 年份）仍走“counts”分支。注意这个尾部启发式对任何 period 都不是绝对可靠：若 up/down 恰好打包成 2004..当前年的合法日期，会被误认为日期；这是原有机制的固有限制，不是本次引入的。
- 输入是 u32；最大 `0xFFFFFFFF` 换算到 2140 年左右，会因 `year > now` 被拒绝，不会溢出。这里保持无时区 naive `datetime`，与旧客户端其它 K 线的返回类型一致。
- 回归用例（建议）：
  - `_decode_seconds_datetime(0x2b372c87) == datetime(2026,12,21,14,56,7)`；`0x2b372d70 == datetime(2026,12,21,15,0)`。
  - `K_Line(SZ,'000001',SECONDS,1,0,20).deserialize(sec_body)` → 20 根，`pos==482`，无 `up_count/down_count` 键，首尾时间同上。
  - `times=5` 步长 5 秒等；`times=1` 步长 3 秒（上游粒度）。
  - 原来的 0..12 周期行为不变（尤其 0..3、7、8 的分钟线和 4/5/6 的日周月线）。
  - `K_Line_Offset(..., PERIOD.SECONDS, ...)` 因 Python 继承同一 `deserialize`，应一并通过。

### 1.5 C++ 侧对应修复建议（未应用；仅供后续处理）

**不要**把 13 加进 `is_minute_period`。需要给 `protocol.cpp:decode_date_num` 新增 period==13 分支（`parse_kline` 的尾部日期探测依赖它）。建议片段：

```cpp
// cpp_server/src/protocol.cpp —— 建议补丁，未应用到工作树
static bool decode_seconds_ymd(std::uint32_t n, int& y, int& m, int& d) {
    if (n < 86400u) return false;            // 早于 2004-01-01
    std::uint32_t days = n / 86400u - 1u;    // 从 2004-01-01 起的天数
    y = 2004;
    for (;;) {
        const bool leap = (y % 4 == 0 && y % 100 != 0) || (y % 400 == 0);
        const std::uint32_t yd = leap ? 366u : 365u;
        if (days < yd) break;
        days -= yd;
        ++y;
    }
    static const int mdays[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    const bool leap = (y % 4 == 0 && y % 100 != 0) || (y % 400 == 0);
    m = 1;
    for (;;) {
        const std::uint32_t md =
            static_cast<std::uint32_t>(mdays[m - 1]) + (m == 2 && leap ? 1u : 0u);
        if (days < md) break;
        days -= md;
        ++m;
    }
    d = static_cast<int>(days) + 1;
    return true;
}

bool decode_date_num(std::int64_t num, std::uint16_t period, int& y, int& m, int& d) {
    y = m = d = 0;
    if (num <= 0) return false;
    if (period == 13) {
        if (num > 0xFFFFFFFFLL) return false;
        if (!decode_seconds_ymd(static_cast<std::uint32_t>(num), y, m, d)) return false;
        return y >= 1990 && y <= 2200 && m >= 1 && m <= 12 && d >= 1 && d <= 31;
    }
    if (is_minute_period(period)) {
        // ... 原逻辑不动
    }
    // ... 原逻辑不动
}
```

- `cpp_server/src/codecs_standard_info.cpp` 的 `0x052d K_Line_Offset` 有另一份 `is_minute_period`（:667）、`decode_kline_datetime`（:691）和 `parse_kline_offset`（:782）。它当前也把 period=13 当非分钟处理；修的时候要让 `decode_kline_datetime` 走 seconds 分支，并取出 `hour=(num%86400)/3600`、`minute=(num%3600)/60`、`second=num%60`。现有输出格式在 `:832` 是 `"%04d-%02d-%02d %02d:%02d:00"`，对 13 要改成 `%02d:%02d:%02d` 并传秒。此路径本轮未单独抓包，按两份 decoder 的同构推断为同根问题，修复前建议补一条 0x052d period=13 的 fixture。
- 验证对照：`0x2b372c87 -> 2026-12-21 14:56:07`、`0x2b372d70 -> 2026-12-21 15:00:00`、`0x2b30827c -> 2026-12-16 13:37:00`（`times=60, start=0` 第一根）。修复后 `parse_kline(body,13)` 应 `bars=20` 且 `build_kline` 能还原 482 字节原文。
- 旧 `ex_quotation/kline.py:17`、`ex_quotation/kline2.py:17` 也有同样的 period 判断式，但它们属另一套协议（0x23ff/0x2489），日期编码未验证，**不要顺手套用**本节的 epoch；需先取一份 period=13 的 ex fixture 再判断。

---

## 2. I2 — `get_transaction` 的 `buy_sell = 5` 导致 IndexError

### 2.1 复现（真实上游）

旧客户端 `StandardClient(raise_exception=True).connect('110.41.147.114')` 登录后：

```
get_transaction(MARKET.SZ, '000001')            # date=None -> 0x0fc5 Transaction
  -> IndexError: list index out of range      # quotation/transaction.py:38

get_transaction(MARKET.SZ, '000001', date(2026,12,18))   # -> 0x0fb5 HistoryTransaction
  -> IndexError: list index out of range      # quotation/history_transaction.py:37
```

0x0fc5 这一条 body 有 10 笔。按协议字段 `u16 minutes + varint price_delta + vol + trans + buy_sell + unknown` 手工解出：

| 序号 | time | price_delta | vol | trans | buy_sell | unknown |
|---:|---:|---:|---:|---:|---:|---:|
| 0 | 14:56 | 1054 | 29 | 4 | 0 | 0 |
| 1 | 14:56 | -1 | 15 | 1 | 1 | 0 |
| 2 | 14:56 | 0 | 48 | 6 | 1 | 0 |
| 3 | 14:56 | 1 | 72 | 4 | 0 | 0 |
| 4 | 15:00 | -4 | 5385 | 242 | 2 | 0 |
| 5 | 15:05 | 0 | 21 | 3 | **5** | 0 |
| 6 | 15:09 | 0 | 10 | 1 | **5** | 0 |
| 7 | 15:13 | 0 | 17 | 1 | **5** | 0 |
| 8 | 15:17 | 0 | 8 | 1 | **5** | 0 |
| 9 | 15:18 | 0 | 8 | 1 | **5** | 0 |

`buy_sell` 分布是 `{0:2, 1:2, 2:1, 5:5}`，解析位置最后 `pos == 76 == len(body)`（对齐正确）。`5` 全都出现在 15:05–15:18，明显是**盘后固定价格交易**；旧文档也明确把 5 定义为盘后：

- `doc/parser_reference.md:185`（HEAD）的 `SymbolTransaction` 说明：`bs_flag: H`（0=买, 1=卖, 2=中性, 5=盘后）。
- `doc/tdxclient_guide.md:120`：`bs_flag: 0=买入 / 1=卖出 / 2=中性 / 5=盘后`。
- `opentdx/parser/mac_quotation/symbol_transaction.py:20` 的注释同样写 `5=盘后`。

同一天 0x0fb5 HistoryTransaction 的 10 笔也是 `{0:2, 1:3, 2:1, 5:4}`（4 笔 5 在 15:05–15:18）。0x0fc6 HistoryTransactionWithTrans 同样 `{0:2,1:3,2:1,5:4}`，它的 `buy_sell` 是 `<H`，一样在 `history_transaction_with_trans.py:40` 越界。由此可知这不是上游异常值，而是旧客户端漏了合法枚举值。

### 2.2 源码位置

- `opentdx/parser/quotation/transaction.py:38`：`'action': ['BUY','SELL','NEUTRAL'][buy_sell]`
- `opentdx/parser/quotation/history_transaction.py:37`：同上
- `opentdx/parser/quotation/history_transaction_with_trans.py:40`：同上（buy_sell 用 `<H` 读）
- 同模式：`opentdx/parser/ex_quotation/history_transaction.py:32`（`buy_sell` `<H`；本轮 ex 的 120 条样本只出现 0/1/2，未实测到崩溃）
- 依赖：`standardClient.py:244-262` 的 `get_transaction`；`date is None` 走 `Transaction`，否则走 `HistoryTransaction`；`HistoryTransactionWithTrans` 没有找到高层调用点，但已被 `quotation/__init__.py` 导出。

### 2.3 修复建议（示意 diff，未应用）

建议统一一个小函数（放在 `quotation` 内部任一被共享的模块，或各文件内联）：

```python
# 0=BUY, 1=SELL, 2=NEUTRAL, 5=盘后（AFTER_HOURS）
_ACTION = {0: 'BUY', 1: 'SELL', 2: 'NEUTRAL', 5: 'AFTER_HOURS'}

def transaction_action(buy_sell: int) -> str:
    return _ACTION.get(buy_sell, 'UNKNOWN')   # 未知枚举不得再抛异常
```

四个调用点都替换：

```diff
-                'action': ['BUY', 'SELL', 'NEUTRAL'][buy_sell],
+                'action': transaction_action(buy_sell),
```

边界 / 验证：

- 0/1/2 的输出保持 `BUY/SELL/NEUTRAL` 不变；5 输出 `AFTER_HOURS`；其它值（3/4/很大值）→ `UNKNOWN`，不再崩。
- `get_transaction` 自己不做 `action` 处理，只对 `price` 除 divisor，所以改 parser 后上层自动受益。
- 建议回归样本：上面 0x0fc5 的 10 笔（含 5 笔 5）、0x0fb5 的 10 笔（含 4 笔 5）、0x0fc6 的 10 笔（含 4 笔 5）；并断言 `len(result)==10`。
- C++ 现状（非崩溃，属语义不一致）：`cpp_server/src/codecs_standard_series.cpp:316-324` 的 `transaction_action` 只有 0/1/2，其余含 5 都返回 `"UNKNOWN"`；ex 的 `codecs_ex_series.cpp:205-211` 则明确 `case 5: return "AFTER_HOURS"`。从本轮 state DB 读到的三份文档确实是 `actions=['BUY','NEUTRAL','SELL','UNKNOWN']`、`buy_sell=[0,1,2,5]`。建议 C++ 也补 `case 5: return "AFTER_HOURS";`（改的是归一化派生字段，build 仍优先用原 `buy_sell` / `*_hex`，不影响回包）。

---

## 3. I3 — `get_vol_profile` 的 AttributeError（及 VolumeProfile 的附带缺陷）

### 3.1 复现与直接原因

旧客户端真实调用：

```
get_vol_profile(MARKET.SZ, '000001')
  -> AttributeError: 'str' object has no attribute 'get'
     standardClient.py:117 get_vol_profile -> standardClient.py:59 quotes_adjustment
```

调用链：`standardClient.py:116` 调 `quotation.VolumeProfile(...)` 得到 **dict**（key 为 `market, code, close, ...`，`type(quotes_list) is dict`）；`:117` 传给 `quotes_adjustment()`。`quotes_adjustment` 的 `for quotes in quotes_list:` 在 dict 上迭代得到的是字符串 key（第一个是 `'market'`），于是 `quotes.get('market')` → `'str' object has no attribute 'get'`。即使能跳过这里，`quotes_adjustment` 还会访问 VolumeProfile 没有的 `rise_speed`（`standardClient.py:66`，会 KeyError）——**所以“给 dict 套一层 list”也不是可用修复**。

源码：

- `opentdx/client/standardClient.py:57-93` `quotes_adjustment` 的输入是 `list[dict]`，并假设存在 `rise_speed`、`handicap` 等报价字段；
- `standardClient.py:115-117` `get_vol_profile` 的返回类型注解是 `list[dict]`，但 `VolumeProfile.deserialize`（`opentdx/parser/quotation/volume_profile.py:78-101`）实际返回 **单个 dict**。`tdxClient.stock_vol_profile` 的文档字段（`market/code/close/.../vol_profile`）也描述的是单个对象；`tests/test_quotation_client.py:190` 的 `isinstance(result, list)` 断言应是误标。

### 3.2 同一 `deserialize` 里的两个独立错误（**新发现**）

真实 0x051a 响应（SZ 000001，body 213B，count=15）：

| 字段 | 旧 Python 实际返回 | 修正后应为 | 说明 |
|---|---:|---:|---|
| `close` | **1** | 1177 | `close` 被 `vol_profile` 循环尾巴的 `price` 覆盖（最后一次 delta=1） |
| `open` | **-3** | 1173 | `open + price`：原 `price` 被覆盖为 1，`-4 + 1 = -3` |
| `high` | **9** | 1185 | `8 + 1 = 9` |
| `low` | **-6** | 1170 | `-7 + 1 = -6` |
| `pre_close` | **-6** | 1170 | 同上 |
| `vol` | **28793** | 1077668 | 被最后一根 `vol_profile` 的 vol 覆盖 |
| `vol_profile[1].price` | **4294968468** | 1172 | `0xFFFFFFFF` 被当成 +4294967295 累加 |
| `vol_profile[2].price` | **8589935763** | 1171 | 同上 |
| `vol_profile[14].price` | **8589935777** | 1185 | 同上 |

修正后的 `vol_profile` 价格依次为 `1173, 1172, 1171, 1174, …, 1185`；15 个价位全部落在当日 `low=1170 .. high=1185`（原始顺序并非单调，这里只用于证明数值落在合理区间）。另外 `sum(vol_profile[*].vol) = 1077668 = 头部总 vol`，也证明第 6 行应为 1077668 而不是 28793。

**A1：变量遮蔽**（`volume_profile.py:16-30` 与 `:62-89`）

```python
 20  price, pos = get_price(data, pos)       # 基价 = 1177
...
 27  vol, pos = get_price(data, pos)         # 总量 = 1077668
...
 64  for _ in range(count):
 65      price, pos = get_price(data, pos)   # 覆盖：变成最后一根的 delta = 1
 66      vol, pos = get_price(data, pos)     # 覆盖：变成最后一根的 vol = 28793
...
 78  return {
 81      'close': price,                     # 用了被覆盖的 price
 82      'open': open + price,               # 也用了被覆盖的 price
...
 88      'vol': vol,                         # 被覆盖
```

`cpp_server/src/codecs_standard_series.cpp:49-56` 的注释其实已经指出旧 parser “reused the names `price` and `vol` ... overwriting the first quote `price`/`vol`”，并把 `base_price` / `total_vol` 分开保存；所以 C++ 的 JSON 没这个 A1 现象，但旧 Python 的用户会直接拿到错字段。

**A2：负 `price_delta` 的 int32 符号**

wire 上出现 `bf ff ff ff 1f`，旧 `get_price`（`opentdx/utils/help.py:112-147`）按它的 6+7 位格式累加得到 `0xFFFFFFFF = 4294967295`。后续 `start_price += price` 就一路变成 4.29e9/8.59e9。把每个 `price_delta` 视作 **有符号 int32（二补码）** 后：

- `0xFFFFFFFF -> -1`；1173 → 1172 → 1171 → +3 → 1174 → … → 1185，全部在当日最高/最低之间。
- 另外 3 只股票实测同样模式：600000 的 raw 序列含 `0xFFFFFFFC`（−4）等，按 int32 修正后价位 1038..1060，也全部在当日 low..high；300750 有 502 档（raw 中多次出现 ~4.29e9），修正后 20468..20989 在 [20466,20990]；510300 修正后 4063..4089 在 [4063,4090]。未修正时这些价位都落在 4.29e9 以上，显然是坏值。
- **C++ 也曾复现 A2（主会话已修）**：本轮把 0x051a 的旧 state DB 拷贝后用 DuckDB 查 `serve.documents`（kind=`quotation.volume_profile`）：`vol_profile[1]` 是 `price_delta: 4294967295, price: 4294968468`，`vol_profile[2]` 是 `price_delta: 4294967295, price: 8589935763`，与旧 Python 一致。`parse_volume_profile` 的 `start_price = sat_add(start_price, price_delta)`（`codecs_standard_series.cpp:900-920` 附近）没有符号还原。**若只修 Python 不修 C++，同一响应在两边的 `price` 仍会不同。**

### 3.3 VolumeProfile parser 修复建议（示意 diff，未应用）

```diff
--- a/opentdx/parser/quotation/volume_profile.py
+++ b/opentdx/parser/quotation/volume_profile.py
@@
         vol_profile = []
         start_price = 0
         for _ in range(count):
-            price, pos = get_price(data, pos)
-            vol, pos = get_price(data, pos)
+            price_delta, pos = get_price(data, pos)
+            row_vol, pos = get_price(data, pos)
             buy, pos = get_price(data, pos)
             sell, pos = get_price(data, pos)
 
-            start_price += price
+            # 本字段负值以上游的 32-bit 二补码 varint 出现（如 0xFFFFFFFF = -1）
+            if 0x80000000 <= price_delta <= 0xFFFFFFFF:
+                price_delta -= 0x100000000
+
+            start_price += price_delta
             vol_profile.append({
                 'price': start_price,
-                'vol': vol,
+                'vol': row_vol,
                 'buy': buy,
                 'sell': sell
             })
```

要点和边界：

- 只对 `vol_profile[*].price_delta` 做这个 int32 还原；其它字段（`base_price` / 各 delta / `vol`）继续用 `get_price` 的 6+7 位有符号编码，不要全局改 `get_price`。在 4 只样本里只有 price_delta 出现 0xFFFFFFFF/0xFFFFFFFC 这种 32 位回绕。
- `price_delta` 在 `0x80000000..0xFFFFFFFF` 才按二补码取负；`base_price` 等是正常小整数。若上游某天真的出现 >2^31 的正价格 delta（不可能的量级），会被误判为负——可再加“累加后落在合理区间”的断言做保险。
- 变量重命名之后，`return` 里的 `close` 重新使用头部 `price`（1177），`open/high/low/pre_close` 也使用未覆盖的基价加 delta，`vol` 用头部的 1077668。**两种修改必须一起做**；只改重命名会让 `vol_profile` 的 price 仍是 4.29e9，只改符号则头部字段仍错。
- 回归断言：`profile['close']==1177`、`open==1173`、`high==1185`、`low==1170`、`pre_close==1170`、`vol==1077668`；`profile['vol_profile'][1]=={'price':1172,'vol':14016,'buy':3406,'sell':9406}`；`sum(r['vol'] for r in profile['vol_profile']) == profile['vol']`；`low <= r['price'] <= high` 对所有行成立。
- C++ 同步修复（**主会话本轮已应用**，`codecs_standard_series.cpp::parse_volume_profile`）：在 `parse_volume_profile` 取到 `price_delta` 后做同样的 int32 还原，例如
  `if (price_delta >= 0x80000000LL && price_delta <= 0xFFFFFFFFLL) price_delta -= 0x100000000LL;`
  再 `sat_add`。因为文档另存了 `price_delta_hex`，`put_varint_field` 重建时会优先用原 hex（见 `codecs_standard_series.cpp` 的 `put_varint_field`），这样既可保持回包字节不变，又能修正 `price` 汇总值。

### 3.4 Client 侧 `get_vol_profile` 修复建议（示意，未应用）

不要把 dict 传进 quote-list 的 `quotes_adjustment`。建议写一个专用换算函数（同文件 `StandardClient` 内），返回 **dict**，并把注解/测试改成 dict：

```python
    def _adjust_volume_profile(self, profile: dict) -> dict:
        """VolumeProfile 是单个 dict；按其它 quote getter 的约定换算单位。"""
        market = profile.get('market')
        code = profile.get('code')
        divisor = self._get_divisor(market, code) if market and code else 100

        for key in ('close', 'open', 'high', 'low', 'pre_close', 'neg_price'):
            if key in profile:
                profile[key] /= divisor
        for side in ('bid', 'ask'):
            for level in profile['handicap'][side]:
                level['price'] /= divisor
        for row in profile['vol_profile']:
            row['price'] /= divisor
            for key in ('vol', 'buy', 'sell'):
                row[key] *= 100        # 手 -> 股（与 quotes_adjustment 对 vol 的换算一致）
        for key in ('vol', 'cur_vol', 'in_vol', 'out_vol'):
            if key in profile:
                profile[key] *= 100
        return profile

    @update_last_ack_time
    def get_vol_profile(self, market: MARKET, code: str) -> dict:
        profile = self.call(quotation.VolumeProfile(market, code))
        if not profile:
            return profile
        return self._adjust_volume_profile(profile)
```

- **单位依据**：样本 `amount=1270585856`、`vol=1077668`，`amount/(vol*100) = 11.79`，与 11.77 元价位吻合，故 `vol` 是“手”，×100 后是股；`sum(vol_profile[*].vol)` 也正好等于 1077668，因此 vol_profile 的 vol/buy/sell 同样要 ×100。价格类字段用 `_get_divisor` 除（`000001` 为 100 → 1177→11.77）。`amount/s_amount/open_amount` 不在本 helper 中换算（`quotes_adjustment` 对 `open_amount` 的处理不宜照搬；如需统一请另行核对单位）。
- **不调用 `quotes_adjustment` 的理由**：它需要 `rise_speed`（VolumeProfile 没有），会 KeyError；它也不会处理 `vol_profile` 里的价格/量；它的循环假设是 list。**不要用 `[profile]` 包一层冒充 list**。
- 把 `standardClient.py:115` 与 `tdxClient.stock_vol_profile` 的返回类型改成 `dict`，测试 `tests/test_quotation_client.py:190` 改为 `isinstance(result, dict)` 并断言 `vol_profile` 等键；`tdxClient` 的 docstring 目前写 `vol_profile : list` 是字段值，不是整体返回类型，保持说明即可。
- 若想更保守，可只做“不调用 quotes_adjustment、直接返回 parser dict”止血；但那样返回的 1177 是“分”、1077668 是“手”，与此前其它 getter 的元/股口径不一致。上面是推荐口径，单位选择需维护者确认。

---

## 4. I4 — 5 个控制消息直连上游超时

### 4.1 实测

使用与其它标准请求相同的 `LOGIN_STD` 握手，同一主站 `110.41.147.114:7709`，每次 5 秒 socket 超时，单独连接：

| 消息 | 类（`opentdx/parser/quotation/server.py`） | 结果 |
|---|---|---:|
| 基线 `HeartBeat`（0x0004） | `HeartBeat` | OK：0.34s，响应 `msg=0x0004`，body 10B |
| 0x264b | `f264b`（:166-169） | `TimeoutError: timed out`，5.10s |
| 0x26ac | `f26ac`（:171-174） | `TimeoutError: timed out`，5.09s |
| 0x26ad | `f26ad`（:176-182） | `TimeoutError: timed out`，5.10s |
| 0x26ae | `f26ae`（:187-190） | `TimeoutError: timed out`，5.09s |
| 0x26b1 | `f26b1`（:192-195） | `TimeoutError: timed out`，5.08s |

（另外两台 `main_hosts` 主机连 HeartBeat 都 5 秒超时，因此它们不能用于对照，未计入结论。）本轮日志：`%TEMP%\opentdx_review\legacy_control_probe.out.txt`。

### 4.2 旧客户端是否存在实际调用路径

没有找到：

- 这 5 个类只定义了 `__init__` 构造请求 body，**没有 `deserialize`** → 走 `BaseParser.deserialize` 原样返回 bytes（`opentdx/parser/baseParser.py:25` 附近），本来就是“未实现”的桩。旧 `doc/parser_reference.md` 也把它们标为“未实现”。
- `opentdx/parser/quotation/__init__.py` 的 import / `__all__` 没有这 5 个名字（只能从 `opentdx.parser.quotation.server` 子模块显式 import）。
- 对 HEAD 全仓 `git grep` 只命中：`server.py` 的 5 个类定义 + `doc/parser_reference.md` 的 5 行说明；`StandardClient`/`tdxClient`/tests 没有任何调用；历史提交（`3d8d976`、`defd8d3`、`4b0ff19`、`0d8803d`）里也仅此而已。`docs/parser_audit.md`（旧提交临时文件）同样只记为“无 deserialize，返回 raw bytes”。
- 因而只有用户手工 `from opentdx.parser.quotation.server import f26ac; client.call(f26ac())` 这种路径才能触发；没有随库发布的高层 API。

### 4.3 结论与建议

- **不是 C++ 网关回归**：直接连真实上游（不经过 `tdx_server.exe`）也超时，同连接 HeartBeat 正常。旧客户端自己也没有任何调用路径，所以本轮无法指出“应修哪段旧客户端代码”。
- 不应盲改请求体。超时的可能原因：请求体只是历史逆推（`f26ac` 的 MAC 是写死的 `macadd`、`f26ad` 带猜测密钥 `OPr2IHZ5r3luK9Ka`），可能缺会话前置、需要另一族服务/端口、或消息已被新版本淘汰。旧客户端对它们既无 deserialize 也无高层函数，**建议继续标记为“未实现/实验性”，不纳入可用能力清单**；若要支持，需先在官方客户端抓一次成功往返（含登录上下文）再定协议，而不是凭猜测 body 修补。
- `BaseClient.call` 对响应的等待/超时取决于 transport 配置（旧客户端默认并非 `nonblocking` 的 Future 路径）；这只会把上游超时变成用户可见的等待，不是根因。不要靠加 timeout 来冒充修复。

---

## 5. 未修复 / 待确认清单

| 项目 | 状态 | 需要确认的事 |
|---|---|---|
| SECONDS 零点 `2003-12-31` | 已在 2026-11-27..2026-12-21、5 页 800 根样本上校准；未改代码 | 更早年份（尤其 2004 附近）是否同一线性编码；用 0x052d/历史偏移再取一根老数据验证 |
| SECONDS C++ 补丁 | 仅给建议片段，未编译/未运行（按约束未改 `cpp_server`） | 合入后跑 `parse_kline_dbg`（period=13 应 `bars=20` 且 rebuild 等长）；补 0x052d period=13 fixture；确认 `datetime` 是否要改输出为带秒 |
| ex_quotation 的 K_Line/K_Line2 | 只做了源码比对，未验证 | 取 ex 的 period=13 样本确认是否也是秒编码，不能直接套 2003-12-31 |
| `buy_sell=5` | 本轮 0x0fc5/0x0fb5/0x0fc6 均有真实 5 样本；修法已给出 | 是否还要把 C++ `transaction_action` 的 5 从 `UNKNOWN` 改成 `AFTER_HOURS`；其它未知枚举是否保留 `UNKNOWN` |
| VolumeProfile A2 int32 语义 | 4 只股票、各 count 档均自洽（修正后在 low..high、且 `vol_profile` 总量等于总 vol） | 是否上游的 `price_delta` 都按 int32 二补码；C++ 是否同步修 `price` 汇总（回包仍用 `price_delta_hex`） |
| VolumeProfile 换算单位 | 价格 ÷100、量 ×100 来自当日 `amount/(vol×100)` 与量合计的自洽 | `s_amount/open_amount/neg_price` 是否沿用 quotes 的口径；返回类型是否正式定为 dict（改注解/测试） |
| 5 个控制消息超时 | 直连可复现；无调用路径 | 上游到底要什么请求/会话；在拿到成功抓包前不建议投入修改 |

## 6. 证据与复现物（临时目录，非交付物）

- `C:\Users\Lison\AppData\Local\Temp\opentdx_review\sec_body.txt`：period=13 的 482B 原始 body。
- `C:\Users\Lison\AppData\Local\Temp\opentdx_review\parse_kline_dbg.cpp` / `parse_kline_dbg.exe`：C++ `parse_kline` 的调试程序；本轮输入 `13 <hex>` 得 `period=13 ok=0 bars=19 err=K-line float tail truncated`。
- `C:\Users\Lison\AppData\Local\Temp\opentdx_review\direct_results.json`：本轮抓取的 0x051a / 0x0fc5 / 0x0fb5 / 0x0fc6 等响应 body。
- `C:\Users\Lison\AppData\Local\Temp\opentdx_review\legacy_control_probe.out.txt`：5 个控制消息 + HeartBeat 基线的直连结果。
- 旧客户端逐文件与 `git show HEAD:<path>` 比对一致（kline.py、transaction.py、history_transaction*.py、volume_profile.py、standardClient.py、help.py、server.py、quotation/__init__.py）。

**再次声明**：本轮只在工作区新增 `doc/legacy_client_issues.md`。旧 `opentdx/` 没有被恢复，`cpp_server/` 源码没有被修改，也没有应用文中的任何补丁。
