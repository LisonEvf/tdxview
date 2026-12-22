from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, time, timezone
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2]
WORKER_DIR = APP_DIR / "worker"
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from live_service import LiveService, LiveUnavailable  # noqa: E402
from opentdx.const import MARKET  # noqa: E402


class FakeQ:
    def __init__(self) -> None:
        self.connected = False
        self.ip = None
        self.port = 7709
        self.connect_calls = 0
        self.login_calls = 0
        self.disconnect_calls = 0

    def connect(self) -> "FakeQ":
        self.connect_calls += 1
        self.connected = True
        self.ip = "127.0.0.1"
        return self

    def login(self) -> bool:
        self.login_calls += 1
        return True

    def disconnect(self) -> None:
        self.disconnect_calls += 1
        self.connected = False


class FakeClient:
    def __init__(self, state: "FakeState") -> None:
        self.state = state

    def q_client(self) -> FakeQ:
        return self.state.q

    def stock_quotes(self, pairs):
        self.state.quote_calls.append(list(pairs))
        if self.state.quote_failures:
            self.state.quote_failures -= 1
            raise ConnectionError("simulated dropped TCP link")
        rows = [
            dict(row)
            for row in self.state.quote_rows
            if (row["market"].name, row["code"]) in {(market.name, code) for market, code in pairs}
        ]
        return rows

    def stock_kline(self, market, code, period, count=800, **kwargs):
        self.state.kline_calls.append((market.name, code, period.name, count))
        if period.name == "DAILY":
            return [dict(row) for row in self.state.daily_rows]
        if period.name == "MIN_30":
            return [dict(row) for row in self.state.halfhour_rows]
        return [dict(row) for row in self.state.minute_rows]

    def stock_tick_chart(self, market, code):
        self.state.tick_calls.append((market.name, code))
        return [dict(row) for row in self.state.tick_rows]


