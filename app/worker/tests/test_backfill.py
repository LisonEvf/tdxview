from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, time as clock_time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2]
WORKER_DIR = APP_DIR / "worker"
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from backfill_service import (  # noqa: E402
    BackfillError,
    BackfillService,
    build_backfill_bar_rows,
    build_derived_quote_rows,
)
from data_service import DataService  # noqa: E402
from factor_service import FactorService  # noqa: E402
from ingest_service import TdxSource  # noqa: E402
from warehouse_schema import WAREHOUSE_COLUMNS  # noqa: E402


class _FakeQ:
    connected = False

    def connect(self):
        self.connected = True
        return True

    def login(self):
        return True

    def disconnect(self):
        self.connected = False


class _BackfillFake:
    """Offline stock_kline / tick_chart fake for backfill tests.

    Trading dates: 2026-12-18 and 2026-12-21..24.  SZ.000001 has a simulated
    ex-dividend on 2026-12-23: raw prev close 10.20 but the QFQ-implied
    pre_close is 10.00 (factor 10/10.2 before the ex date).
    """

    DATES = [
        date(2026, 12, 18),
        date(2026, 12, 21),
        date(2026, 12, 22),
        date(2026, 12, 23),
        date(2026, 12, 24),
    ]
    RAW = {
        "CN.SH.600000": [20.0, 20.5, 21.0, 21.5, 22.0],
        "CN.SZ.000001": [10.0, 10.1, 10.2, 10.5, 10.6],
        "CN.SZ.000002": [8.0, 8.1, 8.2, 8.3, 8.4],
    }
    QFQ_FACTOR_000001 = 10.0 / 10.2  # before/including 2026-12-22

    def __init__(self):
        self.q = _FakeQ()
        self.kline_calls = 0
        self.tick_calls = 0
        self.adjust_seen: set[str] = set()

    def q_client(self):
        return self.q

    def stock_list(self, market, start=0, count=0):
        name = getattr(market, "name", str(market))
        if name == "SH":
            return [
                {"code": "600000", "name": "浦发银行", "decimal_point": 2},
                {"code": "589870", "name": "科创基金", "decimal_point": 3},
            ]
        if name == "SZ":
            return [
                {"code": "000001", "name": "平安银行", "decimal_point": 2},
                {"code": "000002", "name": "万科A", "decimal_point": 2},
            ]
        return []

    def stock_kline(self, market, code, period, count=4, adjust=None, **kwargs):
        self.kline_calls += 1
        name = getattr(market, "name", str(market))
        symbol = f"CN.{name}.{code}"
        if symbol not in self.RAW:
            return []
        adjust_name = getattr(adjust, "name", str(adjust or "NONE")).upper()
        self.adjust_seen.add(adjust_name)
        closes = self.RAW[symbol]
        rows = []
        for index, day in enumerate(self.DATES):
            close = closes[index]
            factor = 1.0
            if (
                adjust_name == "QFQ"
                and symbol == "CN.SZ.000001"
                and day <= date(2026, 12, 22)
            ):
                factor = self.QFQ_FACTOR_000001
            open_ = round(close * 0.995, 4)
            rows.append(
                {
                    "datetime": datetime.combine(day, clock_time(0, 0)),
                    "open": round(open_ * factor, 6),
                    "high": round(close * 1.01 * factor, 6),
                    "low": round(close * 0.99 * factor, 6),
                    "close": round(close * factor, 6),
                    "vol": 1_000_000 + index * 1000,
                    "amount": (1_000_000 + index * 1000) * close,
                    "float_shares": 100_000_000,
                    "turnover": 1.1 + index * 0.1,
                }
            )
        # Upstream returns newest-last in this fake (service sorts anyway).
        return rows[-int(count):] if count else rows

    def stock_tick_chart(self, market, code, date=None, **kwargs):
        self.tick_calls += 1
        points = []
        for index in range(240):
            if index < 120:
                hour, minute = 9 + (30 + index) // 60, (30 + index) % 60
            else:
                hour, minute = 13 + (index - 120) // 60, (index - 120) % 60
            points.append(
                {
                    "time": f"{hour:02d}:{minute:02d}:00",
                    "price": 10.0,
                    "avg": 10.0,
                    "vol": 100,
                }
            )
        return points

    def stock_quotes(self, pairs):
        raise AssertionError("historical backfill must not call latest quotes")


