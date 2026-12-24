from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date, datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = APP_DIR.parent
WORKER_DIR = APP_DIR / "worker"
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from data_service import DataService  # noqa: E402
from ingest_service import (  # noqa: E402
    IngestError,
    IngestService,
    TdxSource,
    build_minute_rows,
    is_stock_code,
)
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


class _FakeClient:
    """Implements the tiny slice of opentdx.TdxClient used by TdxSource."""

    def __init__(self):
        self.q = _FakeQ()
        self.fail_quotes = False
        self.fail_symbol: str | None = None
        self.calls = {"kline": 0, "tick": 0, "quotes": 0}

    def q_client(self):
        return self.q

    def stock_list(self, market, start=0, count=0):
        name = getattr(market, "name", str(market))
        if name == "SH":
            return [
                {"code": "600000", "name": "浦发银行", "decimal_point": 2},
                {"code": "589870", "name": "科创基金", "decimal_point": 3},
                {"code": "000001", "name": "上证指数", "decimal_point": 2},
            ]
        if name == "SZ":
            return [
                {"code": "000001", "name": "平安银行", "decimal_point": 2},
                {"code": "000002", "name": "万科A", "decimal_point": 2},
            ]
        return []

    def stock_kline(self, market, code, period, count=4, **kwargs):
        self.calls["kline"] += 1
        name = getattr(market, "name", str(market))
        if self.fail_symbol and self.fail_symbol == f"{name}.{code}":
            raise RuntimeError("simulated kline failure")
        return [
            {
                "datetime": "2026-12-23 00:00:00",
                "open": 10.0,
                "high": 10.5,
                "low": 9.9,
                "close": 10.2,
                "vol": 1000000,
                "amount": 10200000.0,
                "float_shares": 100000000,
                "turnover": 1.1,
            },
            {
                "datetime": "2026-12-24 00:00:00",
                "open": 10.2,
                "high": 10.6,
                "low": 10.1,
                "close": 10.5,
                "vol": 1200000,
                "amount": 12500000.0,
                "float_shares": 100000000,
                "turnover": 1.3,
            },
        ]

    def stock_tick_chart(self, market, code, date=None, **kwargs):
        self.calls["tick"] += 1
        points = []
        for index in range(240):
            if index < 120:
                hour, minute = 9 + (30 + index) // 60, (30 + index) % 60
            else:
                hour, minute = 13 + (index - 120) // 60, (index - 120) % 60
            points.append(
                {
                    "time": f"{hour:02d}:{minute:02d}:00",
                    "price": 10.5,
                    "avg": 10.4,
                    "vol": 5000,
                }
            )
        return points

    def stock_quotes(self, pairs):
        self.calls["quotes"] += 1
        if self.fail_quotes:
            raise RuntimeError("simulated quotes failure")
        assert len(pairs) <= 80, len(pairs)
        out = []
        for market_enum, code in pairs[:80]:
            out.append(
                {
                    "market": market_enum,
                    "code": code,
                    "close": 10.5,
                    "pre_close": 10.2,
                    "open": 10.2,
                    "high": 10.6,
                    "low": 10.1,
                    "vol": 1200000,
                    "amount": 12500000.0,
                    "turnover": 1.3,
                    "in_vol": 500000,
                    "out_vol": 700000,
                    "rise_speed": "0.10%",
                    "short_turnover": "0.05%",
                    "active": 1234,
                    "vol_rise_speed": "1.5%",
                    "opening_rush": "0.2%",
                    "min2_amount": 100000.0,
                    "open_amount": 12345.0,
                    "server_time": "15:30:01.123",
                    "handicap": {
                        "bid": [{"price": 10.5, "vol": 100}],
                        "ask": [{"price": 10.51, "vol": 200}],
                    },
                }
            )
        return out


class _SubsetSource:
    """Wrap TdxSource to limit the real upstream probe to a few symbols."""

    def __init__(self, inner, keep: set[str]):
        self.inner = inner
        self.keep = keep

    def list_stocks(self):
        return [
            stock
            for stock in self.inner.list_stocks()
            if f"CN.{stock['market']}.{stock['code']}" in self.keep
        ]

    def latest_trade_date(self):
        return self.inner.latest_trade_date()

    def daily_bars(self, *args, **kwargs):
        return self.inner.daily_bars(*args, **kwargs)

    def minute_points(self, *args, **kwargs):
        return self.inner.minute_points(*args, **kwargs)

    def quotes(self, pairs):
        return self.inner.quotes(pairs)

    def close(self):
        self.inner.close()