class FakeState:
    def __init__(self) -> None:
        self.q = FakeQ()
        self.factory_calls = 0
        self.quote_calls = []
        self.kline_calls = []
        self.tick_calls = []
        self.quote_failures = 0
        self.quote_rows = [
            {
                "market": MARKET.SH,
                "code": "600519",
                "close": 1515.43,
                "pre_close": 1500.93,
                "open": 1500.0,
                "high": 1516.3,
                "low": 1494.0,
                "vol": 1083000,
                "amount": 1628921600.0,
                "turnover": 0.09,
            },
            {
                "market": MARKET.SZ,
                "code": "000001",
                "close": 11.71,
                "pre_close": 11.77,
                "open": 11.76,
                "high": 11.79,
                "low": 11.68,
                "vol": 37967300,
                "amount": 444675200.0,
                "turnover": 0.19,
            },
        ]
        self.daily_rows = [
            {"datetime": datetime(2026, 12, 21), "open": 1517.17, "high": 1526.5, "low": 1492.1, "close": 1500.93, "vol": 2917421, "amount": 4398782464.0},
            {"datetime": datetime(2026, 12, 22), "open": 1500.0, "high": 1516.3, "low": 1494.0, "close": 1515.43, "vol": 1083006, "amount": 1628921600.0},
        ]
        self.minute_rows = [
            {"datetime": datetime(2026, 12, 22, 9, 31), "open": 1500.0, "high": 1503.0, "low": 1499.0, "close": 1502.0, "vol": 1000, "amount": 1502000.0},
            {"datetime": datetime(2026, 12, 22, 9, 32), "open": 1502.0, "high": 1505.0, "low": 1501.0, "close": 1504.0, "vol": 1200, "amount": 1804800.0},
            {"datetime": datetime(2026, 12, 22, 9, 33), "open": 1504.0, "high": 1506.0, "low": 1503.0, "close": 1505.0, "vol": 800, "amount": 1204000.0},
        ]
        self.halfhour_rows = [
            {"datetime": datetime(2026, 12, 22, 10, 0), "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "vol": 100, "amount": 1000.0},
            {"datetime": datetime(2026, 12, 22, 10, 30), "open": 10.5, "high": 12.0, "low": 10.0, "close": 11.5, "vol": 200, "amount": 2000.0},
            {"datetime": datetime(2026, 12, 22, 11, 0), "open": 11.5, "high": 12.5, "low": 11.0, "close": 12.0, "vol": 300, "amount": 3000.0},
            {"datetime": datetime(2026, 12, 22, 11, 30), "open": 12.0, "high": 13.0, "low": 11.5, "close": 12.5, "vol": 400, "amount": 4000.0},
            {"datetime": datetime(2026, 12, 22, 13, 30), "open": 12.5, "high": 13.5, "low": 12.0, "close": 13.0, "vol": 500, "amount": 5000.0},
            {"datetime": datetime(2026, 12, 22, 14, 0), "open": 13.0, "high": 14.0, "low": 12.5, "close": 13.5, "vol": 600, "amount": 6000.0},
            {"datetime": datetime(2026, 12, 22, 14, 30), "open": 13.5, "high": 14.5, "low": 13.0, "close": 14.0, "vol": 700, "amount": 7000.0},
            {"datetime": datetime(2026, 12, 22, 15, 0), "open": 14.0, "high": 15.0, "low": 13.5, "close": 14.5, "vol": 800, "amount": 8000.0},
        ]
        self.tick_rows = [
            {"time": time(9, 30), "price": 1502.44, "avg": 1500.53, "vol": 512},
            {"time": time(9, 31), "price": 1496.84, "avg": 1500.67, "vol": 279},
        ]


class LiveServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = FakeState()

        def make_client() -> FakeClient:
            self.state.factory_calls += 1
            return FakeClient(self.state)

        self.live = LiveService(
            name_lookup=lambda symbol: {"CN.SH.600519": "贵州茅台", "CN.SZ.000001": "平安银行"}.get(symbol),
            client_factory=make_client,
        )

    def tearDown(self) -> None:
        self.live.close()

    def test_live_quote_maps_price_change_volume_and_provenance(self) -> None:
        quote = self.live.quote("CN.SH.600519")
        self.assertEqual(quote["symbol"], "CN.SH.600519")
        self.assertEqual(quote["name"], "贵州茅台")
        self.assertEqual(quote["price"], 1515.43)
        self.assertEqual(quote["prevClose"], 1500.93)
        self.assertAlmostEqual(quote["change"], 14.5, places=4)
        self.assertAlmostEqual(quote["changePct"], 0.9661, places=3)
        self.assertEqual(quote["volume"], 1083000.0)
        self.assertEqual(quote["amount"], 1628921600.0)
        self.assertEqual(quote["turnoverPct"], 0.09)
        self.assertTrue(quote["live"])
        self.assertEqual(quote["source"], "tdx-upstream")
        self.assertEqual(quote["transport"], "tdx-tcp")
        self.assertIn("fetchedAt", quote)
        self.assertEqual(self.state.q.connect_calls, 1)
        self.assertEqual(self.state.q.login_calls, 1)
        self.state.quote_rows.reverse()
        batch = self.live.quotes(["CN.SZ.000001", "CN.SH.600519"])
        self.assertEqual([item["symbol"] for item in batch["items"]], ["CN.SZ.000001", "CN.SH.600519"])
        self.assertEqual(batch["missing"], [])

    def test_live_quotes_reports_missing_and_validates_inputs(self) -> None:
        self.state.quote_rows = self.state.quote_rows[:1]
        batch = self.live.quotes(["CN.SH.600519", "CN.SZ.000001"])
        self.assertEqual(batch["missing"], ["CN.SZ.000001"])
        with self.assertRaises(ValueError):
            self.live.quote("600519")
        with self.assertRaises(ValueError):
            self.live.quotes("CN.SH.600519")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            self.live.ohlcv("CN.SH.600519", "2D")
        with self.assertRaises(ValueError):
            self.live.ohlcv("CN.SH.600519", "1D", 0)

    def test_live_ohlcv_intraday_maps_tick_chart_and_previous_close(self) -> None:
        result = self.live.ohlcv("CN.SH.600519", "intraday")
        self.assertEqual(len(result["bars"]), 2)
        first = result["bars"][0]
        expected_epoch = int(datetime(2026, 12, 22, 9, 30, tzinfo=timezone.utc).timestamp())
        self.assertEqual(first["time"], expected_epoch)
        self.assertEqual(first["wallTime"], "2026-12-22 09:30")
        self.assertEqual(first["close"], 1502.44)
        self.assertEqual(first["average"], 1500.53)
        self.assertEqual(first["volume"], 51200.0)  # upstream tick vol is in lots
        meta = result["meta"]
        self.assertEqual(meta["quality"], "LIVE")
        self.assertEqual(meta["sourceTable"], "tdx:tick-chart")
        self.assertEqual(meta["tradeDate"], "2026-12-22")
        self.assertEqual(meta["prevClose"], 1500.93)
        self.assertEqual(self.state.kline_calls[0][2], "DAILY")
        self.assertEqual(self.state.tick_calls, [("SH", "600519")])
        trimmed = self.live.ohlcv("CN.SH.600519", "intraday", 1)
        self.assertEqual(len(trimmed["bars"]), 1)
        self.assertEqual(trimmed["bars"][0]["wallTime"], "2026-12-22 09:31")

    def test_live_ohlcv_daily_and_minute_periods(self) -> None:
        daily = self.live.ohlcv("CN.SH.600519", "1D")
        self.assertEqual(daily["meta"]["tradeDate"], "2026-12-22")
        self.assertEqual(daily["bars"][-1]["time"], "2026-12-22")
        self.assertEqual(daily["meta"]["prevClose"], 1500.93)
        self.assertEqual(daily["meta"]["quality"], "LIVE")
        self.assertEqual(daily["meta"]["sourceTable"], "tdx:kline")
        minute = self.live.ohlcv("CN.SH.600519", "1m", 2)
        self.assertEqual(len(minute["bars"]), 2)
        self.assertEqual(minute["bars"][-1]["wallTime"], "2026-12-22 09:32")
        self.assertIsInstance(minute["bars"][-1]["time"], int)
        self.assertEqual(minute["bars"][-1]["close"], 1505.0)
        self.assertEqual(self.state.kline_calls[-1][2], "MIN_1")

    def test_live_ohlcv_one_hour_is_aggregated_from_30m_buckets(self) -> None:
        hour = self.live.ohlcv("CN.SH.600519", "1h")
        self.assertEqual(
            [bar["wallTime"] for bar in hour["bars"]],
            ["2026-12-22 09:30", "2026-12-22 10:30", "2026-12-22 13:00", "2026-12-22 14:00"],
        )
        first = hour["bars"][0]
        self.assertEqual(first["open"], 10.0)
        self.assertEqual(first["close"], 11.5)
        self.assertEqual(first["high"], 12.0)
        self.assertEqual(first["low"], 9.0)
        self.assertEqual(first["volume"], 300.0)
        self.assertEqual(first["amount"], 3000.0)
        self.assertEqual(hour["bars"][-1]["close"], 14.5)
        self.assertEqual(self.state.kline_calls[-1][2], "MIN_30")
        self.assertGreaterEqual(self.state.kline_calls[-1][3], 1600)

    def test_live_minute_lunch_placeholder_is_shifted_back_to_morning_close(self) -> None:
        # Upstream temporarily labels the last morning bar 13:00 during lunch
        # (completed sessions never contain a 13:00 minute bar).
        self.state.minute_rows = [
            {
                "datetime": datetime(2026, 12, 22, 13, 0),
                "open": 36.31,
                "high": 36.31,
                "low": 36.31,
                "close": 36.31,
                "vol": 30400,
                "amount": 11038240.0,
            }
        ]
        one = self.live.ohlcv("CN.SH.600519", "1m")
        self.assertEqual(one["bars"][-1]["wallTime"], "2026-12-22 11:29")
        five = self.live.ohlcv("CN.SH.600519", "5m")
        self.assertEqual(five["bars"][-1]["wallTime"], "2026-12-22 11:25")
        self.assertEqual(
            five["bars"][-1]["time"],
            int(datetime(2026, 12, 22, 11, 25, tzinfo=timezone.utc).timestamp()),
        )

    def test_live_retries_once_after_dropped_connection(self) -> None:
        self.state.quote_failures = 1
        result = self.live.quote("CN.SH.600519")
        self.assertEqual(result["price"], 1515.43)
        self.assertEqual(self.state.q.connect_calls, 2)
        self.assertEqual(self.state.q.login_calls, 2)
        self.assertEqual(self.state.q.disconnect_calls, 1)

    def test_live_failure_returns_structured_unavailable_and_status(self) -> None:
        class BrokenFactory:
            def __call__(self):
                raise OSError("no route to host")

        broken = LiveService(client_factory=BrokenFactory())
        status = broken.status()
        self.assertFalse(status["available"])
        self.assertFalse(status["connected"])
        self.assertIn("no route to host", status["error"])
        with self.assertRaises(LiveUnavailable) as ctx:
            broken.quote("CN.SH.600519")
        self.assertIn("TDX 上游实时行情不可用", str(ctx.exception))
        broken.close()


if __name__ == "__main__":
    unittest.main()