def _wait_until_idle(service: BackfillService, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = service.status()
        if not status["running"]:
            return status
        time.sleep(0.02)
    raise AssertionError("backfill did not finish in time")


class BackfillServiceTests(unittest.TestCase):
    def _service(self, tmp: str, client: _BackfillFake, lock=None, on_refresh=None) -> tuple[DataService, BackfillService]:
        data = DataService(Path(tmp) / "warehouse")
        service = BackfillService(
            data,
            cache_dir=str(Path(tmp) / "cache" / "factor-cache"),
            source=TdxSource(client_factory=lambda: client),
            now_fn=lambda: datetime(2026, 12, 24, 17, 0),
            writer_lock=lock if lock is not None else threading.Lock(),
            on_refresh=on_refresh,
        )
        return data, service

    def test_daily_range_fills_missing_dates_and_derives_latest_quote(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _BackfillFake()
            data, service = self._service(tmp, client)
            try:
                service.start(
                    {"start": "2026-12-21", "end": "2026-12-24", "datasets": ["daily"]}
                )
                status = _wait_until_idle(service)
                self.assertEqual(status["phase"], "done", status.get("error"))
                counts = status["lastRun"]["counts"]
                self.assertEqual(counts["missingDailyDates"], 4)
                self.assertEqual(counts["dailyRows"], 12)
                self.assertEqual(counts["dailySymbols"], 3)
                self.assertEqual(counts["derivedQuoteDate"], "2026-12-24")
                self.assertEqual(counts["derivedQuotes"], 3)
                self.assertEqual(counts["calendarRows"], 12)

                health = data.health()
                self.assertTrue(health["hasHistory"])
                self.assertEqual(health["asOf"], "2026-12-24")
                self.assertEqual(health["dailyBars"], 12)
                self.assertEqual(health["dailySymbols"], 3)
                self.assertEqual(health["tradingDays"], 4)
                self.assertEqual(health["universeCount"], 3)
                self.assertEqual(health["universeDate"], "2026-12-24")
                self.assertEqual(health["minuteRows"], 0)

                # Ex-dividend day pre_close comes from the QFQ-implied value.
                row = data._one(
                    "SELECT pre_close FROM v_bars WHERE instrument_id = 'CN.SZ.000001' "
                    "AND trade_date = DATE '2026-12-23'"
                )
                self.assertAlmostEqual(float(row["pre_close"]), 10.0, places=4)
                normal = data._one(
                    "SELECT pre_close FROM v_bars WHERE instrument_id = 'CN.SZ.000001' "
                    "AND trade_date = DATE '2026-12-21'"
                )
                self.assertAlmostEqual(float(normal["pre_close"]), 10.0, places=4)

                # Only the newest backfilled day gets a derived EOD snapshot.
                quote_dates = {
                    str(item["d"])
                    for item in data._query(
                        "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS d FROM v_quotes"
                    )
                }
                self.assertEqual(quote_dates, {"2026-12-24"})
                provenance = data._one(
                    "SELECT quality, quote_at_basis, source_protocol FROM v_quotes "
                    "WHERE instrument_id = 'CN.SZ.000001'"
                )
                self.assertEqual(provenance["quality"], "DERIVED")
                self.assertEqual(provenance["quote_at_basis"], "DERIVED_EOD")
                self.assertEqual(provenance["source_protocol"], "derived.md.bar")
                quote = data.quote("CN.SZ.000001")
                self.assertEqual(quote["price"], 10.6)
                self.assertEqual(quote["prevClose"], 10.5)
                self.assertEqual(quote["name"], "平安银行")
                self.assertIn("turnoverPct", quote)
                universe = data.universe(sort="change_desc", limit=10)
                self.assertEqual(universe["total"], 3)
                self.assertEqual(universe["items"][0]["tradeDate"], "2026-12-24")

                # Same range again: all dates exist, nothing is overwritten.
                service.start(
                    {"start": "2026-12-21", "end": "2026-12-24", "datasets": ["daily"]}
                )
                again = _wait_until_idle(service)
                self.assertEqual(again["phase"], "skipped")
                self.assertEqual(data.health()["dailyBars"], 12)
                self.assertEqual(data.health()["universeCount"], 3)
            finally:
                data.close()

    def test_range_with_months_validation_and_writer_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _BackfillFake()
            lock = threading.Lock()
            data, service = self._service(tmp, client, lock=lock)
            try:
                with self.assertRaises(ValueError):
                    service.start({"start": "2026-12-24", "end": "2026-12-21"})
                with self.assertRaises(ValueError):
                    service.start({"start": "2026-12-21", "end": "2026-12-24", "datasets": ["tick"]})
                with self.assertRaises(ValueError):
                    service.start({"start": "2010-01-01", "end": "2026-12-24"})
                with self.assertRaises(ValueError):
                    service.start({"start": "2026-12-21", "end": "2027-01-01"})
                with self.assertRaises(ValueError):
                    service.start({"start": "2026-12-21", "end": "2026-12-24", "symbols": ["BAD"]})
                # A held writer lock (runtime ingest in progress) rejects start.
                self.assertTrue(lock.acquire(blocking=False))
                with self.assertRaises(BackfillError):
                    service.start({"start": "2026-12-21", "end": "2026-12-24"})
                lock.release()
                service.start({"start": "2026-12-21", "end": "2026-12-24", "datasets": ["daily"]})
                self.assertEqual(_wait_until_idle(service)["phase"], "done")
                self.assertFalse(lock.locked())
            finally:
                try:
                    lock.release()
                except RuntimeError:
                    pass
                data.close()

    def test_minute_backfill_after_daily_uses_only_missing_minute_days(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _BackfillFake()
            data, service = self._service(tmp, client)
            try:
                service.start({"start": "2026-12-21", "end": "2026-12-24", "datasets": ["daily"]})
                first = _wait_until_idle(service)
                self.assertEqual(first["phase"], "done", first.get("error"))
                self.assertEqual(data.health()["dailyBars"], 12)
                client.tick_calls = 0

                service.start({"start": "2026-12-21", "end": "2026-12-24", "datasets": ["minute"]})
                second = _wait_until_idle(service)
                self.assertEqual(second["phase"], "done", second.get("error"))
                counts = second["lastRun"]["counts"]
                self.assertEqual(counts["missingDailyDates"], 0)
                self.assertEqual(counts["missingMinuteDates"], 4)
                self.assertEqual(counts["minuteRows"], 4 * 3 * 240)
                self.assertEqual(counts["minuteDatesWritten"], 4)
                self.assertEqual(client.tick_calls, 4 * 3)
                self.assertEqual(client.kline_calls > 0, True)

                health = data.health()
                self.assertEqual(health["dailyBars"], 12)  # untouched
                self.assertEqual(health["minuteRows"], 4 * 3 * 240)
                self.assertEqual(health["minuteDays"], 4)
                self.assertEqual(health["asOf"], "2026-12-24")

                import duckdb

                root = Path(tmp) / "warehouse"
                minute_file = root / "md/intraday_minute/trade_date=2026-12-23/data_backfill.parquet"
                self.assertTrue(minute_file.exists())
                con = duckdb.connect()
                n, quality = con.execute(
                    f"SELECT count(*), min(quality) FROM read_parquet('{minute_file.as_posix()}')"
                ).fetchone()
                con.close()
                self.assertEqual(n, 720)
                self.assertEqual(quality, "OK")
                # Minute-only run must not rewrite dailies or duplicate the quote.
                self.assertEqual(data.health()["universeCount"], 3)
                self.assertEqual(data.health()["dailyBars"], 12)
            finally:
                data.close()

    def test_combined_daily_minute_run_and_missing_only_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _BackfillFake()
            data, service = self._service(tmp, client)
            try:
                service.start(
                    {
                        "start": "2026-12-21",
                        "end": "2026-12-24",
                        "datasets": ["daily", "minute"],
                    }
                )
                status = _wait_until_idle(service)
                self.assertEqual(status["phase"], "done", status.get("error"))
                counts = status["lastRun"]["counts"]
                self.assertEqual(counts["dailyRows"], 12)
                self.assertEqual(counts["minuteRows"], 4 * 3 * 240)
                health = data.health()
                self.assertEqual(health["dailyBars"], 12)
                self.assertEqual(health["minuteRows"], 2880)
                self.assertEqual(health["minuteDays"], 4)

                # Fill only the last two days into a pre-populated warehouse.
                client2 = _BackfillFake()
                data2, service2 = self._service(tmp + "-b", client2)
                try:
                    service2.start({"start": "2026-12-21", "end": "2026-12-22", "datasets": ["daily"]})
                    self.assertEqual(_wait_until_idle(service2)["phase"], "done")
                    service2.start({"start": "2026-12-21", "end": "2026-12-24", "datasets": ["daily"]})
                    third = _wait_until_idle(service2)
                    self.assertEqual(third["phase"], "done", third.get("error"))
                    # Only 21/22 already existed -> 23/24 fetched (6 rows).
                    self.assertEqual(third["lastRun"]["counts"]["missingDailyDates"], 2)
                    self.assertEqual(third["lastRun"]["counts"]["dailyRows"], 6)
                    self.assertEqual(data2.health()["dailyBars"], 12)
                    self.assertEqual(data2.health()["tradingDays"], 4)
                    # Quote snapshot moved from 22 (derived) to 24 (derived).
                    self.assertEqual(data2.health()["universeDate"], "2026-12-24")
                    ex = data2._one(
                        "SELECT pre_close FROM v_bars WHERE instrument_id = 'CN.SZ.000001' "
                        "AND trade_date = DATE '2026-12-23'"
                    )
                    self.assertAlmostEqual(float(ex["pre_close"]), 10.0, places=4)
                finally:
                    data2.close()
            finally:
                data.close()

    def test_backfill_refresh_invalidates_factor_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _BackfillFake()
            data = DataService(Path(tmp) / "warehouse")
            factors = FactorService(data, None)
            factors._samples[300] = {"asOf": "2026-12-18"}
            factors._factor_vectors[("old",)] = None
            factors._label_vectors[(300, 5)] = None
            factors._expr_cache[("old", "1D", "1")] = {"old": True}
            factors._rotation_cache[("old",)] = {"old": True}
            service = BackfillService(
                data,
                cache_dir=str(Path(tmp) / "cache" / "factor-cache"),
                source=TdxSource(client_factory=lambda: client),
                now_fn=lambda: datetime(2026, 12, 24, 17, 0),
                on_refresh=factors.invalidate_data_caches,
            )
            try:
                service.start({"start": "2026-12-21", "end": "2026-12-24", "datasets": ["daily"]})
                self.assertEqual(_wait_until_idle(service)["phase"], "done")
                self.assertEqual(factors._samples, {})
                self.assertEqual(factors._factor_vectors, {})
                self.assertEqual(factors._label_vectors, {})
                self.assertEqual(factors._expr_cache, {})
                self.assertEqual(factors._rotation_cache, {})
            finally:
                data.close()


class BackfillRowBuilderTests(unittest.TestCase):
    def test_qfq_implied_pre_close_only_on_ex_dividend_day(self):
        symbol = "CN.SZ.000001"
        dates = [date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)]
        raw = [
            {"trade_date": dates[0], "open": 10.0, "high": 10.3, "low": 9.9, "close": 10.2,
             "volume": 1000, "amount": 10200.0, "turnover_pct": 1.0, "float_shares": 100},
            {"trade_date": dates[1], "open": 10.0, "high": 10.6, "low": 9.95, "close": 10.5,
             "volume": 2000, "amount": 21000.0, "turnover_pct": 2.0, "float_shares": 100},
            {"trade_date": dates[2], "open": 10.5, "high": 10.7, "low": 10.4, "close": 10.6,
             "volume": 1200, "amount": 12700.0, "turnover_pct": 1.2, "float_shares": 100},
        ]
        # Uniform factor 10/10.2 before the ex date; 1.0 afterwards.
        factor = 10.0 / 10.2
        qfq = [dict(row) for row in raw]
        qfq[0]["close"] = raw[0]["close"] * factor  # 2026-12-22 QFQ close = 10.0
        # 2026-12-23 QFQ close stays raw 10.5 -> implied pre_close
        # = 10.5 * 10.0 / 10.5 = 10.0 (the correct ex-date pre_close).
        rows = build_backfill_bar_rows(
            symbol,
            raw,
            qfq,
            set(dates),
            "b1",
            datetime(2026, 12, 24, 17, 0),
        )
        by_day = {row["trade_date"]: row for row in rows}
        self.assertEqual(len(rows), 3)
        self.assertAlmostEqual(float(by_day[dates[1]]["pre_close"]), 10.0, places=4)
        self.assertEqual(by_day[dates[1]]["extra"].count("QFQ_IMPLIED"), 1)
        # Normal day: implied would equal previous raw close -> PREV_CLOSE.
        self.assertAlmostEqual(float(by_day[dates[2]]["pre_close"]), 10.5, places=4)
        self.assertIn("PREV_CLOSE", str(by_day[dates[2]]["extra"]))
        # First row has no previous bar.
        self.assertIsNone(by_day[dates[0]]["pre_close"])
        for row in rows:
            self.assertEqual(len(row), len(WAREHOUSE_COLUMNS["md.bar"]))
            self.assertEqual(row["freq"], "1d")

    def test_derived_quote_row_is_explicitly_provenanced(self):
        bar = {
            "instrument_id": "CN.SZ.000001",
            "market_key": "CN.SZ",
            "open": 10.0,
            "high": 10.5,
            "low": 9.8,
            "close": 10.2,
            "pre_close": 10.0,
            "volume": 1000,
            "amount": 10200.0,
            "turnover_pct": 1.2,
            "float_shares": 100,
        }
        rows = build_derived_quote_rows(
            date(2026, 12, 24),
            [bar],
            {"CN.SZ.000001": {"name": "平安银行"}},
            "b1",
            datetime(2026, 12, 24, 17, 0),
        )
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["last_price"], 10.2)
        self.assertAlmostEqual(row["change_pct"], 2.0)
        self.assertEqual(row["quality"], "DERIVED")
        self.assertEqual(row["quote_at_basis"], "DERIVED_EOD")
        self.assertEqual(row["source_protocol"], "derived.md.bar")
        self.assertEqual(row["name"], "平安银行")
        self.assertEqual(len(row), len(WAREHOUSE_COLUMNS["md.quote_snapshot"]))


if __name__ == "__main__":
    unittest.main()
