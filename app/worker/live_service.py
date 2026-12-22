"""Optional live TDX upstream channel.

The canonical Parquet warehouse remains the source for historical research.
This service is deliberately opt-in: it talks to the same TDX binary TCP
endpoints the old C++ service used, through the vendored pre-retirement Python
client (``worker/opentdx``).  It opens **no listening socket**; the worker is
only an outbound TCP client and the renderer still has ``connect-src 'none'``.

A live quote is a point-in-time observation, not a finalized bar.  The OHLCV
payload marks ``quality == "LIVE"`` and must not be fed into factor labels or
backtests as if it were a closed daily snapshot.  Finalizing and appending new
bars to the canonical warehouse is intentionally outside this first slice.
"""
from __future__ import annotations

import math
import re
import struct
import threading
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable

_SYMBOL_RE = re.compile(r"^CN\.(SH|SZ|BJ)\.(\d{6})$")

_INTERVAL_LABELS = {
    "intraday": "分时",
    "1m": "1分",
    "5m": "5分",
    "15m": "15分",
    "30m": "30分",
    "1h": "1时",
    "1D": "日线",
    "1W": "周线",
    "1M": "月线",
}
_LIVE_PERIOD_NAMES = {
    "1m": "MIN_1",
    "5m": "MIN_5",
    "15m": "MIN_15",
    "30m": "MIN_30",
    "1h": "MIN_60",
    "1D": "DAILY",
    "1W": "WEEKLY",
    "1M": "MONTHLY",
}
_MINUTE_STEP = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60}
_LIVE_INTERVALS = frozenset(_INTERVAL_LABELS)


class LiveUnavailable(RuntimeError):
    """The optional upstream TDX TCP channel could not serve the request."""


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _round(value: Any, digits: int = 4) -> float | None:
    number = _num(value)
    return None if number is None else round(number, digits)


def _wall_clock_epoch(value: datetime) -> int:
    """Encode a Shanghai wall-clock minute as UTC, matching data_service.

    Lightweight Charts formats numeric times through our own formatter, so
    this makes intraday labels identical to the local 1-minute chart.
    """
    return int(
        datetime(
            value.year,
            value.month,
            value.day,
            value.hour,
            value.minute,
            tzinfo=timezone.utc,
        ).timestamp()
    )


def _short_error(exc: BaseException) -> str:
    text = str(exc).strip() or type(exc).__name__
    return text.replace("\r", " ").replace("\n", " ")[:300]


