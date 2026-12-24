"""Historical range backfill for the canonical Parquet warehouse.

The runtime ``IngestService`` only lands the latest completed trading day.
This service fills a user-selected date range from the same TDX upstream:

* ``daily`` — multi-day ``stock_kline`` (unadjusted) plus a QFQ series used to
  derive the ex-dividend ``pre_close`` for the adjustment chain.
* ``minute`` — per-day ``stock_tick_chart(date=...)`` points, stored with the
  same 240-slot / LOT-multiplier contract as runtime minute landing.

Existing dates are never overwritten (the UI calls it "只补缺失").  A
``md.quote_snapshot`` is derived from the latest backfilled daily bar only when
that date is newer than every existing quote snapshot and no real quote exists
for it; it is explicitly marked ``quote_at_basis=DERIVED_EOD`` /
``source_protocol=derived.md.bar``.  Historical simple TDX quotes do not exist,
so the backfill never stamps a latest quote onto an old date.

Only one writer may own the warehouse: the service shares a non-blocking
``writer_lock`` with ``IngestService``, so the post-close scheduler cannot start
while a backfill is running and vice versa.  Like the runtime ingest, this
module performs blocking network calls only after an explicit user request.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import threading
import traceback
import uuid
from datetime import date, datetime, time as clock_time
from pathlib import Path
from typing import Any, Callable

import duckdb
import pandas as pd

from ingest_service import (
    CLOSE_READY,
    TdxSource,
    _ParquetBuilder,
    _as_date,
    _iso,
    _json,
    _short_error,
    _to_float,
    build_minute_rows,
    build_trading_day_rows,
)
from warehouse_schema import WAREHOUSE_COLUMNS

MIN_BACKFILL_DATE = date(2014, 1, 1)
MAX_DAILY_COUNT = 4000
_SYMBOL_RE = re.compile(r"^CN\.(SH|SZ|BJ)\.(\d{6})$")


class BackfillError(RuntimeError):
    """Invalid request or upstream/validation failure during a backfill."""


class _Cancelled(Exception):
    """Internal signal for a user-requested cancellation."""


def _history_count(now_day: date, start: date) -> int:
    """How many daily bars to ask for so the oldest date is covered."""
    days = max(1, (now_day - start).days + 1)
    return min(MAX_DAILY_COUNT, max(60, int(days * 0.80) + 40))


class _DiskStaging:
    """One disk-backed DuckDB table that buffers rows until they are split."""

    def __init__(self, dataset: str, path: Path) -> None:
        self.dataset = dataset
        self.path = path
        self.columns = WAREHOUSE_COLUMNS[dataset]
        self._names = [name for name, _type in self.columns]
        path.parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(str(path))
        self.con.execute("SET memory_limit = '2GB'")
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
        self.con.register("backfill_chunk", frame)
        casts = ", ".join(
            f'CAST("{name}" AS {data_type}) AS "{name}"' for name, data_type in self.columns
        )
        self.con.execute(f"INSERT INTO buffer SELECT {casts} FROM backfill_chunk")
        self.count += len(rows)

    def counts_by_date(self) -> dict[str, int]:
        rows = self.con.execute(
            "SELECT CAST(trade_date AS VARCHAR) AS d, count(*) FROM buffer GROUP BY 1"
        ).fetchall()
        return {str(day): int(count) for day, count in rows}

    def rows_on(self, day: str) -> list[dict[str, Any]]:
        cur = self.con.execute(
            f"SELECT * FROM buffer WHERE trade_date = DATE '{day}'"
        )
        columns = [item[0] for item in cur.description] if cur.description else []
        return [dict(zip(columns, row)) for row in cur.fetchall()]

    def write_date(self, day: str, path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
        sql_path = tmp.as_posix().replace("'", "''")
        try:
            self.con.execute(
                f"COPY (SELECT * FROM buffer WHERE trade_date = DATE '{day}') "
                f"TO '{sql_path}' (FORMAT PARQUET)"
            )
            if not tmp.exists():
                raise BackfillError(f"写入分区失败：{path.name}")
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        os.replace(tmp, path)
        return int(self.con.execute(
            f"SELECT count(*) FROM buffer WHERE trade_date = DATE '{day}'"
        ).fetchone()[0])

    def close(self) -> None:
        try:
            self.con.close()
        except Exception:
            pass


def build_backfill_bar_rows(
    symbol: str,
    raw: list[dict[str, Any]],
    qfq: list[dict[str, Any]],
    missing_dates: set[date],
    batch_id: str,
    observed_at: datetime,
) -> list[dict[str, Any]]:
    """Build canonical daily bar rows for ``missing_dates``.

    ``pre_close`` normally equals the previous raw close.  On ex-dividend days
    the raw previous close is not the right adjustment reference, so an
    implied pre-close is derived from the QFQ series:
    ``raw_close * qfq_prev_close / qfq_close``.  Only a materially different
    value (>0.1%) replaces the raw previous close, avoiding float noise on
    ordinary days.
    """
    market = symbol.split(".")[1]
    qmap = {row["trade_date"]: row for row in qfq}
    rows: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for bar in raw:
        day = bar["trade_date"]
        pre_close: float | None = None
        pre_close_source = None
        if previous is not None:
            raw_previous = previous["close"]
            pre_close = raw_previous
            pre_close_source = "PREV_CLOSE"
            current_qfq = qmap.get(day)
            previous_qfq = qmap.get(previous["trade_date"])
            if (
                current_qfq
                and previous_qfq
                and current_qfq.get("close")
                and previous_qfq.get("close")
                and bar.get("close")
            ):
                implied = bar["close"] * previous_qfq["close"] / current_qfq["close"]
                if implied > 0 and abs(implied - raw_previous) > max(0.005, raw_previous * 0.001):
                    pre_close = round(implied, 6)
                    pre_close_source = "QFQ_IMPLIED"
        if day in missing_dates and bar.get("close") is not None:
            row = {name: None for name, _type in WAREHOUSE_COLUMNS["md.bar"]}
            row.update(
                {
                    "instrument_id": symbol,
                    "market_key": f"CN.{market}",
                    "trade_date": day,
                    "bar_time": datetime.combine(day, clock_time(0, 0)),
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
                    "extra": _json(
                        {
                            "ingest": "tdx-backfill",
                            "batch_id": batch_id,
                            "preCloseSource": pre_close_source,
                        }
                    ),
                    "year": day.year,
                }
            )
            rows.append(row)
        previous = bar
    return rows


def build_derived_quote_rows(
    trade_date: date,
    bars: list[dict[str, Any]],
    stocks_by_symbol: dict[str, dict[str, Any]],
    batch_id: str,
    observed_at: datetime,
) -> list[dict[str, Any]]:
    """Derive a clearly-labelled EOD quote snapshot from backfilled daily bars.

    Only used for the newest backfilled date when no quote snapshot exists for
    it, so the current-universe/ranking views stay consistent after a daily
    backfill.  Provenance is recorded in ``quote_at_basis`` / ``quality``.
    """
    columns = [name for name, _type in WAREHOUSE_COLUMNS["md.quote_snapshot"]]
    rows: list[dict[str, Any]] = []
    ordinal = 0
    for bar in bars:
        symbol = str(bar.get("instrument_id"))
        close = _to_float(bar.get("close"))
        pre_close = _to_float(bar.get("pre_close"))
        if close is None:
            continue
        change = round(close - pre_close, 6) if pre_close is not None else None
        change_pct = (close / pre_close - 1.0) * 100.0 if pre_close else None
        row = {name: None for name in columns}
        row.update(
            {
                "instrument_id": symbol,
                "market_key": bar.get("market_key") or f"CN.{symbol.split('.')[1]}",
                "trade_date": trade_date,
                "quote_at": datetime.combine(trade_date, clock_time(15, 0)),
                "quote_at_basis": "DERIVED_EOD",
                "observed_at": observed_at,
                "source_protocol": "derived.md.bar",
                "batch_id": batch_id,
                "row_ordinal": ordinal,
                "quality": "DERIVED",
                "name": (stocks_by_symbol.get(symbol) or {}).get("name") or None,
                "pre_close": pre_close,
                "open": _to_float(bar.get("open")),
                "high": _to_float(bar.get("high")),
                "low": _to_float(bar.get("low")),
                "last_price": close,
                "change": change,
                "change_pct": change_pct,
                "volume": _to_float(bar.get("volume")),
                "amount": _to_float(bar.get("amount")),
                "turnover_pct": _to_float(bar.get("turnover_pct")),
                "float_shares": _to_float(bar.get("float_shares")),
                "extra": _json(
                    {"ingest": "tdx-backfill", "derivedFrom": "md.bar", "batch_id": batch_id}
                ),
            }
        )
        rows.append(row)
        ordinal += 1
    return rows


def _instrument_rows(
    targets: list[dict[str, Any]],
    existing: set[str],
    trade_date: date,
    observed_at: datetime,
) -> list[dict[str, Any]]:
    """Same canonical ref.instrument shape as runtime landing, missing only."""
    rows: list[dict[str, Any]] = []
    for stock in targets:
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
                "kind_source": "TDX_BACKFILL",
                "kind_confidence": "MEDIUM",
                "name": stock.get("name") or None,
                "name_source_protocol": "quotation.List",
                "name_updated_at": observed_at,
                "currency": "CNY",
                "volume_unit": "LOT",
                "volume_unit_confidence": "HIGH",
                "status": "LISTED",
                "status_evidence": f"历史回补 stock_list {trade_date.isoformat()}",
                "status_updated_at": observed_at,
                "first_seen_at": observed_at,
                "last_seen_at": observed_at,
                "source_protocols": ["quotation.List"],
                "attributes": _json(
                    {"decimal_point": stock.get("decimal_point"), "ingest": "tdx-backfill"}
                ),
                "created_at": observed_at,
                "updated_at": observed_at,
                "notes": f"historical backfill {trade_date.isoformat()}",
                "extra": "{}",
            }
        )
        rows.append(row)
    return rows


class BackfillService:
    """Range backfill job manager with a blocking-free writer lock gate."""

    def __init__(
        self,
        data: Any,
        cache_dir: str | Path | None = None,
        source: Any | None = None,
        source_factory: Callable[[], Any] | None = None,
        now_fn: Callable[[], datetime] | None = None,
        writer_lock: threading.Lock | None = None,
        on_refresh: Callable[[], None] | None = None,
    ) -> None:
        self.data = data
        self.now = now_fn or datetime.now
        self._source = source
        self._source_factory = source_factory or TdxSource
        self._own_source = source is None and source_factory is None
        self._writer_lock = writer_lock if writer_lock is not None else threading.Lock()
        self._on_refresh = on_refresh
        self._lock = threading.RLock()
        self._running = False
        self._cancel = threading.Event()
        self._phase = "idle"
        self._progress: dict[str, Any] = {"done": 0, "total": 0}
        self._message: str | None = None
        self._error: str | None = None
        self._started_at: str | None = None
        self._finished_at: str | None = None
        self._job: dict[str, Any] | None = None
        self._last_run: dict[str, Any] | None = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # status / controls
    # ------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        try:
            health = self.data.health()
        except Exception:
            health = {}
        with self._lock:
            snapshot = {
                "running": self._running,
                "cancelling": self._cancel.is_set() if self._running else False,
                "phase": self._phase,
                "progress": dict(self._progress),
                "message": self._message,
                "error": self._error,
                "startedAt": self._started_at,
                "finishedAt": self._finished_at,
                "job": dict(self._job) if self._job else None,
                "lastRun": dict(self._last_run) if self._last_run else None,
                "limits": {
                    "minDate": MIN_BACKFILL_DATE.isoformat(),
                    "maxDailyCount": MAX_DAILY_COUNT,
                    "afterClose": CLOSE_READY.strftime("%H:%M"),
                },
            }
        snapshot["hasHistory"] = bool(health.get("hasHistory", bool(health.get("dailyBars"))))
        snapshot["asOf"] = health.get("asOf")
        snapshot["dailyBars"] = health.get("dailyBars", 0)
        return snapshot

    def _normalize(self, params: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise ValueError("回补参数必须是对象")
        start = _as_date(params.get("start"))
        end = _as_date(params.get("end"))
        if start is None or end is None:
            raise ValueError("请同时选择回补开始日期和结束日期（YYYY-MM-DD）")
        if start > end:
            raise ValueError("回补开始日期不能晚于结束日期")
        if start < MIN_BACKFILL_DATE:
            raise ValueError(f"回补开始日期不能早于 {MIN_BACKFILL_DATE.isoformat()}")
        now = self.now()
        if end > now.date():
            raise ValueError("回补结束日期不能晚于今天")
        if end == now.date() and now.weekday() < 5 and now.time() < CLOSE_READY:
            raise ValueError(
                f"今日尚未收盘：{CLOSE_READY.strftime('%H:%M')} 之后再回补今天的数据"
            )
        raw_datasets = params.get("datasets") or ["daily"]
        if isinstance(raw_datasets, str):
            raw_datasets = [raw_datasets]
        if not isinstance(raw_datasets, list):
            raise ValueError("datasets 必须是数组")
        datasets: list[str] = []
        for item in raw_datasets:
            name = str(item).lower()
            if name not in {"daily", "minute"}:
                raise ValueError(f"不支持的回补数据类型: {item!r}（可选 daily / minute）")
            if name not in datasets:
                datasets.append(name)
        if not datasets:
            raise ValueError("至少选择一种回补数据类型")
        symbols_param = params.get("symbols")
        symbols: list[str] | None = None
        if symbols_param is not None:
            if not isinstance(symbols_param, list) or not symbols_param:
                raise ValueError("symbols 必须是非空的 CN.SH/SZ/BJ 代码数组")
            clean: list[str] = []
            for item in symbols_param:
                text = str(item).strip().upper()
                if not _SYMBOL_RE.match(text):
                    raise ValueError(f"非法标的代码: {item!r}")
                if text not in clean:
                    clean.append(text)
            if not clean:
                raise ValueError("symbols 为空")
            symbols = clean[:6000]
        return {"start": start.isoformat(), "end": end.isoformat(), "datasets": datasets, "symbols": symbols}

    def start(self, params: dict[str, Any]) -> dict[str, Any]:
        plan = self._normalize(params)
        if not self._writer_lock.acquire(blocking=False):
            raise BackfillError("当前有落库或回补任务正在运行，请等待完成")
        try:
            with self._lock:
                if self._running:
                    raise BackfillError("当前有回补任务正在运行，请等待完成")
                self._running = True
                self._cancel.clear()
                self._phase = "planning"
                self._progress = {"done": 0, "total": 0, "unit": ""}
                self._message = None
                self._error = None
                self._started_at = _iso(self.now())
                self._finished_at = None
                self._job = {
                    "start": plan["start"],
                    "end": plan["end"],
                    "datasets": list(plan["datasets"]),
                    "scope": "selected" if plan["symbols"] is not None else "all",
                    "requestedSymbols": len(plan["symbols"]) if plan["symbols"] is not None else None,
                    "symbols": 0,
                    "tradingDays": None,
                    "missingDaily": None,
                    "missingMinute": None,
                }
            thread = threading.Thread(
                target=self._run, args=(plan,), name="tdxview-backfill", daemon=True
            )
            self._thread = thread
            thread.start()
        except Exception:
            with self._lock:
                self._running = False
            try:
                self._writer_lock.release()
            except RuntimeError:
                pass
            raise
        return self.status()

    def cancel(self) -> dict[str, Any]:
        with self._lock:
            if self._running:
                self._cancel.set()
                if not self._message:
                    self._message = "正在停止回补…"
        return self.status()

    def _source_instance(self) -> Any:
        if self._source is None:
            self._source = self._source_factory()
        return self._source

    # ------------------------------------------------------------------
    # status helpers
    # ------------------------------------------------------------------
    def _set_progress(
        self, phase: str, done: int, total: int, *, unit: str = "", detail: dict[str, Any] | None = None
    ) -> None:
        with self._lock:
            if self._running:
                self._phase = phase
                progress = {"done": int(done), "total": int(total), "unit": unit}
                if detail:
                    progress.update(detail)
                self._progress = progress

    def _update_job(self, **values: Any) -> None:
        with self._lock:
            if self._job is not None:
                self._job.update(values)

    def _finish_run(
        self,
        status: str,
        message: str,
        counts: dict[str, Any],
        *,
        error: str | None = None,
        health: dict[str, Any] | None = None,
    ) -> None:
        finished = self.now()
        with self._lock:
            job = self._job or {}
            run = {
                "status": status,
                "start": job.get("start"),
                "end": job.get("end"),
                "datasets": job.get("datasets") or [],
                "scope": job.get("scope"),
                "symbols": job.get("symbols") or 0,
                "tradingDays": job.get("tradingDays"),
                "missingDaily": job.get("missingDaily"),
                "missingMinute": job.get("missingMinute"),
                "counts": counts,
                "message": message,
                "error": error,
                "startedAt": self._started_at,
                "finishedAt": _iso(finished),
                "asOf": (health or {}).get("asOf"),
            }
            self._phase = status
            self._message = message
            self._error = error
            self._finished_at = _iso(finished)
            self._last_run = run

    # ------------------------------------------------------------------
    # work
    # ------------------------------------------------------------------
    def _run(self, plan: dict[str, Any]) -> None:
        started = self.now()
        observed_at = started.replace(microsecond=0)
        batch_id = f"bf_{started.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        counts: dict[str, Any] = {}
        published = False
        refreshed = False
        temp_dir: Path | None = None
        staging: _DiskStaging | None = None
        try:
            source = self._source_instance()
            start = _as_date(plan["start"])
            end = _as_date(plan["end"])
            assert start is not None and end is not None
            datasets = list(plan["datasets"])
            self._set_progress("planning", 0, 0, unit="")

            count = _history_count(self.now().date(), start)
            benchmark = source.daily_history("SZ", "000001", count, "none")
            bench_dates = sorted(
                {row["trade_date"] for row in benchmark if start <= row["trade_date"] <= end}
            )
            if not bench_dates:
                raise BackfillError(
                    "所选日期范围内上游没有日线（全部休市，或日期早于上游可提供的历史）"
                )
            if benchmark:
                counts["upstreamEarliest"] = min(row["trade_date"] for row in benchmark).isoformat()
            self._update_job(tradingDays=len(bench_dates))
            counts["tradingDays"] = len(bench_dates)

            # ---- targets --------------------------------------------------
            if plan["symbols"] is not None:
                listing = {f"CN.{item['market']}.{item['code']}": item for item in source.list_stocks()}
                targets: list[dict[str, Any]] = []
                for symbol in plan["symbols"]:
                    item = listing.get(symbol)
                    if item is None:
                        _cn, market, code = symbol.split(".")
                        item = {"market": market, "code": code, "name": ""}
                    targets.append(item)
            else:
                targets = source.list_stocks()
            if not targets:
                raise BackfillError("没有可回补的 A 股标的")
            targets_by_symbol = {f"CN.{item['market']}.{item['code']}": item for item in targets}
            self._update_job(symbols=len(targets))

            def local_dates(view: str) -> set[str]:
                rows = self.data._query(
                    f"SELECT DISTINCT CAST(trade_date AS VARCHAR) AS d FROM {view} "
                    "WHERE trade_date >= ? AND trade_date <= ?",
                    [plan["start"], plan["end"]],
                )
                return {str(row["d"]) for row in rows}

            existing_daily = local_dates("v_bars")
            existing_minute = local_dates("v_minutes")
            calendar_rows = self.data._query(
                "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS d FROM v_trading_day "
                "WHERE market_key = 'CN.SH' AND trade_date >= ? AND trade_date <= ?",
                [plan["start"], plan["end"]],
            )
            existing_calendar = {str(row["d"]) for row in calendar_rows}
            missing_daily = (
                [day for day in bench_dates if day.isoformat() not in existing_daily]
                if "daily" in datasets
                else []
            )
            missing_minute = (
                [day for day in bench_dates if day.isoformat() not in existing_minute]
                if "minute" in datasets
                else []
            )
            missing_calendar = [
                day for day in bench_dates if day.isoformat() not in existing_calendar
            ]
            counts.update(
                {
                    "missingDailyDates": len(missing_daily),
                    "missingMinuteDates": len(missing_minute),
                    "missingCalendarDates": len(missing_calendar),
                }
            )
            self._update_job(
                missingDaily=len(missing_daily), missingMinute=len(missing_minute)
            )
            if not missing_daily and not missing_minute and not missing_calendar:
                self._finish_run(
                    "skipped",
                    "所选范围内没有缺失数据（已存在的交易日不覆盖）",
                    counts,
                    health=self.data.health(),
                )
                return

            # ---- daily bars ----------------------------------------------
            if missing_daily:
                temp_dir = Path(tempfile.mkdtemp(prefix="tdxview-backfill-"))
                staging = _DiskStaging("md.bar", temp_dir / "bars.duckdb")
                missing_set = set(missing_daily)
                total_symbols = len(targets)
                done = 0
                daily_rows = 0
                daily_symbols = 0
                daily_errors = 0
                daily_missing_symbols = 0
                self._set_progress("daily", 0, total_symbols, unit="symbol")
                for stock in targets:
                    if self._cancel.is_set():
                        raise _Cancelled()
                    market = stock["market"]
                    code = stock["code"]
                    symbol = f"CN.{market}.{code}"
                    try:
                        raw = source.daily_history(market, code, count, "none")
                        qfq = source.daily_history(market, code, count, "qfq")
                    except Exception as exc:
                        daily_errors += 1
                        if daily_errors <= 3:
                            sys.stderr.write(
                                f"[tdxview-backfill] daily {symbol} failed: {_short_error(exc)}\n"
                            )
                        done += 1
                        continue
                    if not raw:
                        daily_missing_symbols += 1
                        done += 1
                        continue
                    rows = build_backfill_bar_rows(
                        symbol, raw, qfq, missing_set, batch_id, observed_at
                    )
                    if rows:
                        staging.add(rows)
                        daily_rows += len(rows)
                        daily_symbols += 1
                    done += 1
                    if done % 5 == 0 or done == total_symbols:
                        self._set_progress("daily", done, total_symbols, unit="symbol")
                counts.update(
                    {
                        "dailyRows": daily_rows,
                        "dailySymbols": daily_symbols,
                        "dailyErrors": daily_errors,
                        "dailyMissingSymbols": daily_missing_symbols,
                    }
                )
                if daily_rows == 0:
                    raise BackfillError(
                        "日线回补未取得任何数据（上游网络/接口失败，或所选标的在该区间无日线）"
                    )
                by_date = staging.counts_by_date()
                written_dates = sorted(
                    day for day in missing_daily if by_date.get(day.isoformat(), 0) > 0
                )
                counts["dailyDatesWritten"] = len(written_dates)
                counts["dailyDatesEmpty"] = len(missing_daily) - len(written_dates)
                if not written_dates:
                    raise BackfillError("日线回补写入前校验失败：没有带数据的日期")
                self._set_progress("writing", 0, len(written_dates), unit="date")
                for index, day in enumerate(written_dates):
                    if self._cancel.is_set():
                        raise _Cancelled()
                    path = (
                        self.data.warehouse_root
                        / "md"
                        / "bar"
                        / f"year={day.year}"
                        / f"data_backfill_{day.isoformat()}.parquet"
                    )
                    staging.write_date(day.isoformat(), path)
                    published = True
                    self._set_progress("writing", index + 1, len(written_dates), unit="date")

                # Derived EOD quote snapshot for the newest backfilled day, only
                # if it is newer than every real/derived quote snapshot.
                existing_quote_max_row = self.data._one(
                    "SELECT max(trade_date) AS d FROM v_quotes"
                ) or {}
                existing_quote_max = _as_date(existing_quote_max_row.get("d"))
                derived_date = written_dates[-1]
                if existing_quote_max is None or derived_date > existing_quote_max:
                    bars_for_day = staging.rows_on(derived_date.isoformat())
                    quote_rows = build_derived_quote_rows(
                        derived_date, bars_for_day, targets_by_symbol, batch_id, observed_at
                    )
                    if quote_rows:
                        quote_path = (
                            self.data.warehouse_root
                            / "md"
                            / "quote_snapshot"
                            / f"trade_date={derived_date.isoformat()}"
                            / "data_backfill.parquet"
                        )
                        builder = _ParquetBuilder("md.quote_snapshot")
                        builder.add(quote_rows)
                        builder.write(quote_path)
                        published = True
                        counts["derivedQuotes"] = len(quote_rows)
                        counts["derivedQuoteDate"] = derived_date.isoformat()
                staging.close()
                staging = None

            # ---- minutes --------------------------------------------------
            if missing_minute:
                minute_rows_total = 0
                minute_dates_written = 0
                minute_errors = 0
                minute_symbols = 0
                total_units = len(missing_minute) * len(targets)
                done_units = 0
                self._set_progress(
                    "minute", 0, total_units, unit="symbol-date",
                    detail={"currentDate": missing_minute[0].isoformat()},
                )
                for day in missing_minute:
                    if self._cancel.is_set():
                        raise _Cancelled()
                    day_iso = day.isoformat()
                    builder = _ParquetBuilder("md.intraday_minute")
                    day_rows = 0
                    day_symbols = 0
                    day_errors = 0
                    try:
                        for stock in targets:
                            if self._cancel.is_set():
                                raise _Cancelled()
                            market = stock["market"]
                            code = stock["code"]
                            try:
                                points = source.minute_points(day, market, code)
                            except Exception as exc:
                                day_errors += 1
                                if day_errors <= 3:
                                    sys.stderr.write(
                                        f"[tdxview-backfill] minute {day_iso} "
                                        f"CN.{market}.{code} failed: {_short_error(exc)}\n"
                                    )
                                done_units += 1
                                if done_units % 20 == 0:
                                    self._set_progress(
                                        "minute", done_units, total_units, unit="symbol-date",
                                        detail={"currentDate": day_iso},
                                    )
                                continue
                            if points:
                                rows = build_minute_rows(
                                    day, market, code, points, batch_id, observed_at
                                )
                                if rows:
                                    builder.add(rows)
                                    day_rows += len(rows)
                                    day_symbols += 1
                            done_units += 1
                            if done_units % 20 == 0:
                                self._set_progress(
                                    "minute", done_units, total_units, unit="symbol-date",
                                    detail={"currentDate": day_iso},
                                )
                        self._set_progress(
                            "minute", done_units, total_units, unit="symbol-date",
                            detail={"currentDate": day_iso},
                        )
                        if day_rows > 0:
                            minute_path = (
                                self.data.warehouse_root
                                / "md"
                                / "intraday_minute"
                                / f"trade_date={day_iso}"
                                / "data_backfill.parquet"
                            )
                            builder.write(minute_path)
                            published = True
                            minute_rows_total += day_rows
                            minute_dates_written += 1
                            minute_symbols += day_symbols
                        else:
                            builder.close()
                    finally:
                        builder.close()
                    minute_errors += day_errors
                counts.update(
                    {
                        "minuteRows": minute_rows_total,
                        "minuteDatesWritten": minute_dates_written,
                        "minuteSymbols": minute_symbols,
                        "minuteErrors": minute_errors,
                    }
                )
                if missing_minute and minute_rows_total == 0:
                    raise BackfillError("分钟线回补未取得任何数据（上游无分时或接口失败）")

            # ---- calendar + missing instruments ---------------------------
            if missing_calendar:
                calendar_rows_to_write: list[dict[str, Any]] = []
                for day in missing_calendar:
                    calendar_rows_to_write.extend(
                        build_trading_day_rows(day, batch_id, observed_at)
                    )
                calendar_path = (
                    self.data.warehouse_root
                    / "ref"
                    / "trading_day"
                    / f"data_backfill_{started.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.parquet"
                )
                builder = _ParquetBuilder("ref.trading_day")
                builder.add(calendar_rows_to_write)
                builder.write(calendar_path)
                published = True
                counts["calendarRows"] = len(calendar_rows_to_write)

            existing_instrument_rows = self.data._query(
                "SELECT instrument_id FROM v_instruments"
            )
            existing_instruments = {str(row.get("instrument_id")) for row in existing_instrument_rows}
            instrument_rows = _instrument_rows(targets, existing_instruments, started.date(), observed_at)
            if instrument_rows:
                instrument_path = (
                    self.data.warehouse_root
                    / "ref"
                    / "instrument"
                    / "runtime"
                    / f"data_backfill_{started.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.parquet"
                )
                builder = _ParquetBuilder("ref.instrument")
                builder.add(instrument_rows)
                builder.write(instrument_path)
                published = True
                counts["instrumentsAdded"] = len(instrument_rows)

            # ---- refresh + verify ----------------------------------------
            health = self.data.refresh()
            refreshed = True
            if self._on_refresh is not None:
                try:
                    self._on_refresh()
                except Exception:  # pragma: no cover - defensive
                    sys.stderr.write(
                        "[tdxview-backfill] cache invalidation callback failed:\n"
                        + traceback.format_exc()
                    )
            counts["asOf"] = health.get("asOf")
            if published and not health.get("hasHistory"):
                raise BackfillError("回补后刷新视图失败：健康检查仍显示无历史数据")
            self._finish_run(
                "done",
                f"回补完成 {plan['start']} → {plan['end']}：日线 {counts.get('dailyRows', 0)} 行 / "
                f"分钟 {counts.get('minuteRows', 0)} 行 / "
                f"新增标的 {counts.get('instrumentsAdded', 0)}",
                counts,
                health=health,
            )
        except _Cancelled:
            if published and not refreshed:
                try:
                    self.data.refresh()
                    if self._on_refresh is not None:
                        self._on_refresh()
                    refreshed = True
                except Exception:  # pragma: no cover
                    pass
            try:
                health = self.data.health()
            except Exception:
                health = {}
            self._finish_run("cancelled", "回补已停止（已写入的数据保留）", counts, health=health)
        except Exception as exc:
            detail = _short_error(exc)
            sys.stderr.write(
                f"[tdxview-backfill] run failed at {self._phase}: {detail}\n"
            )
            sys.stderr.write(traceback.format_exc())
            sys.stderr.flush()
            if published and not refreshed:
                try:
                    self.data.refresh()
                    if self._on_refresh is not None:
                        self._on_refresh()
                    refreshed = True
                except Exception:  # pragma: no cover
                    pass
            try:
                health = self.data.health()
            except Exception:
                health = {}
            self._finish_run(
                "error", f"回补失败：{detail}", counts, error=detail, health=health
            )
        finally:
            if staging is not None:
                staging.close()
            if temp_dir is not None:
                shutil.rmtree(temp_dir, ignore_errors=True)
            if published and not refreshed:
                try:
                    self.data.refresh()
                    if self._on_refresh is not None:
                        self._on_refresh()
                except Exception:  # pragma: no cover
                    sys.stderr.write(
                        "[tdxview-backfill] post-failure refresh error:\n"
                        + traceback.format_exc()
                    )
            with self._lock:
                self._running = False
                self._progress = {"done": 0, "total": 0, "unit": ""}
            try:
                self._writer_lock.release()
            except RuntimeError:
                pass

    def close(self) -> None:
        source = self._source
        if source is not None and self._own_source:
            try:
                source.close()
            except Exception:
                pass