class EmptyWarehouseTests(unittest.TestCase):
    def test_empty_warehouse_boots_with_typed_empty_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "not_yet_created" / "warehouse"
            data = DataService(root)
            try:
                health = data.health()
                self.assertTrue(root.is_dir())
                self.assertFalse(health["hasHistory"])
                self.assertIsNone(health["asOf"])
                self.assertEqual(health["dailyBars"], 0)
                self.assertEqual(health["minuteRows"], 0)
                self.assertEqual(health["universeCount"], 0)
                self.assertEqual(data.search("600519", 5)["total"], 0)
                self.assertEqual(data.universe(limit=10)["total"], 0)
                self.assertEqual(data.quotes(["CN.SH.600519"])["items"], [])
                with self.assertRaises(LookupError):
                    data.quote("CN.SH.600519")
                with self.assertRaises(LookupError):
                    data.ohlcv("CN.SH.600519", "1D")
            finally:
                data.close()

    def test_worker_subprocess_boots_on_empty_warehouse(self):
        with tempfile.TemporaryDirectory() as tmp:
            warehouse = Path(tmp) / "empty_warehouse"
            cache = Path(tmp) / "cache" / "factor-cache"
            env = os.environ.copy()
            env.update(
                {
                    "PYTHONIOENCODING": "utf-8",
                    "PYTHONUTF8": "1",
                    "PYTHONUNBUFFERED": "1",
                    "TDXVIEW_WAREHOUSE_ROOT": str(warehouse),
                    "TDXVIEW_CACHE_DIR": str(cache),
                }
            )
            requests = [
                {"id": 1, "method": "ping", "params": {}},
                {"id": 2, "method": "health", "params": {}},
                {"id": 3, "method": "ingest_status", "params": {}},
                {"id": 4, "method": "factor_catalog", "params": {}},
                {"id": 5, "method": "search", "params": {"query": "600519"}},
                {"id": 6, "method": "universe", "params": {"limit": 5}},
                {"id": 7, "method": "backfill_status", "params": {}},
            ]
            payload = "\n".join(json.dumps(item, ensure_ascii=False) for item in requests) + "\n"
            proc = subprocess.run(
                [sys.executable, str(WORKER_DIR / "tdxview_worker.py")],
                input=payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                timeout=90,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr[-1000:])
            lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
            self.assertEqual(len(lines), len(requests))
            self.assertTrue(all(item["ok"] for item in lines), proc.stdout[-1000:])
            health = lines[1]["result"]
            self.assertFalse(health["hasHistory"])
            self.assertIsNone(health["asOf"])
            status = lines[2]["result"]
            self.assertFalse(status["running"])
            self.assertFalse(status["enabled"])
            self.assertGreater(lines[3]["result"]["factors"] and len(lines[3]["result"]["factors"]), 0)
            self.assertEqual(lines[4]["result"]["total"], 0)
            self.assertEqual(lines[5]["result"]["total"], 0)
            backfill = lines[6]["result"]
            self.assertFalse(backfill["running"])
            self.assertFalse(backfill["hasHistory"])
            self.assertEqual(backfill["progress"]["total"], 0)
            self.assertEqual(backfill["limits"]["minDate"], "2014-01-01")


