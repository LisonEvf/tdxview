"""Runtime post-close collector for the canonical Parquet warehouse.

The historical research path stays read-only; this module is the explicit
writer.  It is designed for *incremental* accumulation: after the market has
closed it asks the TDX upstream for the latest completed trading day and lands
one canonical partition set for that day (daily bars, 1-minute points, quote
snapshot, quote metrics, trading calendar, and any newly seen instruments).

It can never rebuild a multi-year history by itself: a fresh warehouse only
grows one trading day at a time from the first collection.  Use the archived
offline backfill tools for historical depth.

Network access is opt-in (``enabled`` setting persisted under userData) and
runs from a background worker thread.  Writes go through ``_staging``-style
temporary files + ``os.replace``; a pending marker makes an interrupted run
resumable (the same per-date files are simply overwritten on retry).

The public surface is small on purpose:

* ``configure(enabled)`` / ``status()`` / ``run_now(date?)`` / ``run_sync(...)``
* ``start()`` / ``close()`` for the scheduler thread.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time as _time
import traceback
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable

import duckdb
import pandas as pd

from warehouse_schema import WAREHOUSE_COLUMNS

MARKETS = ("SH", "SZ", "BJ")
MARKET_PREFIXES = {
    "SH": ("60", "68"),
    "SZ": ("00", "30"),
    "BJ": ("43", "83", "87", "92"),
}
QUOTE_BATCH = 80
# Landing is only attempted after the close has settled.  TDX daily bars for a
# day can appear before 15:00 while the bar is still incomplete; 15:30 leaves a
# safe margin for the close auction and upstream processing.
CLOSE_READY = time(15, 30)
MIN_COVERAGE = 0.5
PENDING_PREFIX = "pending"
COMPLETED_PREFIX = "completed"
MARKER_DIR = ("ops", "runtime_ingest")


class IngestError(RuntimeError):
    """A runtime ingest attempt failed (upstream, validation or write)."""


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    return str(value)


def _as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text[:10]).date()
        except ValueError:
            return None
    return None


def _as_time(value: Any) -> time | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.time().replace(second=0, microsecond=0)
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    text = str(value).strip()
    parts = text.split(":")
    if len(parts) < 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
        return time(hour, minute)
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("%"):
            text = text[:-1]
        try:
            number = float(text)
        except ValueError:
            return None
    else:
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _to_int(value: Any) -> int | None:
    number = _to_float(value)
    if number is None:
        return None
    return int(round(number))


def _parse_percent(value: Any) -> float | None:
    return _to_float(value)


def _market_name(value: Any) -> str | None:
    if value is None:
        return None
    name = getattr(value, "name", None)
    if isinstance(name, str) and name:
        return name.upper()
    if isinstance(value, int):
        return {0: "SZ", 1: "SH", 2: "BJ"}.get(value)
    text = str(value).strip().upper()
    if "." in text:
        text = text.rsplit(".", 1)[-1]
    return text if text in MARKETS else None


def is_stock_code(market: str, code: str) -> bool:
    code = str(code or "").strip()
    if len(code) != 6 or not code.isdigit():
        return False
    return code[:2] in MARKET_PREFIXES.get(market, ())


def _short_error(exc: BaseException) -> str:
    text = str(exc).strip() or type(exc).__name__
    return text.replace("\r", " ").replace("\n", " ")[:500]


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Upstream adapter
# ---------------------------------------------------------------------------
class TdxSource:
    """Thin adapter over the vendored ``opentdx`` client.

    ``client_factory`` is the test seam: it must return an object exposing the
    same surface as ``opentdx.tdxClient.TdxClient`` (q_client()/stock_list()/
    stock_kline()/stock_tick_chart()/stock_quotes()).
    """

    def __init__(self, client_factory: Callable[[], Any] | None = None) -> None:
        self._client_factory = client_factory
        self._client: Any = None
        self._q: Any = None

    def close(self) -> None:
        q = self._q
        self._q = None
        self._client = None
        if q is not None:
            try:
                q.disconnect()
            except Exception:
                pass

    def _connect(self) -> Any:
        if self._client is not None and getattr(self._q, "connected", True):
            return self._client
        self.close()
        if self._client_factory is not None:
            client = self._client_factory()
        else:
            from opentdx.tdxClient import TdxClient

            client = TdxClient()
        q = client.q_client()
        try:
            q.raise_exception = True
        except Exception:
            pass
        connected = q.connect()
        if connected is False or not bool(getattr(q, "connected", False)):
            raise IngestError("无法连接 TDX 上游行情主机")
        login = q.login()
        if login is False:
            raise IngestError("TDX 上游登录失败")
        self._client = client
        self._q = q
        return client

    def _call(self, fn: Callable[[Any], Any]) -> Any:
        last: BaseException | None = None
        for _attempt in (0, 1):
            try:
                return fn(self._connect())
            except IngestError:
                raise
            except Exception as exc:  # socket / parse / timeout
                last = exc
                self.close()
        raise IngestError(f"TDX 上游请求失败：{_short_error(last) if last else '未知错误'}")

    def list_stocks(self) -> list[dict[str, Any]]:
        from opentdx.const import MARKET

        out: list[dict[str, Any]] = []
        for market in MARKETS:
            rows = self._call(lambda client, m=market: client.stock_list(MARKET[m], 0, 0) or [])
            for row in rows:
                code = str(row.get("code") or "").strip()
                if not is_stock_code(market, code):
                    continue
                out.append(
                    {
                        "market": market,
                        "code": code,
                        "name": str(row.get("name") or "").strip(),
                        "decimal_point": row.get("decimal_point"),
                    }
                )
        return out

    def latest_trade_date(self) -> date:
        from opentdx.const import MARKET, PERIOD

        rows = self._call(
            lambda client: client.stock_kline(MARKET.SZ, "000001", PERIOD.DAILY, count=4) or []
        )
        dates = [_as_date(row.get("datetime")) for row in rows]
        dates = [item for item in dates if item is not None]
        if not dates:
            raise IngestError("上游未返回最新交易日（000001 日线为空）")
        return max(dates)

    def daily_bars(self, trade_date: date, market: str, code: str) -> dict[str, Any] | None:
        from opentdx.const import MARKET, PERIOD

        rows = self._call(
            lambda client: client.stock_kline(MARKET[market], code, PERIOD.DAILY, count=4) or []
        )
        parsed: list[dict[str, Any]] = []
        for row in rows:
            day = _as_date(row.get("datetime"))
            close = _to_float(row.get("close"))
            if day is None or close is None:
                continue
            parsed.append(
                {
                    "trade_date": day,
                    "open": _to_float(row.get("open")),
                    "high": _to_float(row.get("high")),
                    "low": _to_float(row.get("low")),
                    "close": close,
                    "volume": _to_int(row.get("vol")),
                    "amount": _to_float(row.get("amount")),
                    "turnover_pct": _to_float(row.get("turnover")),
                    "float_shares": _to_int(row.get("float_shares")),
                }
            )
        parsed.sort(key=lambda item: item["trade_date"])
        match = next((item for item in parsed if item["trade_date"] == trade_date), None)
        if match is None:
            return None
        previous = [item for item in parsed if item["trade_date"] < trade_date]
        result = dict(match)
        result["pre_close"] = previous[-1]["close"] if previous else None
        return result

    def daily_history(
        self, market: str, code: str, count: int, adjust: str = "none"
    ) -> list[dict[str, Any]]:
        """Fetch a multi-day daily history (oldest first), optionally QFQ.

        Used only by the historical backfill service.  Runtime latest-day
        landing keeps using ``daily_bars`` with a tiny count.
        """
        from opentdx.const import ADJUST, MARKET, PERIOD

        adjust_name = str(adjust or "none").upper()
        if adjust_name not in {"NONE", "QFQ"}:
            raise ValueError(f"不支持的日线复权方式: {adjust!r}")
        adj = ADJUST.QFQ if adjust_name == "QFQ" else ADJUST.NONE
        rows = self._call(
            lambda client: client.stock_kline(
                MARKET[market], code, PERIOD.DAILY, count=int(count), adjust=adj
            )
            or []
        )
        parsed: list[dict[str, Any]] = []
        for row in rows:
            day = _as_date(row.get("datetime"))
            close = _to_float(row.get("close"))
            if day is None or close is None:
                continue
            parsed.append(
                {
                    "trade_date": day,
                    "open": _to_float(row.get("open")),
                    "high": _to_float(row.get("high")),
                    "low": _to_float(row.get("low")),
                    "close": close,
                    "volume": _to_int(row.get("vol")),
                    "amount": _to_float(row.get("amount")),
                    "turnover_pct": _to_float(row.get("turnover")),
                    "float_shares": _to_int(row.get("float_shares")),
                }
            )
        parsed.sort(key=lambda item: item["trade_date"])
        return parsed

    def minute_points(self, trade_date: date, market: str, code: str) -> list[dict[str, Any]]:
        from opentdx.const import MARKET

        ticks = self._call(
            lambda client: client.stock_tick_chart(MARKET[market], code, date=trade_date) or []
        )
        points: list[dict[str, Any]] = []
        for tick in ticks:
            minute = _as_time(tick.get("time"))
            price = _to_float(tick.get("price"))
            if minute is None or price is None:
                continue
            points.append(
                {
                    "minute": minute,
                    "price": price,
                    "avg": _to_float(tick.get("avg")),
                    "volume": _to_int(tick.get("vol")) or 0,
                }
            )
        return points

    def quotes(self, pairs: list[tuple[str, str]]) -> list[dict[str, Any]]:
        from opentdx.const import MARKET

        raw = self._call(
            lambda client: client.stock_quotes([(MARKET[m], code) for m, code in pairs]) or []
        )
        out: list[dict[str, Any]] = []
        for row in raw:
            market = _market_name(row.get("market"))
            code = str(row.get("code") or "").strip()
            if market is None or not code:
                continue
            handicap = row.get("handicap") if isinstance(row.get("handicap"), dict) else {}
            out.append(
                {
                    "market": market,
                    "code": code,
                    "pre_close": _to_float(row.get("pre_close")),
                    "open": _to_float(row.get("open")),
                    "high": _to_float(row.get("high")),
                    "low": _to_float(row.get("low")),
                    "close": _to_float(row.get("close")),
                    "volume": _to_int(row.get("vol")),
                    "amount": _to_float(row.get("amount")),
                    "turnover": _to_float(row.get("turnover")),
                    "in_vol": _to_int(row.get("in_vol")),
                    "out_vol": _to_int(row.get("out_vol")),
                    "rise_speed": _parse_percent(row.get("rise_speed")),
                    "short_turnover": _parse_percent(row.get("short_turnover")),
                    "active": _to_float(row.get("active")),
                    "vol_rise_speed": _parse_percent(row.get("vol_rise_speed")),
                    "opening_rush": _parse_percent(row.get("opening_rush")),
                    "min2_amount": _to_float(row.get("min2_amount")),
                    "open_amount": _to_float(row.get("open_amount")),
                    "server_time": row.get("server_time"),
                    "handicap": handicap,
                }
            )
        return out


# ---------------------------------------------------------------------------
# Parquet writing
# ---------------------------------------------------------------------------
class _ParquetBuilder:
    """Buffered typed table that ends up as one atomic Parquet file."""

    def __init__(self, dataset: str) -> None:
        self.dataset = dataset
        self.columns = WAREHOUSE_COLUMNS[dataset]
        self.con = duckdb.connect()
        self._names = [name for name, _type in self.columns]
        ddl = ", ".join(f'"{name}" {data_type}' for name, data_type in self.columns)
        self.con.execute(f"CREATE TABLE buffer ({ddl})")
        self.count = 0

    def add(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        frame = pd.DataFrame(rows)
        for name in self._names:
            if name not in frame.columns:
                frame[name] = None
        frame = frame[self._names]
        self.con.register("ingest_chunk", frame)
        casts = ", ".join(
            f'CAST("{name}" AS {data_type}) AS "{name}"' for name, data_type in self.columns
        )
        self.con.execute(f"INSERT INTO buffer SELECT {casts} FROM ingest_chunk")
        self.count += len(rows)

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
        sql_path = tmp.as_posix().replace("'", "''")
        try:
            self.con.execute(f"COPY (SELECT * FROM buffer) TO '{sql_path}' (FORMAT PARQUET)")
        finally:
            self.con.close()
        os.replace(tmp, path)

    def close(self) -> None:
        try:
            self.con.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Row builders (pure functions, testable without a warehouse)
# ---------------------------------------------------------------------------
def build_bar_rows(
    trade_date: date,
    bars: dict[str, dict[str, Any]],
    quotes: dict[str, dict[str, Any]],
    batch_id: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for symbol, bar in bars.items():
        market = symbol.split(".")[1]
        quote = quotes.get(symbol) or {}
        pre_close = quote.get("pre_close")
        if pre_close is None:
            pre_close = bar.get("pre_close")
        row = {name: None for name, _type in WAREHOUSE_COLUMNS["md.bar"]}
        row.update(
            {
                "instrument_id": symbol,
                "market_key": f"CN.{market}",
                "trade_date": trade_date,
                "bar_time": datetime.combine(trade_date, time(0, 0)),
                "freq": "1d",
                "adjust_type": "none",
                "open": bar.get("open"),
                "high": bar.get("high"),
                "low": bar.get("low"),
                "close": bar.get("close"),
                "pre_close": pre_close,
                "volume": bar.get("volume"),
                "amount": bar.get("amount"),
                "turnover_pct": bar.get("turnover_pct"),
                "float_shares": bar.get("float_shares"),
                "bar_count": 1,
                "is_complete": True,
                "ohlc_quality": "OHLC",
                "source_protocol": "quotation.K_Line",
                "quality": "OK",
                "extra": _json({"ingest": "tdx-runtime", "batch_id": batch_id}),
                "year": trade_date.year,
            }
        )
        rows.append(row)
    return rows


def _minute_index(minute: time) -> int | None:
    total = minute.hour * 60 + minute.minute
    morning = 9 * 60 + 30
    morning_end = 11 * 60 + 29
    afternoon = 13 * 60
    afternoon_end = 14 * 60 + 59
    if morning <= total <= morning_end:
        return total - morning
    if afternoon <= total <= afternoon_end:
        return 120 + total - afternoon
    return None


def build_minute_rows(
    trade_date: date,
    market: str,
    code: str,
    points: list[dict[str, Any]],
    batch_id: str,
    observed_at: datetime,
) -> list[dict[str, Any]]:
    """Turn tick-chart points into canonical per-minute rows.

    The upstream ``vol`` in a tick-chart point is the *per-minute* turnover in
    lots (verified against the canonical day total), so no differencing is
    needed: canonical volume is stored in LOT with ``volume_multiplier=100``.
    """
    symbol = f"CN.{market}.{code}"
    by_index: dict[int, dict[str, Any]] = {}
    for point in points:
        minute = point.get("minute")
        if not isinstance(minute, time):
            continue
        index = _minute_index(minute)
        if index is None:
            continue
        volume = int(point.get("volume") or 0)
        by_index[index] = {
            "instrument_id": symbol,
            "market_key": f"CN.{market}",
            "trade_date": trade_date,
            "point_index": index,
            "minute_at": datetime.combine(trade_date, time(minute.hour, minute.minute)),
            "time_inferred": False,
            "last_price": point.get("price"),
            "avg_price": point.get("avg"),
            "volume": volume,
            "volume_unit": "LOT",
            "volume_multiplier": 100,
            "amount": None,
            "source_protocol": "quotation.TickChart",
            "batch_id": batch_id,
            "observed_at": observed_at,
            "quality": "PARTIAL",
        }
    rows = [by_index[index] for index in sorted(by_index)]
    # A full session has exactly 240 minute slots; only then mark the day OK.
    if len(rows) == 240:
        for row in rows:
            row["quality"] = "OK"
    return rows


def build_quote_rows(
    trade_date: date,
    stocks: dict[str, dict[str, Any]],
    quotes: dict[str, dict[str, Any]],
    bars: dict[str, dict[str, Any]],
    batch_id: str,
    observed_at: datetime,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    snapshot_columns = [name for name, _type in WAREHOUSE_COLUMNS["md.quote_snapshot"]]
    metric_columns = [name for name, _type in WAREHOUSE_COLUMNS["md.quote_metric"]]
    snapshots: list[dict[str, Any]] = []
    metrics: list[dict[str, Any]] = []
    ordinal = 0
    for symbol, quote in quotes.items():
        market = quote.get("market") or symbol.split(".")[1]
        code = quote.get("code") or symbol.rsplit(".", 1)[-1]
        close = quote.get("close")
        pre_close = quote.get("pre_close")
        change = None
        change_pct = None
        if close is not None and pre_close is not None:
            change = round(close - pre_close, 6)
            change_pct = (close / pre_close - 1.0) * 100.0 if pre_close else None
        server_time = _as_time(quote.get("server_time"))
        if server_time is not None:
            quote_at = datetime.combine(trade_date, server_time)
            basis = "SOURCE"
        else:
            quote_at = observed_at.replace(microsecond=0)
            basis = "FETCHED"
        row = {name: None for name in snapshot_columns}
        row.update(
            {
                "instrument_id": symbol,
                "market_key": f"CN.{market}",
                "trade_date": trade_date,
                "quote_at": quote_at,
                "quote_at_basis": basis,
                "observed_at": observed_at,
                "source_protocol": "quotation.Quotes",
                "batch_id": batch_id,
                "row_ordinal": ordinal,
                "quality": "OK",
                "name": (stocks.get(symbol) or {}).get("name") or None,
                "pre_close": pre_close,
                "open": quote.get("open"),
                "high": quote.get("high"),
                "low": quote.get("low"),
                "last_price": close,
                "change": change,
                "change_pct": change_pct,
                "volume": quote.get("volume"),
                "amount": quote.get("amount"),
                "turnover_pct": quote.get("turnover"),
                "inside_volume": quote.get("in_vol"),
                "outside_volume": quote.get("out_vol"),
                "float_shares": (bars.get(symbol) or {}).get("float_shares"),
                "extra": _json(
                    {
                        "ingest": "tdx-runtime",
                        "rise_speed": quote.get("rise_speed"),
                        "short_turnover": quote.get("short_turnover"),
                        "active": quote.get("active"),
                        "vol_rise_speed": quote.get("vol_rise_speed"),
                        "opening_rush": quote.get("opening_rush"),
                    }
                ),
            }
        )
        handicap = quote.get("handicap") or {}
        bid = handicap.get("bid") if isinstance(handicap.get("bid"), list) else []
        ask = handicap.get("ask") if isinstance(handicap.get("ask"), list) else []
        for level in range(1, 6):
            if level <= len(bid) and isinstance(bid[level - 1], dict):
                row[f"bid{level}_price"] = _to_float(bid[level - 1].get("price"))
                row[f"bid{level}_volume"] = _to_int(bid[level - 1].get("vol"))
            if level <= len(ask) and isinstance(ask[level - 1], dict):
                row[f"ask{level}_price"] = _to_float(ask[level - 1].get("price"))
                row[f"ask{level}_volume"] = _to_int(ask[level - 1].get("vol"))
        snapshots.append(row)
        ordinal += 1

        # The simple quote payload carries the same short-turnover / activity
        # family the canonical quote_metric table stores.  SHORT_TURNOVER is
        # written from `turnover` (the true turnover %) because DataService
        # exposes it as the turnover_pct ranking source.
        metric_specs = [
            ("SHORT_TURNOVER", quote.get("turnover"), "FLOAT", "%"),
            ("ACTIVITY", quote.get("active"), "FLOAT", None),
            ("RISE_SPEED", quote.get("rise_speed"), "FLOAT", "%"),
            ("OPENING_RUSH", quote.get("opening_rush"), "FLOAT", "%"),
            ("VOL_RISE_SPEED", quote.get("vol_rise_speed"), "FLOAT", "%"),
            ("AMOUNT_2M", quote.get("min2_amount"), "FLOAT", None),
            ("OPEN_AMOUNT", quote.get("open_amount"), "FLOAT", None),
        ]
        metric_ordinal = 0
        for code_name, value, value_type, unit in metric_specs:
            if value is None:
                continue
            metric = {name: None for name in metric_columns}
            metric.update(
                {
                    "instrument_id": symbol,
                    "market_key": f"CN.{market}",
                    "trade_date": trade_date,
                    "quote_at": quote_at,
                    "quote_at_basis": basis,
                    "observed_at": observed_at,
                    "source_protocol": "quotation.Quotes",
                    "batch_id": batch_id,
                    "row_ordinal": metric_ordinal,
                    "metric_code": code_name,
                    "is_unknown": False,
                    "value_type": value_type,
                    "value_num": float(value),
                    "unit": unit,
                    "quality": "OK",
                    "extra": "{}",
                }
            )
            metrics.append(metric)
            metric_ordinal += 1
    return snapshots, metrics


def build_trading_day_rows(trade_date: date, batch_id: str, observed_at: datetime) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for market in MARKETS:
        rows.append(
            {
                "market_key": f"CN.{market}",
                "trade_date": trade_date,
                "is_open": True,
                "is_half_day": False,
                "session_count": 2,
                "calendar_source": "RUNTIME_INGEST",
                "source_protocol": "quotation.K_Line",
                "confidence": "MEDIUM",
                "observed_at": observed_at,
                "ingest_run_id": batch_id,
                "extra": "{}",
                "notes": f"运行时落库 {trade_date.isoformat()}：上游存在日线数据，推定开市",
            }
        )
    return rows


def build_instrument_rows(
    stocks: list[dict[str, Any]],
    existing: set[str],
    trade_date: date,
    observed_at: datetime,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for stock in stocks:
        market = stock["market"]
        code = stock["code"]
        symbol = f"CN.{market}.{code}"
        if symbol in existing:
            continue
        row = {name: None for name, _type in WAREHOUSE_COLUMNS["ref.instrument"]}
        row.update(
            {
                "instrument_id": symbol,
                "market_key": f"CN.{market}",
                "code": code,
                "code_raw": code,
                "instrument_kind": "STOCK",
                "kind_source": "RUNTIME_INGEST",
                "kind_confidence": "MEDIUM",
                "name": stock.get("name") or None,
                "name_source_protocol": "quotation.List",
                "name_updated_at": observed_at,
                "currency": "CNY",
                "volume_unit": "LOT",
                "volume_unit_confidence": "HIGH",
                "status": "LISTED",
                "status_evidence": f"运行时落库 stock_list {trade_date.isoformat()}",
                "status_updated_at": observed_at,
                "first_seen_at": observed_at,
                "last_seen_at": observed_at,
                "source_protocols": ["quotation.List"],
                "attributes": _json(
                    {"decimal_point": stock.get("decimal_point"), "ingest": "tdx-runtime"}
                ),
                "created_at": observed_at,
                "updated_at": observed_at,
                "notes": f"runtime ingest {trade_date.isoformat()}",
                "extra": "{}",
            }
        )
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class IngestService:
    """Post-close landing service with a poll-based scheduler thread."""

    def __init__(
        self,
        data: Any,
        cache_dir: str | Path | None = None,
        source: Any | None = None,
        source_factory: Callable[[], Any] | None = None,
        now_fn: Callable[[], datetime] | None = None,
        poll_seconds: int = 30,
        retry_minutes: int = 10,
        max_auto_attempts: int = 3,
        auto_start: bool = True,
        on_refresh: Callable[[], None] | None = None,
        writer_lock: threading.Lock | None = None,
    ) -> None:
        self.data = data
        self.now = now_fn or datetime.now
        self.poll_seconds = max(2, int(poll_seconds))
        self.retry_minutes = max(1, int(retry_minutes))
        self.max_auto_attempts = max(1, int(max_auto_attempts))
        self._source = source
        self._source_factory = source_factory or TdxSource
        self._own_source = source is None and source_factory is None
        self._state_dir: Path | None = None
        if cache_dir is not None:
            self._state_dir = Path(cache_dir).resolve().parent / "ingestion"
        self._state_path = (self._state_dir / "state.json") if self._state_dir else None
        self._markers_dir = self.data.warehouse_root.joinpath(*MARKER_DIR)

        self._lock = threading.RLock()
        self._running = False
        self._phase = "idle"
        self._origin: str | None = None
        self._target_date: date | None = None
        self._progress = {"done": 0, "total": 0}
        self._message: str | None = None
        self._error: str | None = None
        self._started_at: str | None = None
        self._finished_at: str | None = None
        self._last_run: dict[str, Any] | None = None
        self._history: list[dict[str, Any]] = []
        self._enabled = False
        self._auto_attempts: dict[str, dict[str, Any]] = {}
        self._auto_last_attempt_at: str | None = None

        self._load_state()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._scheduler: threading.Thread | None = None
        self._run_thread: threading.Thread | None = None
        self._auto_start = auto_start
        self._on_refresh = on_refresh
        # Shared with BackfillService: only one writer (runtime latest-day
        # ingest or historical backfill) may own the warehouse at a time.
        self._writer_lock = writer_lock if writer_lock is not None else threading.Lock()

    # ------------------------------------------------------------------
    # persistence
    # ------------------------------------------------------------------
    def _load_state(self) -> None:
        path = self._state_path
        if path is None or not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            self._enabled = bool(raw.get("enabled", False))
            last = raw.get("lastRun")
            self._last_run = last if isinstance(last, dict) else None
            history = raw.get("history")
            self._history = [item for item in history if isinstance(item, dict)][:10] if isinstance(history, list) else []
            attempts = raw.get("autoAttempts")
            self._auto_attempts = (
                {str(k): v for k, v in attempts.items() if isinstance(v, dict)}
                if isinstance(attempts, dict)
                else {}
            )
            self._auto_last_attempt_at = raw.get("autoLastAttemptAt")
            if self._last_run:
                self._phase = str(self._last_run.get("status") or "idle")
                self._finished_at = self._last_run.get("finishedAt")
                self._message = self._last_run.get("message")
                self._error = self._last_run.get("error")
        except Exception:
            # A corrupt settings file must not prevent the worker from booting.
            self._enabled = False
            self._last_run = None
            self._history = []

    def _save_state_locked(self) -> None:
        if self._state_path is None:
            return
        payload = {
            "enabled": self._enabled,
            "lastRun": self._last_run,
            "history": self._history[:10],
            "autoAttempts": self._auto_attempts,
            "autoLastAttemptAt": self._auto_last_attempt_at,
        }
        try:
            _atomic_write_json(self._state_path, payload)
        except Exception as exc:  # pragma: no cover - disk failure
            sys.stderr.write(f"[tdxview-ingest] cannot persist state: {_short_error(exc)}\n")

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        if not self._auto_start:
            return
        if self._scheduler is not None and self._scheduler.is_alive():
            return
        self._stop.clear()
        self._scheduler = threading.Thread(
            target=self._scheduler_loop, name="tdxview-ingest-scheduler", daemon=True
        )
        self._scheduler.start()

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._scheduler
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)
        source = self._source
        if source is not None and self._own_source:
            try:
                source.close()
            except Exception:
                pass

    def _scheduler_loop(self) -> None:
        wait = min(4, self.poll_seconds)
        while not self._stop.is_set():
            if self._wake.wait(wait):
                self._wake.clear()
            wait = self.poll_seconds
            if self._stop.is_set():
                break
            try:
                self._auto_tick()
            except Exception:  # pragma: no cover - defensive thread boundary
                sys.stderr.write("[tdxview-ingest] scheduler error:\n" + traceback.format_exc())
                sys.stderr.flush()

    def _auto_tick(self) -> None:
        self._cleanup_old_attempts()
        with self._lock:
            if not self._enabled or self._running:
                return
            now = self.now()
            # Weekday before the close: wait.  Weekends are allowed because the
            # last weekday's data may still be missing (e.g. the app was closed
            # on Friday).  Holidays resolve to "latest <= asOf" and skip.
            if now.weekday() < 5 and now.time() < CLOSE_READY:
                return
            day = now.date().isoformat()
            record = self._auto_attempts.get(day) or {}
            if int(record.get("count") or 0) >= self.max_auto_attempts:
                return
            if self._auto_last_attempt_at:
                try:
                    previous = datetime.fromisoformat(self._auto_last_attempt_at)
                    if now - previous < timedelta(minutes=self.retry_minutes):
                        return
                except ValueError:
                    pass
        if not self._start_run(None, "auto"):
            return

    def _cleanup_old_attempts(self) -> None:
        cutoff = self.now().date() - timedelta(days=7)
        with self._lock:
            stale = [key for key in self._auto_attempts if key < cutoff.isoformat()]
            for key in stale:
                self._auto_attempts.pop(key, None)

    # ------------------------------------------------------------------
    # public controls
    # ------------------------------------------------------------------
    def configure(self, enabled: bool | None = None) -> dict[str, Any]:
        with self._lock:
            if enabled is not None:
                self._enabled = bool(enabled)
                self._save_state_locked()
        if self._enabled:
            self._wake.set()
        return self.status()

    def status(self) -> dict[str, Any]:
        # Read health before taking the ingest lock: refresh() holds the data
        # lock and later takes the ingest lock, so the reverse order could
        # deadlock on a concurrent poll.
        try:
            health = self.data.health()
        except Exception:
            health = {}
        with self._lock:
            source_info = {
                "enabled": self._enabled,
                "running": self._running,
                "phase": self._phase,
                "origin": self._origin,
                "targetDate": self._target_date.isoformat() if self._target_date else None,
                "progress": dict(self._progress),
                "message": self._message,
                "error": self._error,
                "startedAt": self._started_at,
                "finishedAt": self._finished_at,
                "lastRun": dict(self._last_run) if self._last_run else None,
                "history": [dict(item) for item in self._history[:10]],
                "schedule": {
                    "afterClose": CLOSE_READY.strftime("%H:%M"),
                    "pollSeconds": self.poll_seconds,
                    "retryMinutes": self.retry_minutes,
                    "maxAttemptsPerDay": self.max_auto_attempts,
                },
                "statePersisted": self._state_path is not None,
            }
        source_info.update(
            {
                "hasHistory": bool(health.get("hasHistory", bool(health.get("dailyBars")))),
                "asOf": health.get("asOf"),
                "dailyBars": health.get("dailyBars", 0),
                "warehouseRoot": str(self.data.warehouse_root),
            }
        )
        return source_info

    def run_now(self, date_value: Any = None) -> dict[str, Any]:
        target = self._parse_target(date_value)
        if not self._start_run(target, "manual"):
            raise IngestError("已有落库任务在运行，请稍候再试")
        return self.status()

    def run_sync(self, date_value: Any = None, origin: str = "manual") -> dict[str, Any]:
        """Synchronous helper used by tests and offline smoke scripts."""
        target = self._parse_target(date_value)
        if not self._start_run(target, origin):
            raise IngestError("已有落库任务在运行，请稍候再试")
        thread = self._run_thread
        if thread is not None:
            thread.join()
        return self.status()

    @staticmethod
    def _parse_target(value: Any) -> date | None:
        if value in (None, ""):
            return None
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        parsed = _as_date(str(value))
        if parsed is None:
            raise ValueError(f"date 必须是 YYYY-MM-DD，收到 {value!r}")
        return parsed

    # ------------------------------------------------------------------
    # markers
    # ------------------------------------------------------------------
    def _marker_path(self, kind: str, trade_date: date) -> Path:
        return self._markers_dir / f"{kind}-{trade_date.isoformat()}.json"

    def _pending_dates(self) -> list[date]:
        out: list[date] = []
        if not self._markers_dir.is_dir():
            return out
        for path in self._markers_dir.glob(f"{PENDING_PREFIX}-*.json"):
            parsed = _as_date(path.name[len(PENDING_PREFIX) + 1:])
            if parsed is not None:
                out.append(parsed)
        return sorted(out)

    def _is_completed(self, trade_date: date) -> bool:
        if self._marker_path(PENDING_PREFIX, trade_date).exists():
            return False
        if self._marker_path(COMPLETED_PREFIX, trade_date).exists():
            return True
        # A local snapshot that already contains this date (installed by a
        # backfill, not by us) does not need re-ingestion and has no marker.
        try:
            row = self.data._one(
                "SELECT 1 AS present FROM v_bars WHERE trade_date = ? LIMIT 1",
                [trade_date],
            )
        except Exception:
            row = None
        return bool(row)

    def _write_marker(self, kind: str, trade_date: date, payload: dict[str, Any]) -> None:
        try:
            _atomic_write_json(self._marker_path(kind, trade_date), payload)
        except Exception as exc:  # pragma: no cover
            sys.stderr.write(f"[tdxview-ingest] marker write failed: {_short_error(exc)}\n")

    # ------------------------------------------------------------------
    # run orchestration
    # ------------------------------------------------------------------
    def _start_run(self, target: date | None, origin: str) -> bool:
        if not self._writer_lock.acquire(blocking=False):
            return False
        with self._lock:
            if self._running:
                self._writer_lock.release()
                return False
            self._running = True
            self._phase = "probing"
            self._origin = origin
            self._target_date = target
            self._progress = {"done": 0, "total": 0}
            self._message = None
            self._error = None
            self._started_at = _iso(self.now())
            self._finished_at = None
            if origin == "auto":
                now = self.now()
                day = now.date().isoformat()
                record = self._auto_attempts.get(day) or {"count": 0}
                record["count"] = int(record.get("count") or 0) + 1
                record["lastAt"] = _iso(now)
                self._auto_attempts[day] = record
                self._auto_last_attempt_at = _iso(now)
                self._save_state_locked()
        try:
            thread = threading.Thread(
                target=self._run, args=(target, origin), name="tdxview-ingest-run", daemon=True
            )
            self._run_thread = thread
            thread.start()
        except Exception:
            with self._lock:
                self._running = False
            self._writer_lock.release()
            raise
        return True

    def _set_progress(self, phase: str, done: int, total: int) -> None:
        with self._lock:
            if self._running:
                self._phase = phase
                self._progress = {"done": int(done), "total": int(total)}

    def _source_instance(self) -> Any:
        if self._source is None:
            self._source = self._source_factory()
        return self._source

    def _run(self, target: date | None, origin: str) -> None:
        started_at = self.now()
        batch_id = f"rt_{started_at.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        observed_at = started_at.replace(microsecond=0)
        counts: dict[str, Any] = {}
        pending_written = False
        target_for_marker: date | None = None
        try:
            source = self._source_instance()
            self._set_progress("probing", 0, 0)
            latest: date | None = None
            if target is None:
                pending = self._pending_dates()
                health = self.data.health()
                as_of_pending = _as_date(health.get("asOf"))
                if pending:
                    target = pending[-1]
                    # A pending date older than an already-installed snapshot
                    # is obsolete (e.g. the user replaced the warehouse while
                    # a retry marker was left).  Do not re-land and duplicate
                    # rows for a date the current snapshot already passed.
                    if as_of_pending is not None and as_of_pending > target:
                        try:
                            self._marker_path(PENDING_PREFIX, target).unlink(missing_ok=True)
                        except OSError:
                            pass
                        pending = []
                        target = None
                    else:
                        latest = source.latest_trade_date()
                if target is None:
                    latest = source.latest_trade_date()
                    as_of = as_of_pending
                    if as_of is not None and latest <= as_of:
                        self._finish_run(
                            "skipped",
                            origin,
                            message=f"本地已是最新交易日 {latest.isoformat()}",
                            target=None,
                            counts={},
                            health=health,
                        )
                        return
                    target = latest
            else:
                latest = source.latest_trade_date()
            target_for_marker = target
            with self._lock:
                self._target_date = target
            now = self.now()
            if target > now.date():
                raise IngestError("目标交易日不能晚于今天")
            if target == now.date() and now.time() < CLOSE_READY:
                raise IngestError(
                    f"今日尚未收盘：{CLOSE_READY.strftime('%H:%M')} 之后才落库今日数据"
                )
            if self._is_completed(target):
                health = self.data.health()
                self._finish_run(
                    "skipped",
                    origin,
                    message=f"{target.isoformat()} 已有本地数据，无需重复落库",
                    target=target,
                    counts={},
                    health=health,
                )
                return
            if latest is not None and target > latest:
                raise IngestError(
                    f"{target.isoformat()} 不是上游最新已收盘交易日（最新 {latest.isoformat()}）"
                )
            quote_available = latest is not None and target == latest
            # Mark the attempt before any file is replaced: a crash from here
            # on leaves a pending marker that the next run resumes/overwrites.
            self._write_marker(
                PENDING_PREFIX,
                target,
                {"startedAt": _iso(started_at), "origin": origin, "batchId": batch_id},
            )
            pending_written = True

            # ---- universe -------------------------------------------------
            self._set_progress("universe", 0, 0)
            stocks = list(source.list_stocks() or [])
            if not stocks:
                raise IngestError("上游未返回股票列表")
            stocks = [item for item in stocks if is_stock_code(str(item.get("market")), str(item.get("code")))]
            if not stocks:
                raise IngestError("上游股票列表中没有 A 股代码")
            stocks_by_symbol: dict[str, dict[str, Any]] = {}
            for item in stocks:
                stocks_by_symbol[f"CN.{item['market']}.{item['code']}"] = item
            total = len(stocks_by_symbol)
            counts["symbols"] = total

            # ---- daily bars ----------------------------------------------
            bars: dict[str, dict[str, Any]] = {}
            missing_daily = 0
            daily_errors = 0
            for index, (symbol, stock) in enumerate(stocks_by_symbol.items()):
                self._set_progress("daily", index, total)
                try:
                    bar = source.daily_bars(target, stock["market"], stock["code"])
                except Exception as exc:
                    daily_errors += 1
                    if daily_errors <= 3:
                        sys.stderr.write(
                            f"[tdxview-ingest] daily {symbol} failed: {_short_error(exc)}\n"
                        )
                    continue
                if bar is None or bar.get("close") is None:
                    missing_daily += 1
                    continue
                bars[symbol] = bar
            self._set_progress("daily", total, total)
            if not bars:
                raise IngestError(f"上游未返回 {target.isoformat()} 的任何日线")
            if len(bars) < max(1, int(total * MIN_COVERAGE)):
                raise IngestError(
                    f"日线覆盖不足：{len(bars)}/{total}（要求至少 {int(total * MIN_COVERAGE)}）"
                )
            counts.update({"daily": len(bars), "missingDaily": missing_daily, "dailyErrors": daily_errors})

            # ---- minute points -------------------------------------------
            minutes_builder = _ParquetBuilder("md.intraday_minute")
            minute_rows_count = 0
            minute_symbols = 0
            minute_errors = 0
            minute_missing = 0
            valid_symbols = list(bars.keys())
            try:
                for index, symbol in enumerate(valid_symbols):
                    self._set_progress("minutes", index, len(valid_symbols))
                    market, code = symbol.split(".")[1], symbol.rsplit(".", 1)[-1]
                    try:
                        points = source.minute_points(target, market, code)
                    except Exception as exc:
                        minute_errors += 1
                        if minute_errors <= 3:
                            sys.stderr.write(
                                f"[tdxview-ingest] minute {symbol} failed: {_short_error(exc)}\n"
                            )
                        continue
                    if not points:
                        minute_missing += 1
                        continue
                    rows = build_minute_rows(target, market, code, points, batch_id, observed_at)
                    if rows:
                        minutes_builder.add(rows)
                        minute_rows_count += len(rows)
                        minute_symbols += 1
                self._set_progress("minutes", len(valid_symbols), len(valid_symbols))
                counts.update(
                    {
                        "minuteRows": minute_rows_count,
                        "minuteSymbols": minute_symbols,
                        "minuteErrors": minute_errors,
                        "minuteMissing": minute_missing,
                    }
                )

                # ---- quotes ----------------------------------------------
                # Simple TDX quotes only describe the *latest* session.  For a
                # target older than the latest trading day (a pending retry or
                # an explicit historical date) skip the quote snapshot rather
                # than stamping today's prices with the old date.
                quote_map: dict[str, dict[str, Any]] = {}
                if quote_available:
                    shared = list(stocks_by_symbol.items())
                    chunks = [shared[i:i + QUOTE_BATCH] for i in range(0, len(shared), QUOTE_BATCH)]
                    for index, chunk in enumerate(chunks):
                        self._set_progress("quotes", index, len(chunks))
                        pairs = [(stock["market"], stock["code"]) for _symbol, stock in chunk]
                        try:
                            rows = source.quotes(pairs) or []
                        except Exception as exc:
                            sys.stderr.write(
                                f"[tdxview-ingest] quotes chunk {index} failed: {_short_error(exc)}\n"
                            )
                            continue
                        for row in rows:
                            quote_map[f"CN.{row['market']}.{row['code']}"] = row
                    self._set_progress("quotes", len(chunks), len(chunks))
                    if not quote_map:
                        raise IngestError("上游未返回任何收盘报价")
                    counts["quotes"] = len(quote_map)
                else:
                    counts["quotes"] = 0
                    counts["quotesSkipped"] = True

                # ---- build rows and write --------------------------------
                self._set_progress("writing", 0, 0)
                snapshot_rows, metric_rows = build_quote_rows(
                    target, stocks_by_symbol, quote_map, bars, batch_id, observed_at
                )
                bar_rows = build_bar_rows(target, bars, quote_map, batch_id)

                existing_instruments: set[str] = set()
                try:
                    existing_instruments = {
                        str(row.get("instrument_id"))
                        for row in self.data._query("SELECT instrument_id FROM v_instruments")
                    }
                except Exception:
                    existing_instruments = set()
                instrument_rows = build_instrument_rows(
                    stocks, existing_instruments, target, observed_at
                )
                counts["instrumentsAdded"] = len(instrument_rows)
                trading_rows = build_trading_day_rows(target, batch_id, observed_at)

                # Bars: one partition per year (matching the canonical layout).
                bars_path = (
                    self.data.warehouse_root
                    / "md"
                    / "bar"
                    / f"year={target.year}"
                    / f"data_runtime_{target.isoformat()}.parquet"
                )
                bar_builder = _ParquetBuilder("md.bar")
                bar_builder.add(bar_rows)
                bar_builder.write(bars_path)

                # Minutes: per-trade-date directory.
                minute_path = (
                    self.data.warehouse_root
                    / "md"
                    / "intraday_minute"
                    / f"trade_date={target.isoformat()}"
                    / "data_runtime.parquet"
                )
                if minutes_builder.count > 0:
                    minutes_builder.write(minute_path)
                else:
                    minutes_builder.close()

                if snapshot_rows:
                    quote_path = (
                        self.data.warehouse_root
                        / "md"
                        / "quote_snapshot"
                        / f"trade_date={target.isoformat()}"
                        / "data_runtime.parquet"
                    )
                    quote_builder = _ParquetBuilder("md.quote_snapshot")
                    quote_builder.add(snapshot_rows)
                    quote_builder.write(quote_path)

                    metric_path = (
                        self.data.warehouse_root
                        / "md"
                        / "quote_metric"
                        / f"trade_date={target.isoformat()}"
                        / "data_runtime.parquet"
                    )
                    metric_builder = _ParquetBuilder("md.quote_metric")
                    metric_builder.add(metric_rows)
                    if metric_builder.count > 0:
                        metric_builder.write(metric_path)
                    else:
                        metric_builder.close()
                counts["quoteMetrics"] = len(metric_rows)

                trading_path = (
                    self.data.warehouse_root / "ref" / "trading_day" / f"data_runtime_{target.isoformat()}.parquet"
                )
                trading_builder = _ParquetBuilder("ref.trading_day")
                trading_builder.add(trading_rows)
                trading_builder.write(trading_path)

                if instrument_rows:
                    instrument_path = (
                        self.data.warehouse_root
                        / "ref"
                        / "instrument"
                        / "runtime"
                        / f"data_runtime_{target.isoformat()}.parquet"
                    )
                    instrument_builder = _ParquetBuilder("ref.instrument")
                    instrument_builder.add(instrument_rows)
                    instrument_builder.write(instrument_path)

                # ---- refresh + verify ------------------------------------
                health = self.data.refresh()
                if self._on_refresh is not None:
                    try:
                        self._on_refresh()
                    except Exception:  # pragma: no cover - defensive
                        sys.stderr.write(
                            "[tdxview-ingest] cache invalidation callback failed:\n"
                            + traceback.format_exc()
                        )
                if not health.get("hasHistory"):
                    raise IngestError("落库后刷新视图失败：健康检查仍显示无历史数据")
                as_of = health.get("asOf")
                if not as_of or as_of < target.isoformat():
                    raise IngestError(
                        f"落库后校验失败：asOf={as_of!r}，预期不早于 {target.isoformat()}"
                    )
                counts["asOf"] = as_of
                counts["hasHistory"] = True

                self._write_marker(
                    COMPLETED_PREFIX,
                    target,
                    {
                        "finishedAt": _iso(self.now()),
                        "batchId": batch_id,
                        "counts": counts,
                        "asOf": as_of,
                    },
                )
                try:
                    self._marker_path(PENDING_PREFIX, target).unlink(missing_ok=True)
                except OSError:
                    pass
                pending_written = False
                self._finish_run(
                    "done",
                    origin,
                    message=(
                        f"已落库 {target.isoformat()}：日线 {len(bar_rows)} · 分钟 {minute_rows_count} · "
                        f"快照 {len(snapshot_rows)} · 新增标的 {len(instrument_rows)}"
                        + (
                            ""
                            if quote_available
                            else "（该日不是当前最新收盘日：未写收盘快照，避免用今日报价冒充历史）"
                        )
                    ),
                    target=target,
                    counts=counts,
                    health=health,
                )
            finally:
                minutes_builder.close()
        except Exception as exc:
            detail = _short_error(exc)
            sys.stderr.write(
                f"[tdxview-ingest] run failed at {self._phase} target={self._target_date}: {detail}\n"
            )
            sys.stderr.write(traceback.format_exc())
            sys.stderr.flush()
            try:
                health = self.data.health()
            except Exception:
                health = {}
            self._finish_run(
                "error",
                origin,
                message=f"落库失败：{detail}",
                target=target if target_for_marker is None else target_for_marker,
                counts=counts,
                health=health,
                error=detail,
            )
        finally:
            with self._lock:
                self._running = False
                self._progress = {"done": 0, "total": 0}
            try:
                self._writer_lock.release()
            except RuntimeError:
                pass

    def _finish_run(
        self,
        status: str,
        origin: str,
        *,
        message: str,
        target: date | None,
        counts: dict[str, Any],
        health: dict[str, Any],
        error: str | None = None,
    ) -> None:
        finished = self.now()
        run = {
            "status": status,
            "origin": origin,
            "targetDate": target.isoformat() if target else None,
            "startedAt": self._started_at,
            "finishedAt": _iso(finished),
            "counts": counts,
            "message": message,
            "error": error,
            "asOf": health.get("asOf"),
            "dailyBars": health.get("dailyBars"),
            "minuteRows": health.get("minuteRows"),
        }
        with self._lock:
            self._phase = status
            self._message = message
            self._error = error
            self._finished_at = _iso(finished)
            self._last_run = run
            self._history = [run, *self._history][:10]
            self._save_state_locked()