class LiveService:
    """Small adapter around the vendored upstream client.

    ``client_factory`` and ``name_lookup`` are injection points for tests.  The
    factory must return an object with a ``q_client()`` method; real calls use
    ``opentdx.tdxClient.TdxClient`` from the vendored old client.
    """

    def __init__(
        self,
        name_lookup: Callable[[str], str | None] | None = None,
        client_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._name_lookup = name_lookup or (lambda _symbol: None)
        self._client_factory = client_factory
        self._lock = threading.RLock()
        self._client: Any = None
        self._q: Any = None
        self._host: str | None = None
        self._port: int | None = None
        self._last_error: str | None = None

    # ------------------------------------------------------------------
    # connection lifecycle
    # ------------------------------------------------------------------
    def _disconnect_locked(self) -> None:
        q = self._q
        self._q = None
        self._client = None
        if q is not None:
            try:
                q.disconnect()
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            self._disconnect_locked()

    def _ensure(self) -> Any:
        with self._lock:
            if self._q is not None and bool(getattr(self._q, "connected", False)):
                return self._client
            self._disconnect_locked()
            try:
                if self._client_factory is not None:
                    client = self._client_factory()
                else:
                    # Import lazily: the offline path (and its tests) does not
                    # parse the whole vendored package just to boot.
                    from opentdx.tdxClient import TdxClient

                    client = TdxClient()
                q = client.q_client()
                try:
                    q.raise_exception = True
                except Exception:
                    pass
                result = q.connect()
                if result is None or not bool(getattr(q, "connected", False)):
                    raise LiveUnavailable("无法连接 TDX 上游行情主机")
                login = q.login()
                if login is None or login is False:
                    raise LiveUnavailable("TDX 上游登录失败")
                self._client = client
                self._q = q
                self._host = getattr(q, "ip", None)
                self._port = getattr(q, "port", None)
                self._last_error = None
                return client
            except LiveUnavailable as exc:
                self._last_error = _short_error(exc)
                self._disconnect_locked()
                raise
            except Exception as exc:  # socket/DNS/login/parser failures
                self._last_error = _short_error(exc)
                self._disconnect_locked()
                raise LiveUnavailable(
                    f"无法连接 TDX 上游行情主机：{_short_error(exc)}"
                ) from exc

    def _call(self, fn: Callable[[Any], Any]) -> Any:
        """Run one client operation, reconnecting once after a dropped link."""
        last_exc: BaseException | None = None
        for attempt in range(2):
            try:
                client = self._ensure()
                return fn(client)
            except LiveUnavailable as exc:
                last_exc = exc
                self._disconnect_locked()
                if attempt == 1:
                    break
            except Exception as exc:
                last_exc = exc
                self._last_error = _short_error(exc)
                self._disconnect_locked()
                if attempt == 1:
                    break
        message = _short_error(last_exc) if last_exc is not None else "未知错误"
        raise LiveUnavailable(f"TDX 上游实时行情不可用：{message}") from last_exc

    # ------------------------------------------------------------------
    # validation and helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _validate_symbol(symbol: str) -> tuple[str, str]:
        if not isinstance(symbol, str):
            raise ValueError("symbol 必须是字符串")
        match = _SYMBOL_RE.match(symbol)
        if not match:
            raise ValueError(f"非法标的代码: {symbol!r}")
        return match.group(1), match.group(2)

    @staticmethod
    def _clean_symbols(symbols: Any, limit: int = 50) -> list[str]:
        if not isinstance(symbols, list):
            raise ValueError("symbols 必须是数组")
        clean: list[str] = []
        for symbol in symbols:
            if isinstance(symbol, str) and _SYMBOL_RE.match(symbol) and symbol not in clean:
                clean.append(symbol)
            if len(clean) >= limit:
                break
        return clean

    @staticmethod
    def _market_enum(name: str) -> Any:
        from opentdx.const import MARKET

        try:
            return MARKET[name]
        except Exception as exc:
            raise ValueError(f"不支持的市场: {name}") from exc

    def _name(self, symbol: str) -> str | None:
        try:
            name = self._name_lookup(symbol)
        except Exception:
            name = None
        return name if isinstance(name, str) and name else None

    @staticmethod
    def _quote_symbol(row: dict[str, Any]) -> str | None:
        market = row.get("market")
        if hasattr(market, "name"):
            market = market.name
        elif isinstance(market, int):
            market = {0: "SZ", 1: "SH", 2: "BJ"}.get(market)
        code = str(row.get("code") or "")
        if market not in {"SH", "SZ", "BJ"} or not code.isdigit():
            return None
        return f"CN.{market}.{code}"

    def _map_quote(self, row: dict[str, Any], fetched_at: str) -> dict[str, Any] | None:
        symbol = self._quote_symbol(row)
        if not symbol:
            return None
        _market, code = symbol.split(".")[1], symbol.rsplit(".", 1)[-1]
        close = _round(row.get("close"), 4)
        prev_close = _round(row.get("pre_close"), 4)
        change = None
        change_pct = None
        if close is not None and prev_close is not None:
            change = round(close - prev_close, 4)
            change_pct = round((close / prev_close - 1.0) * 100.0, 4) if prev_close > 0 else None
        high = _round(row.get("high"), 4)
        low = _round(row.get("low"), 4)
        amplitude = None
        if prev_close is not None and prev_close > 0 and high is not None and low is not None:
            amplitude = round((high - low) / prev_close * 100.0, 4)
        name = self._name(symbol)
        # Only map fields that exist in the upstream snapshot.  Optional
        # fields such as 52-week range / PE keep their local enrichment when
        # the UI overlays this live quote on top of the local quote object.
        return {
            "symbol": symbol,
            "code": code,
            "market": symbol.split(".")[1],
            "name": name or code,
            "price": close,
            "change": change,
            "changePct": change_pct,
            "open": _round(row.get("open"), 4),
            "high": high,
            "low": low,
            "prevClose": prev_close,
            "volume": _round(row.get("vol"), 2),
            "amount": _round(row.get("amount"), 2),
            "turnoverPct": _round(row.get("turnover"), 4),
            "amplitudePct": amplitude,
            "live": True,
            "source": "tdx-upstream",
            "transport": "tdx-tcp",
            "fetchedAt": fetched_at,
        }

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def quotes(self, symbols: list[str]) -> dict[str, Any]:
        clean = self._clean_symbols(symbols)
        fetched_at = datetime.now().isoformat(timespec="seconds")
        if not clean:
            return {"items": [], "missing": [], "fetchedAt": fetched_at}

        pairs = []
        for symbol in clean:
            market, code = self._validate_symbol(symbol)
            pairs.append((self._market_enum(market), code))
        rows = self._call(lambda client: client.stock_quotes(pairs)) or []
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for row in rows:
            item = self._map_quote(row, fetched_at)
            if item is not None and item["symbol"] not in seen:
                seen.add(item["symbol"])
                items.append(item)
        # Preserve request order so a watchlist doesn't reorder on refresh.
        by_symbol = {item["symbol"]: item for item in items}
        ordered = [by_symbol[symbol] for symbol in clean if symbol in by_symbol]
        missing = [symbol for symbol in clean if symbol not in by_symbol]
        return {
            "items": ordered,
            "missing": missing,
            "fetchedAt": fetched_at,
            "source": "tdx-upstream",
        }

    def quote(self, symbol: str) -> dict[str, Any]:
        self._validate_symbol(symbol)
        result = self.quotes([symbol])
        if not result["items"]:
            raise LookupError(f"上游未返回 {symbol} 的实时行情")
        return result["items"][0]

    def ohlcv(self, symbol: str, interval: str = "1D", limit: int | None = None) -> dict[str, Any]:
        market, code = self._validate_symbol(symbol)
        interval = str(interval or "1D")
        if interval not in _LIVE_INTERVALS:
            raise ValueError(f"不支持的周期: {interval}")
        if limit is not None:
            try:
                limit = int(limit)
            except (TypeError, ValueError) as exc:
                raise ValueError("limit 必须是整数") from exc
            if limit < 1 or limit > 2000:
                raise ValueError("limit 必须在 1..2000 范围内")
        market_enum = self._market_enum(market)
        name = self._name(symbol)

        from opentdx.const import PERIOD

        if interval == "intraday":
            daily = self._call(
                lambda client: client.stock_kline(market_enum, code, PERIOD.DAILY, count=2)
            ) or []
            ticks = self._call(lambda client: client.stock_tick_chart(market_enum, code)) or []
            if not ticks:
                raise LookupError(f"上游暂无 {symbol} 的实时分时")
            latest_day = None
            prev_close = None
            if daily:
                dt0 = daily[-1].get("datetime")
                if isinstance(dt0, datetime):
                    latest_day = dt0.date()
                elif isinstance(dt0, date):
                    latest_day = dt0
                if len(daily) >= 2:
                    prev_close = _round(daily[-2].get("close"), 4)
            if latest_day is None:
                latest_day = datetime.now().date()

            bars: list[dict[str, Any]] = []
            for row in ticks:
                tm = row.get("time")
                if isinstance(tm, datetime):
                    tm = tm.time()
                if isinstance(tm, time):
                    stamp = datetime.combine(latest_day, tm)
                else:
                    # Be tolerant of a simple HH:MM[:SS] string.
                    try:
                        hh, mm, *rest = str(tm).split(":")
                        stamp = datetime.combine(
                            latest_day, time(int(hh), int(mm), int(rest[0]) if rest else 0)
                        )
                    except Exception:
                        continue
                price = _round(row.get("price"), 4)
                if price is None:
                    continue
                volume = _num(row.get("vol"))
                bars.append(
                    {
                        "time": _wall_clock_epoch(stamp),
                        "wallTime": stamp.strftime("%Y-%m-%d %H:%M"),
                        "open": price,
                        "high": price,
                        "low": price,
                        "close": price,
                        "volume": None if volume is None else round(volume * 100.0, 0),
                        "amount": None,
                        "average": _round(row.get("avg"), 4),
                    }
                )
            if limit is not None:
                bars = bars[-limit:]
            if not bars:
                raise LookupError(f"上游未返回 {symbol} 的有效分时点")
            meta = {
                "symbol": symbol,
                "name": name,
                "interval": interval,
                "intervalLabel": _INTERVAL_LABELS[interval],
                "barCount": len(bars),
                "returnedBars": len(bars),
                "source": "tdx-upstream",
                "sourceTable": "tdx:tick-chart",
                "adjustType": "none",
                "adjustLabel": "未复权",
                "quality": "LIVE",
                "startDate": bars[0]["wallTime"],
                "endDate": bars[-1]["wallTime"],
                "volumeUnit": "股",
                "tradeDate": latest_day.isoformat(),
                "prevClose": prev_close,
                "averageMethod": "上游累计均价（avg）",
                "note": (
                    "TDX 上游 TCP 实时分时（未收盘数据）。1 分钟点来自 stock_tick_chart；"
                    "价格为最新成交价，均价为上游累计均价；成交量由手换算为股；未复权。"
                ),
            }
            return {"symbol": symbol, "name": name, "interval": interval, "bars": bars, "meta": meta}

        if interval == "1h":
            # The vendor's MIN_60 in-progress bar can carry an end-session
            # timestamp (observed 13:00 at 10:5x).  Build 1h bars from the
            # already reliable 30m series instead, anchored to the same
            # 09:30 / 10:30 / 13:00 / 14:00 buckets as the local warehouse.
            count_30 = (limit if limit is not None else 800) * 2
            rows = self._call(
                lambda client: client.stock_kline(
                    market_enum, code, PERIOD.MIN_30, count=min(4000, count_30 + 2)
                )
            ) or []
        else:
            period = getattr(PERIOD, _LIVE_PERIOD_NAMES[interval])
            count = limit if limit is not None else 800
            rows = self._call(
                lambda client: client.stock_kline(market_enum, code, period, count=count)
            ) or []
        if not rows:
            raise LookupError(f"上游暂无 {symbol} 的 {_INTERVAL_LABELS[interval]} 数据")
        is_minute = interval not in {"1D", "1W", "1M"}
        bars = []
        for row in rows:
            stamp = row.get("datetime")
            if isinstance(stamp, str):
                try:
                    stamp = datetime.fromisoformat(stamp)
                except ValueError:
                    continue
            if not isinstance(stamp, (datetime, date)):
                continue
            if is_minute:
                # Upstream minute K-lines are labelled by the period end
                # (e.g. the 10:45-10:50 bar arrives as 10:50).  The local
                # warehouse labels the same bar by its first minute.  Shift
                # to the start so live and local axes agree.
                #
                # During the lunch break TDX temporarily labels the last
                # morning bar as 13:00 (seen at 12:1x; completed sessions
                # never contain a 13:00 minute bar).  If shifted naively this
                # would draw a future 12:55 bar.  Restore its actual 11:30
                # end label before applying the normal interval shift.
                if stamp.hour == 13 and stamp.minute == 0:
                    stamp = stamp.replace(hour=11, minute=30)
                stamp = stamp - timedelta(minutes=30 if interval == "1h" else _MINUTE_STEP[interval])
            bar: dict[str, Any] = {
                "time": _wall_clock_epoch(stamp) if is_minute else stamp.strftime("%Y-%m-%d"),
                "open": _round(row.get("open"), 4),
                "high": _round(row.get("high"), 4),
                "low": _round(row.get("low"), 4),
                "close": _round(row.get("close"), 4),
                "volume": _round(row.get("vol"), 2),
                "amount": _round(row.get("amount"), 2),
            }
            if is_minute:
                bar["wallTime"] = stamp.strftime("%Y-%m-%d %H:%M")
            bars.append(bar)
        if interval == "1h":
            by_day: dict[str, list[dict[str, Any]]] = {}
            for bar in bars:
                by_day.setdefault(bar["wallTime"][:10], []).append(bar)
            merged: list[dict[str, Any]] = []
            for day in sorted(by_day):
                session = sorted(by_day[day], key=lambda item: item["time"])
                for offset in range(0, len(session), 2):
                    pair = session[offset:offset + 2]
                    if not pair:
                        continue
                    highs = [item["high"] for item in pair if item["high"] is not None]
                    lows = [item["low"] for item in pair if item["low"] is not None]
                    merged.append(
                        {
                            "time": pair[0]["time"],
                            "wallTime": pair[0]["wallTime"],
                            "open": pair[0]["open"],
                            "high": max(highs) if highs else None,
                            "low": min(lows) if lows else None,
                            "close": pair[-1]["close"],
                            "volume": sum((item["volume"] or 0.0) for item in pair),
                            "amount": sum((item["amount"] or 0.0) for item in pair),
                        }
                    )
            bars = merged
        if limit is not None:
            bars = bars[-limit:]
        if not bars:
            raise LookupError(f"上游未返回 {symbol} 的有效 {_INTERVAL_LABELS[interval]} K 线")
        meta = {
            "symbol": symbol,
            "name": name,
            "interval": interval,
            "intervalLabel": _INTERVAL_LABELS[interval],
            "barCount": len(bars),
            "returnedBars": len(bars),
            "source": "tdx-upstream",
            "sourceTable": "tdx:kline",
            "adjustType": "none",
            "adjustLabel": "未复权",
            "quality": "LIVE",
            "startDate": bars[0].get("wallTime") or bars[0]["time"],
            "endDate": bars[-1].get("wallTime") or bars[-1]["time"],
            "volumeUnit": "股",
            "note": (
                f"TDX 上游 TCP 实时 {_INTERVAL_LABELS[interval]}（未复权，盘中最后一段可能未完成）。"
                + (
                    "由上游 30 分钟线按 09:30/10:30/13:00/14:00 起点合并；"
                    if interval == "1h"
                    else "分钟 K 线时间已从上游周期末端标签平移到周期起始；"
                    if is_minute
                    else ""
                )
                + "仅用于实时查看；不是 finalized 的历史快照，不进入因子标签或回测。"
            ),
        }
        if interval == "1D":
            last = bars[-1]["time"]
            prev = bars[-2]["close"] if len(bars) >= 2 else None
            meta.update({"tradeDate": last, "prevClose": prev})
        return {"symbol": symbol, "name": name, "interval": interval, "bars": bars, "meta": meta}

    def status(self) -> dict[str, Any]:
        checked_at = datetime.now().isoformat(timespec="seconds")
        try:
            self._ensure()
            return {
                "available": True,
                "connected": True,
                "source": "tdx-upstream",
                "transport": "tdx-tcp",
                "host": self._host,
                "port": self._port,
                "checkedAt": checked_at,
            }
        except Exception as exc:
            return {
                "available": False,
                "connected": False,
                "source": "tdx-upstream",
                "transport": "tdx-tcp",
                "host": self._host,
                "port": self._port,
                "checkedAt": checked_at,
                "error": _short_error(exc),
            }

    def second_transactions(
        self,
        symbol: str,
        trade_date: str | date,
        page_size: int = 1000,
        max_pages: int = 500,
    ) -> dict[str, Any]:
        """Read one instrument-day of second-precision MAC transactions.

        This backs the explicit on-demand ``tools/ingest_second_ticks.py``
        ingest path, not the UI live overlay.  The old Python client's
        ``stock_transaction`` helper lets the upstream truncate pagination, so
        this method pages the raw ``SymbolTransaction`` (0x122f) response and
        keeps its ``total/start/flag`` metadata.
        """
        market, code = self._validate_symbol(symbol)
        if isinstance(trade_date, str):
            try:
                trade_date = date.fromisoformat(trade_date)
            except ValueError as exc:
                raise ValueError("trade_date 必须是 YYYY-MM-DD") from exc
        if not isinstance(trade_date, date):
            raise ValueError("trade_date 必须是日期")
        try:
            page_size = int(page_size)
            max_pages = int(max_pages)
        except (TypeError, ValueError) as exc:
            raise ValueError("page_size / max_pages 必须是整数") from exc
        if not 1 <= page_size <= 1000:
            raise ValueError("page_size 必须在 1..1000 范围内")
        if not 1 <= max_pages <= 2000:
            raise ValueError("max_pages 必须在 1..2000 范围内")

        from opentdx.parser.mac_quotation.symbol_transaction import SymbolTransaction

        market_enum = self._market_enum(market)
        items: list[dict[str, Any]] = []
        pages = 0
        start = 0
        total: int | None = None
        while pages < max_pages:
            parser = SymbolTransaction(
                market_enum, code, count=page_size, start=start, query_date=trade_date
            )
            result = self._call(lambda client: client.q_client().call(parser))
            if not result:
                break
            got = result.get("transactions") or []
            page_start = int(result.get("start", start))
            total = int(result.get("total", total or 0))
            if page_start != start:
                raise LiveUnavailable(f"上游分页起点不一致: {page_start} != {start}")
            pages += 1
            if not got:
                break
            flag = int(result.get("flag", 0) or 0)
            for offset, tx in enumerate(got):
                tm = tx.get("time")
                if isinstance(tm, time):
                    seconds = tm.hour * 3600 + tm.minute * 60 + tm.second
                elif isinstance(tm, (int, float)):
                    seconds = int(tm)
                else:
                    continue
                if not 0 <= seconds < 86400:
                    continue
                price = _num(tx.get("price"))
                if price is None:
                    continue
                try:
                    price_bits = struct.unpack("<I", struct.pack("<f", price))[0]
                except (OverflowError, struct.error):
                    price_bits = None
                item = {
                    "seq": start + offset,
                    "time_sec": seconds,
                    "price": price,
                    "vol": int(tx.get("vol", 0) or 0),
                    "trade_count": int(tx.get("trade_count", 0) or 0),
                    "bs_flag": int(tx.get("bs_flag", 0) or 0),
                    "flag": flag,
                }
                if price_bits is not None:
                    item["price_bits"] = price_bits
                items.append(item)
            start += len(got)
            if total and start >= total:
                break
        return {
            "symbol": symbol,
            "tradeDate": trade_date.isoformat(),
            "items": items,
            "total": total if total is not None else len(items),
            "received": len(items),
            "pages": pages,
            "complete": total is not None and len(items) >= total,
            "fetchedAt": datetime.now().isoformat(timespec="seconds"),
        }