class IngestServiceTests(unittest.TestCase):
    def _service(self, tmp: str, client: _FakeClient, now: datetime | None = None) -> tuple[DataService, IngestService]:
        data = DataService(Path(tmp) / "warehouse")
        service = IngestService(
            data,
            cache_dir=str(Path(tmp) / "cache" / "factor-cache"),
            source=TdxSource(client_factory=lambda: client),
            now_fn=(lambda: now) if now is not None else (lambda: datetime(2026, 12, 24, 16, 0)),
            auto_start=False,
        )
        return data, service

    def test_collects_one_trading_day_and_refreshes_health(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _FakeClient()
            data, service = self._service(tmp, client)
            try:
                before = data.health()
                self.assertFalse(before["hasHistory"])
                status = service.run_sync("2026-12-24")
                self.assertEqual(status["phase"], "done", status.get("error"))
                self.assertFalse(status["running"])
                counts = status["lastRun"]["counts"]
                self.assertEqual(counts["symbols"], 3)  # funds/indices are filtered out
                self.assertEqual(counts["daily"], 3)
                self.assertEqual(counts["minuteRows"], 720)
                self.assertEqual(counts["quotes"], 3)
                self.assertEqual(counts["quoteMetrics"], 21)
                self.assertEqual(counts["instrumentsAdded"], 3)
                health = data.health()
                self.assertTrue(health["hasHistory"])
                self.assertEqual(health["asOf"], "2026-12-24")
                self.assertEqual(health["dailyBars"], 3)
                self.assertEqual(health["minuteRows"], 720)
                self.assertEqual(health["minuteDays"], 1)
                self.assertEqual(health["universeCount"], 3)
                self.assertEqual(health["universeDate"], "2026-12-24")
                self.assertEqual(health["tradingDays"], 1)

                items = data.universe(sort="turnover_desc", limit=10)["items"]
                self.assertEqual({item["symbol"] for item in items}, {"CN.SH.600000", "CN.SZ.000001", "CN.SZ.000002"})
                self.assertEqual(items[0]["turnoverPct"], 1.3)
                self.assertTrue(all(item["name"] for item in items))
                self.assertEqual(data.search("平安", 5)["items"][0]["symbol"], "CN.SZ.000001")
                quote = data.quote("CN.SZ.000001")
                self.assertEqual(quote["price"], 10.5)
                self.assertEqual(data.ohlcv("CN.SZ.000001", "1D")["bars"][-1]["time"], "2026-12-24")
                self.assertEqual(len(data.ohlcv("CN.SZ.000001", "1m")["bars"]), 240)

                # Every canonical dataset got a file with the expected row count.
                import duckdb

                con = duckdb.connect()
                root = Path(tmp) / "warehouse"
                daily = con.execute(
                    f"SELECT count(*), count(DISTINCT instrument_id), min(pre_close), max(close) FROM read_parquet('{(root / 'md/bar/year=2026/data_runtime_2026-12-24.parquet').as_posix()}')"
                ).fetchone()
                self.assertEqual(daily[0], 3)
                self.assertEqual(daily[1], 3)
                self.assertAlmostEqual(float(daily[2]), 10.2, places=5)
                self.assertAlmostEqual(float(daily[3]), 10.5, places=5)
                bar_columns = [row[0] for row in con.execute(
                    f"DESCRIBE SELECT * FROM read_parquet('{(root / 'md/bar/year=2026/data_runtime_2026-12-24.parquet').as_posix()}')"
                ).fetchall()]
                self.assertEqual(bar_columns, [name for name, _type in WAREHOUSE_COLUMNS["md.bar"]])
                minute_columns = [row[0] for row in con.execute(
                    f"DESCRIBE SELECT * FROM read_parquet('{(root / 'md/intraday_minute/trade_date=2026-12-24/data_runtime.parquet').as_posix()}')"
                ).fetchall()]
                self.assertEqual(
                    minute_columns, [name for name, _type in WAREHOUSE_COLUMNS["md.intraday_minute"]]
                )
                self.assertEqual(len(minute_columns), 16)
                con.close()

                # Idempotent: a second request for the same date is a no-op.
                again = service.run_sync("2026-12-24")
                self.assertEqual(again["phase"], "skipped")
                health = data.health()
                self.assertEqual(health["dailyBars"], 3)
                self.assertEqual(health["minuteRows"], 720)
                self.assertEqual(health["universeCount"], 3)
            finally:
                data.close()

    def test_auto_target_resolves_and_skips_when_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _FakeClient()
            data, service = self._service(tmp, client)
            try:
                status = service.run_sync(None)
                self.assertEqual(status["phase"], "done", status.get("error"))
                self.assertEqual(status["lastRun"]["targetDate"], "2026-12-24")
                self.assertEqual(status["lastRun"]["origin"], "manual")
                again = service.run_sync(None)
                self.assertEqual(again["phase"], "skipped")
                self.assertIn("最新交易日", again["message"])
            finally:
                data.close()

    def test_before_close_is_rejected_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _FakeClient()
            data, service = self._service(tmp, client, now=datetime(2026, 12, 24, 14, 0))
            try:
                status = service.run_sync("2026-12-24")
                self.assertEqual(status["phase"], "error")
                self.assertIn("尚未收盘", status["error"])
                self.assertFalse(status["running"])
                self.assertEqual(data.health()["dailyBars"], 0)
                self.assertFalse(data.health()["hasHistory"])
                self.assertEqual(list((Path(tmp) / "warehouse").rglob("*.parquet")), [])
            finally:
                data.close()

    def test_failed_run_leaves_pending_marker_and_retry_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _FakeClient()
            client.fail_quotes = True
            data, service = self._service(tmp, client)
            try:
                failed = service.run_sync("2026-12-24")
                self.assertEqual(failed["phase"], "error")
                markers = Path(tmp) / "warehouse" / "ops" / "runtime_ingest"
                self.assertTrue((markers / "pending-2026-12-24.json").exists())
                self.assertFalse((markers / "completed-2026-12-24.json").exists())
                self.assertFalse(data.health()["hasHistory"])

                client.fail_quotes = False
                recovered = service.run_sync("2026-12-24")
                self.assertEqual(recovered["phase"], "done", recovered.get("error"))
                self.assertTrue((markers / "completed-2026-12-24.json").exists())
                self.assertFalse((markers / "pending-2026-12-24.json").exists())
                health = data.health()
                self.assertEqual(health["dailyBars"], 3)
                self.assertEqual(health["universeCount"], 3)
            finally:
                data.close()

    def test_configure_persists_enabled_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _FakeClient()
            data, service = self._service(tmp, client)
            try:
                status = service.configure(True)
                self.assertTrue(status["enabled"])
                state_file = Path(tmp) / "cache" / "ingestion" / "state.json"
                self.assertTrue(state_file.exists())
                payload = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertTrue(payload["enabled"])
                self.assertFalse(service.configure(False)["enabled"])
                restarted = IngestService(
                    data,
                    cache_dir=str(Path(tmp) / "cache" / "factor-cache"),
                    source=TdxSource(client_factory=lambda: client),
                    now_fn=lambda: datetime(2026, 12, 24, 16, 0),
                    auto_start=False,
                )
                self.assertFalse(restarted.status()["enabled"])
            finally:
                data.close()

    def test_auto_tick_runs_after_close_only_when_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = _FakeClient()
            data, service = self._service(tmp, client)
            try:
                service._auto_tick()
                self.assertFalse(service.status()["running"])
                self.assertEqual(data.health()["dailyBars"], 0)
                service.configure(True)
                service._auto_tick()
                deadline = time.time() + 15
                while time.time() < deadline:
                    status = service.status()
                    if not status["running"]:
                        break
                    time.sleep(0.05)
                status = service.status()
                self.assertFalse(status["running"])
                self.assertEqual(status["phase"], "done", status.get("error"))
                self.assertEqual(status["lastRun"]["origin"], "auto")
                self.assertEqual(data.health()["asOf"], "2026-12-24")
            finally:
                data.close()

    def test_second_day_becomes_the_only_latest_universe_snapshot(self):
        class TwoDayClient(_FakeClient):
            def stock_kline(self, market, code, period, count=4, **kwargs):
                rows = super().stock_kline(market, code, period, count, **kwargs)
                rows.append(
                    {
                        "datetime": "2026-12-25 00:00:00",
                        "open": 10.5,
                        "high": 10.9,
                        "low": 10.4,
                        "close": 10.8,
                        "vol": 1300000,
                        "amount": 13500000.0,
                        "float_shares": 100000000,
                        "turnover": 1.4,
                    }
                )
                return rows

            def stock_quotes(self, pairs):
                rows = super().stock_quotes(pairs)
                for row in rows:
                    row["close"] = 10.8
                    row["pre_close"] = 10.5
                    row["turnover"] = 1.4
                    row["server_time"] = "15:30:02.000"
                return rows

        with tempfile.TemporaryDirectory() as tmp:
            client = TwoDayClient()
            data = DataService(Path(tmp) / "warehouse")
            service = IngestService(
                data,
                cache_dir=str(Path(tmp) / "cache" / "factor-cache"),
                source=TdxSource(client_factory=lambda: client),
                now_fn=lambda: datetime(2026, 12, 25, 16, 0),
                auto_start=False,
            )
            try:
                first = service.run_sync("2026-12-24")
                self.assertEqual(first["phase"], "done", first.get("error"))
                # 24th is already older than the fake upstream's latest day
                # (25th): plain quotes must NOT be stamped as the 24th.
                self.assertEqual(first["lastRun"]["counts"]["quotes"], 0)
                self.assertFalse(
                    (Path(tmp) / "warehouse/md/quote_snapshot/trade_date=2026-12-24/data_runtime.parquet").exists()
                )
                second = service.run_sync("2026-12-25")
                self.assertEqual(second["phase"], "done", second.get("error"))
                health = data.health()
                self.assertEqual(health["asOf"], "2026-12-25")
                self.assertEqual(health["dailyBars"], 6)
                self.assertEqual(health["dailySymbols"], 3)
                self.assertEqual(health["minuteDays"], 2)
                self.assertEqual(health["tradingDays"], 2)
                # v_quotes/v_turnover hold two dates now; the current-snapshot
                # views must expose only the latest one (no duplicate symbols).
                self.assertEqual(health["universeCount"], 3)
                self.assertEqual(health["universeDate"], "2026-12-25")
                items = data.universe(limit=10)["items"]
                self.assertEqual(len(items), 3)
                self.assertEqual(len({item["symbol"] for item in items}), 3)
                self.assertEqual(data.quote("CN.SZ.000001")["price"], 10.8)
                self.assertEqual(data.search("平安", 5)["total"], 1)
                self.assertEqual(len(data.quotes(["CN.SZ.000001"])["items"]), 1)
            finally:
                data.close()

    def test_ingest_refresh_invalidates_factor_in_memory_caches(self):
        from factor_service import FactorService

        with tempfile.TemporaryDirectory() as tmp:
            client = _FakeClient()
            data = DataService(Path(tmp) / "warehouse")
            factors = FactorService(data, None)
            # Sentinels representing a pre-ingest derived cache.
            factors._samples[300] = {"asOf": "2026-12-18"}
            factors._factor_vectors[("old",)] = None
            factors._label_vectors[(300, 5)] = None
            factors._expr_cache[("old", "1D", "1")] = {"old": True}
            factors._rotation_cache[("old",)] = {"old": True}
            service = IngestService(
                data,
                cache_dir=str(Path(tmp) / "cache" / "factor-cache"),
                source=TdxSource(client_factory=lambda: client),
                now_fn=lambda: datetime(2026, 12, 24, 16, 0),
                auto_start=False,
                on_refresh=factors.invalidate_data_caches,
            )
            try:
                status = service.run_sync("2026-12-24")
                self.assertEqual(status["phase"], "done", status.get("error"))
                self.assertEqual(factors._samples, {})
                self.assertEqual(factors._factor_vectors, {})
                self.assertEqual(factors._label_vectors, {})
                self.assertEqual(factors._expr_cache, {})
                self.assertEqual(factors._rotation_cache, {})
            finally:
                data.close()


class MinuteBuilderTests(unittest.TestCase):
    def test_point_index_and_volume_units(self):
        points = [
            {"minute": datetime.strptime("09:30", "%H:%M").time(), "price": 10.0, "avg": 9.9, "volume": 12},
            {"minute": datetime.strptime("11:29", "%H:%M").time(), "price": 11.0, "avg": 10.5, "volume": 7},
            {"minute": datetime.strptime("13:00", "%H:%M").time(), "price": 12.0, "avg": 10.6, "volume": 3},
            {"minute": datetime.strptime("14:59", "%H:%M").time(), "price": 13.0, "avg": 10.7, "volume": 5},
            {"minute": datetime.strptime("12:00", "%H:%M").time(), "price": 99.0, "avg": 99.0, "volume": 1},
        ]
        rows = build_minute_rows(
            date(2026, 12, 24), "SZ", "000001", points, "b1", datetime(2026, 12, 24, 16, 0)
        )
        self.assertEqual([row["point_index"] for row in rows], [0, 119, 120, 239])
        self.assertEqual(rows[0]["volume"], 12)
        self.assertEqual(rows[0]["volume_multiplier"], 100)
        self.assertNotIn("volume_shares", rows[0])  # not in the shipped physical contract
        self.assertEqual(rows[0]["minute_at"], datetime(2026, 12, 24, 9, 30))
        self.assertEqual(rows[0]["quality"], "PARTIAL")
        self.assertEqual(rows[0]["instrument_id"], "CN.SZ.000001")

    def test_stock_code_filter(self):
        self.assertTrue(is_stock_code("SH", "600519"))
        self.assertTrue(is_stock_code("SH", "688981"))
        self.assertTrue(is_stock_code("SZ", "300750"))
        self.assertTrue(is_stock_code("SZ", "000001"))
        self.assertTrue(is_stock_code("BJ", "920000"))
        self.assertFalse(is_stock_code("SH", "589870"))  # ETF
        self.assertFalse(is_stock_code("SH", "000001"))  # index
        self.assertFalse(is_stock_code("SZ", "159915"))

    def test_full_session_minutes_are_ok(self):
        from datetime import time as clock

        points = []
        for index in range(240):
            if index < 120:
                minute = clock(9 + (30 + index) // 60, (30 + index) % 60)
            else:
                minute = clock(13 + (index - 120) // 60, (index - 120) % 60)
            points.append({"minute": minute, "price": 10.0, "avg": 10.0, "volume": 1})
        rows = build_minute_rows(
            date(2026, 12, 24), "SZ", "000001", points, "b1", datetime(2026, 12, 24, 16, 0)
        )
        self.assertEqual(len(rows), 240)
        self.assertEqual({row["quality"] for row in rows}, {"OK"})
        self.assertEqual(rows[-1]["point_index"], 239)


if __name__ == "__main__":
    unittest.main()
