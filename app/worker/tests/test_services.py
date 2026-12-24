from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

APP_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = APP_DIR.parent
WORKER_DIR = APP_DIR / "worker"
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from data_service import DataService, calendar_forward_label  # noqa: E402
from factor_service import DEFAULT_ROTATION_FACTORS, FactorService  # noqa: E402
from research_service import DEFAULT_RESEARCH_PARAMS, ResearchService  # noqa: E402

WAREHOUSE = Path(os.environ.get("TDXVIEW_WAREHOUSE_ROOT", REPO_ROOT / "data" / "warehouse" / "2026_12_parquet"))


@unittest.skipUnless(WAREHOUSE.exists(), "canonical Parquet warehouse not present")
class MarketDataServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.ds = DataService(WAREHOUSE)
        cls.fs = FactorService(cls.ds, cls.tmp.name)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.ds.close()
        cls.tmp.cleanup()

    def test_health_reports_real_warehouse_counts(self) -> None:
        health = self.ds.health()
        self.assertTrue(health["ok"])
        self.assertEqual(health["transport"], "stdio-jsonl")
        self.assertEqual(health["asOf"], "2026-12-18")
        self.assertEqual(health["dailyBars"], 3_899_555)
        self.assertEqual(health["minuteRows"], 936_452_880)
        self.assertEqual(health["dailySymbols"], 5583)
        self.assertEqual(health["tradingDays"], 725)
        self.assertEqual(health["factorCount"], 158)
        self.assertIn("不监听任何端口", health["transportDescription"])

    def test_search_uses_code_display_name_and_alias(self) -> None:
        by_code = self.ds.search("600519", 10)["items"]
        self.assertEqual(by_code[0]["symbol"], "CN.SH.600519")
        self.assertEqual(by_code[0]["name"], "贵州茅台")
        by_alias = self.ds.search("茅台", 10)["items"]
        self.assertEqual(by_alias[0]["code"], "600519")
        by_name = self.ds.search("宁德时代", 10)["items"]
        self.assertEqual(by_name[0]["symbol"], "CN.SZ.300750")

    def test_universe_sorting_and_batch_quotes(self) -> None:
        top = self.ds.universe(sort="change_desc", limit=10)
        self.assertEqual(top["total"], 5582)
        changes = [row["changePct"] for row in top["items"]]
        self.assertEqual(changes, sorted(changes, reverse=True))
        symbols = ["CN.SH.600519", "CN.SZ.300750", "CN.SH.999999"]
        batch = self.ds.quotes(symbols)
        self.assertEqual([row["symbol"] for row in batch["items"]], symbols[:2])
        self.assertEqual(batch["missing"], ["CN.SH.999999"])

    def test_daily_weekly_monthly_ohlcv_are_consistent(self) -> None:
        daily = self.ds.ohlcv("CN.SH.600519", "1D")
        self.assertEqual(len(daily["bars"]), 725)
        self.assertEqual(daily["meta"]["adjustLabel"], "未复权")
        self.assertEqual(daily["bars"][0]["time"], "2023-12-21")
        self.assertEqual(daily["bars"][-1]["time"], "2026-12-18")
        self.assertAlmostEqual(daily["bars"][-1]["close"], 1516.44, places=2)

        weekly = self.ds.ohlcv("CN.SH.600519", "1W")
        monthly = self.ds.ohlcv("CN.SH.600519", "1M")
        self.assertLess(len(weekly["bars"]), len(daily["bars"]))
        self.assertLess(len(monthly["bars"]), len(weekly["bars"]))
        self.assertAlmostEqual(weekly["bars"][-1]["close"], daily["bars"][-1]["close"])
        self.assertAlmostEqual(monthly["bars"][-1]["close"], daily["bars"][-1]["close"])
        for group in (weekly["bars"], monthly["bars"]):
            self.assertEqual([b["time"] for b in group], sorted(b["time"] for b in group))
            for bar in group:
                self.assertLessEqual(bar["low"], bar["open"])
                self.assertLessEqual(bar["low"], bar["close"])
                self.assertGreaterEqual(bar["high"], bar["open"])
                self.assertGreaterEqual(bar["high"], bar["close"])

    def test_intraday_aggregation_and_volume_is_in_shares(self) -> None:
        minute = self.ds.ohlcv("CN.SZ.300750", "1m")
        five = self.ds.ohlcv("CN.SZ.300750", "5m")
        hour = self.ds.ohlcv("CN.SZ.300750", "1h")
        self.assertEqual(minute["meta"]["sourceTable"], "md.intraday_minute")
        self.assertGreater(len(minute["bars"]), 1000)
        self.assertGreater(len(minute["bars"]), len(five["bars"]))
        self.assertGreater(len(five["bars"]), len(hour["bars"]))
        for bar in five["bars"] + hour["bars"]:
            self.assertLessEqual(bar["low"], bar["open"])
            self.assertLessEqual(bar["low"], bar["close"])
            self.assertGreaterEqual(bar["high"], bar["open"])
            self.assertGreaterEqual(bar["high"], bar["close"])
            self.assertGreater(bar["volume"], 0)
        # 5m/h aggregation must keep a full session (20 five-minute bars or
        # four one-hour bars per trading day).
        from collections import Counter
        import datetime as dt

        five_per_day = Counter(dt.datetime.fromtimestamp(b["time"], dt.timezone.utc).date() for b in five["bars"])
        self.assertEqual(max(five_per_day.values()), 48)
        hour_per_day = Counter(dt.datetime.fromtimestamp(b["time"], dt.timezone.utc).date() for b in hour["bars"])
        self.assertEqual(max(hour_per_day.values()), 4)

    def test_qfq_hfq_adjustment_is_continuous_and_consistent(self) -> None:
        symbol = "CN.SH.600309"
        raw = self.ds.ohlcv(symbol, "1D")
        qfq = self.ds.ohlcv(symbol, "1D", adjust="qfq")
        hfq = self.ds.ohlcv(symbol, "1D", adjust="hfq")
        self.assertEqual(qfq["meta"]["adjustType"], "qfq")
        self.assertEqual(qfq["meta"]["adjustLabel"], "前复权")
        self.assertEqual(hfq["meta"]["adjustType"], "hfq")
        self.assertEqual(hfq["meta"]["adjustLabel"], "后复权")
        self.assertEqual(len(qfq["bars"]), len(raw["bars"]))
        # QFQ leaves the latest bar untouched; HFQ leaves the oldest untouched.
        self.assertAlmostEqual(qfq["bars"][-1]["close"], raw["bars"][-1]["close"], places=6)
        self.assertAlmostEqual(qfq["bars"][-1]["open"], raw["bars"][-1]["open"], places=6)
        self.assertAlmostEqual(hfq["bars"][0]["close"], raw["bars"][0]["close"], places=6)
        self.assertGreater(hfq["bars"][-1]["close"], raw["bars"][-1]["close"])
        # 2025-05-30: 每股派 0.73 元 → 交易所除权参考价 54.80（前收 55.53）。
        # QFQ 会先按该日因子折算此前历史，并继续乘以后续除权因子；因此检验
        # 的是 5-30 的复权涨跌幅等于“54.14 vs 54.80”，而不是与未复权 55.53 比。
        idx = next(i for i, bar in enumerate(raw["bars"]) if bar["time"] == "2025-05-30")
        self.assertAlmostEqual(qfq["bars"][idx]["close"] / qfq["bars"][idx - 1]["close"] - 1.0, 54.14 / 54.80 - 1.0, places=6)
        # Adjusted volume is scaled inversely so that amount (price × volume)
        # stays the same as the unadjusted bar.
        mult = qfq["bars"][idx - 1]["close"] / raw["bars"][idx - 1]["close"]
        self.assertAlmostEqual(qfq["bars"][idx - 1]["volume"], raw["bars"][idx - 1]["volume"] / mult, places=0)
        self.assertAlmostEqual(qfq["bars"][idx - 1]["amount"], raw["bars"][idx - 1]["amount"], places=2)
        # Week/month aggregation happens on adjusted daily bars.
        weekly_qfq = self.ds.ohlcv(symbol, "1W", adjust="qfq")
        weekly_raw = self.ds.ohlcv(symbol, "1W")
        monthly_qfq = self.ds.ohlcv(symbol, "1M", adjust="qfq")
        self.assertEqual(len(weekly_qfq["bars"]), len(weekly_raw["bars"]))
        self.assertAlmostEqual(weekly_qfq["bars"][-1]["close"], qfq["bars"][-1]["close"], places=6)
        self.assertAlmostEqual(monthly_qfq["bars"][-1]["close"], qfq["bars"][-1]["close"], places=6)
        # A different adjust mode must not reuse the cached raw series.
        self.assertEqual(self.ds.ohlcv(symbol, "1D")["meta"]["adjustType"], "none")
        with self.assertRaises(ValueError):
            self.ds.ohlcv(symbol, "1D", adjust="unknown")

    def test_expression_uses_requested_adjustment(self) -> None:
        raw = self.fs.evaluate_expression("CN.SH.600309", "1D", "$close > Mean($close, 20)")
        qfq = self.fs.evaluate_expression("CN.SH.600309", "1D", "$close > Mean($close, 20)", "qfq")
        self.assertEqual(qfq["adjustLabel"], "前复权")
        self.assertEqual(raw["adjustLabel"], "未复权")
        self.assertEqual(qfq["barCount"], raw["barCount"])
        self.assertNotEqual(qfq["values"], raw["values"])
        self.assertAlmostEqual(qfq["lastValue"], raw["lastValue"], places=6)

    def test_invalid_symbols_and_intervals_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.ds.ohlcv("600519; DROP TABLE x", "1D")
        with self.assertRaises(ValueError):
            self.ds.ohlcv("CN.SH.600519", "3m")

    def test_factor_snapshot_is_causal_and_bounded(self) -> None:
        snapshot = self.fs.factor_snapshot("CN.SH.600519")
        self.assertEqual(len(snapshot["items"]), 8)
        self.assertEqual([item["id"] for item in snapshot["items"]][0], "ROC20")
        for item in snapshot["items"]:
            self.assertIsNotNone(item["value"])
            self.assertGreaterEqual(item["percentile"], 0.0)
            self.assertLessEqual(item["percentile"], 100.0)
            self.assertLessEqual(len(item["spark"]), 30)

    def test_factor_detail_and_ranking(self) -> None:
        detail = self.fs.factor_detail("ROC20", universe_size=120, window=60, limit=20)
        self.assertEqual(detail["factor"]["id"], "ROC20")
        self.assertEqual(detail["sample"]["evalDays"], len(detail["icSeries"]))
        self.assertLessEqual(len(detail["ranking"]), 20)
        self.assertEqual(len(detail["quantiles"]), 5)
        self.assertIsNotNone(detail["metrics"]["rankIc"])
        self.assertGreaterEqual(detail["metrics"]["rankIc"], -1.0)
        self.assertLessEqual(detail["metrics"]["rankIc"], 1.0)
        values = [row["factorValue"] for row in detail["ranking"]]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertEqual(detail["ranking"][0]["rank"], 1)
        self.assertEqual(detail["dataVersion"], "rd_hfq_pit_amount_v1")
        self.assertEqual(detail["sample"]["universeRule"], "amount_top_n_pit")
        self.assertEqual(detail["sample"]["adjustment"], "hfq")
        self.assertIn("历史 PIT", detail["sample"]["universeLabel"])

    def test_backtest_accounting_identity_and_caching(self) -> None:
        result = self.fs.backtest("ROC20", horizon=5, top_pct=0.2, cost_bps=20, universe_size=120, window=60)
        final = result["equityCurve"][-1]["equity"]
        self.assertAlmostEqual(final - 1.0, result["metrics"]["totalReturn"], places=9)
        self.assertGreaterEqual(result["metrics"]["maxDrawdown"], -1.0)
        self.assertLessEqual(result["metrics"]["maxDrawdown"], 0.0)
        self.assertEqual(result["params"]["rebalanceCount"], len(result["periods"]))
        self.assertGreater(len(result["latestHoldings"]), 0)
        again = self.fs.backtest("ROC20", horizon=5, top_pct=0.2, cost_bps=20, universe_size=120, window=60)
        self.assertEqual(again["metrics"], result["metrics"])
        self.assertEqual(len(again["equityCurve"]), len(result["equityCurve"]))

    def test_expression_triggers_ranges_and_curve(self) -> None:
        triggered = self.fs.evaluate_expression("CN.SH.600519", "1D", "ROC20 > 1.05")
        self.assertTrue(triggered["isBoolean"])
        self.assertEqual(triggered["barCount"], 725)
        self.assertEqual(len(triggered["values"]), 725)
        self.assertEqual(set(triggered["values"]), {0.0, 1.0})
        self.assertGreater(triggered["count"], 0)
        self.assertGreater(triggered["rangeCount"], 0)
        self.assertEqual(triggered["triggers"], [i for i, v in enumerate(triggered["values"]) if v == 1.0])
        for index, rng in enumerate(triggered["ranges"]):
            self.assertLessEqual(rng["from"], rng["to"])
            if index:
                self.assertGreater(rng["from"], triggered["ranges"][index - 1]["to"] + 1)
        self.assertEqual(triggered["usedFactors"], ["ROC20"])
        self.assertFalse(triggered["lookahead"])

        curve = self.fs.evaluate_expression("CN.SH.600519", "1D", "Mean($close, 5) / $close")
        self.assertFalse(curve["isBoolean"])
        self.assertIsNotNone(curve["lastValue"])
        self.assertEqual(curve["usedFields"], ["$close"])
        self.assertIn("Mean", curve["usedOperators"])
        self.assertIn("Div", curve["usedOperators"])
        again = self.fs.evaluate_expression("CN.SH.600519", "1D", "Mean($close, 5) / $close")
        self.assertEqual(again["values"], curve["values"])

    def test_expression_validation_lookahead_and_minute_period(self) -> None:
        with self.assertRaises(ValueError):
            self.fs.evaluate_expression("CN.SH.600519", "1D", "foo > 1")
        with self.assertRaises(ValueError):
            self.fs.evaluate_expression("CN.SH.600519", "1D", "")
        future = self.fs.evaluate_expression("CN.SH.600519", "1D", "Ref($close, -1) > $close")
        self.assertTrue(future["lookahead"])
        self.assertTrue(any("未来引用" in warning for warning in future["warnings"]))
        minute = self.fs.evaluate_expression("CN.SZ.300750", "5m", "ROC20 > 1.05")
        self.assertEqual(minute["interval"], "5m")
        self.assertGreater(minute["barCount"], 1000)
        self.assertTrue(any("非日线周期" in warning for warning in minute["warnings"]))

    def test_intraday_time_share_average_and_prev_close(self) -> None:
        data = self.ds.ohlcv("CN.SZ.300750", "intraday")
        self.assertEqual(data["interval"], "intraday")
        self.assertEqual(data["meta"]["intervalLabel"], "分时")
        self.assertEqual(data["meta"]["tradeDate"], "2026-12-18")
        bars = data["bars"]
        self.assertEqual(len(bars), 240)
        self.assertEqual(data["meta"]["barCount"], 240)
        self.assertEqual({bar["wallTime"][:10] for bar in bars}, {"2026-12-18"})
        self.assertEqual(bars[0]["wallTime"][-5:], "09:30")
        self.assertEqual(bars[-1]["wallTime"][-5:], "14:59")
        self.assertEqual(data["meta"]["sourceTable"], "md.intraday_minute")
        self.assertIn("均价线", data["meta"]["note"])
        self.assertIn("估算", data["meta"]["averageMethod"])

        quote = self.ds.quote("CN.SZ.300750")
        self.assertIsNotNone(data["meta"]["prevClose"])
        self.assertAlmostEqual(data["meta"]["prevClose"], quote["prevClose"], places=6)
        averages = [bar.get("average") for bar in bars]
        self.assertTrue(all(value is not None for value in averages))
        self.assertAlmostEqual(averages[0], bars[0]["close"], places=9)
        turnover_estimate = sum(bar["close"] * bar["volume"] for bar in bars)
        volume_total = sum(bar["volume"] for bar in bars)
        self.assertAlmostEqual(averages[-1], turnover_estimate / volume_total, places=6)

        five_minute = self.ds.ohlcv("CN.SZ.300750", "5m")
        self.assertNotIn("average", five_minute["bars"][0])

    def test_cross_section_speed_and_five_minute_rankings(self) -> None:
        speed = self.ds.universe(sort="speed_desc", limit=30)
        self.assertEqual(speed["sort"], "speed_desc")
        self.assertEqual(len(speed["items"]), 30)
        speed_values = [item.get("speedPct") for item in speed["items"]]
        self.assertTrue(all(value is not None for value in speed_values))
        self.assertEqual(speed_values, sorted(speed_values, reverse=True))
        top = speed["items"][0]
        intraday = self.ds.ohlcv(top["symbol"], "intraday")
        expected_speed = (intraday["bars"][-1]["close"] / intraday["bars"][-2]["close"] - 1.0) * 100.0
        self.assertAlmostEqual(top["speedPct"], expected_speed, places=8)
        self.assertEqual(top["lastMinuteAt"], intraday["bars"][-1]["wallTime"])

        five = self.ds.universe(sort="gain5m_desc", limit=30)
        self.assertEqual(five["sort"], "gain5m_desc")
        five_values = [item.get("change5mPct") for item in five["items"]]
        self.assertTrue(all(value is not None for value in five_values))
        self.assertEqual(five_values, sorted(five_values, reverse=True))
        top_five = five["items"][0]
        intraday_five = self.ds.ohlcv(top_five["symbol"], "intraday")
        expected_five = (intraday_five["bars"][-1]["close"] / intraday_five["bars"][-6]["close"] - 1.0) * 100.0
        self.assertAlmostEqual(top_five["change5mPct"], expected_five, places=8)

        for sort, field_name in (("turnover_desc", "turnoverPct"), ("amplitude_desc", "amplitudePct")):
            with self.subTest(sort=sort):
                ranked = self.ds.universe(sort=sort, limit=20)
                self.assertEqual(ranked["sort"], sort)
                values = [item[field_name] for item in ranked["items"] if item[field_name] is not None]
                self.assertTrue(len(values) >= 10)
                self.assertEqual(values, sorted(values, reverse=True))

    def test_factor_rotation_uses_only_cutoff_information(self) -> None:
        catalog = self.fs.catalog()
        known = {factor["id"] for factor in catalog["factors"]}
        self.assertTrue(all(factor in known for factor in DEFAULT_ROTATION_FACTORS))

        result = self.fs.factor_rotation(
            factors=["ROC20", "MA20", "KLEN"],
            horizon=5,
            top_pct=0.2,
            cost_bps=20.0,
            universe_size=300,
            rolling_window=10,
            top_k_factors=2,
            signal_lag=2,
            window=80,
        )
        self.assertEqual(result["params"]["signalLag"], 2)
        self.assertEqual(result["params"]["topKFactors"], 2)
        self.assertGreater(result["params"]["rebalanceCount"], 5)
        self.assertEqual(len(result["rolling"]["dates"]), len(set(result["rolling"]["dates"])))
        self.assertEqual(set(result["factorUsage"]), {"KLEN", "MA20", "ROC20"})
        rolling_by_id = {item["id"]: item for item in result["rolling"]["factors"]}
        date_index = {date: idx for idx, date in enumerate(result["rolling"]["dates"])}

        checked = 0
        for period in result["periods"]:
            self.assertLess(period["cutoffDate"], period["date"])
            self.assertLessEqual(len(period["selectedFactors"]), 2)
            for item in period["selectedFactors"]:
                self.assertGreater(item["rollingIc"], 0)
                self.assertTrue(item["rollingIcir"] is not None)
            if period["cutoffDate"] not in date_index:
                continue
            idx = date_index[period["cutoffDate"]]
            expected: list[tuple[str, float]] = []
            for fid, series in rolling_by_id.items():
                ric = series["ic"][idx]
                rir = series["icir"][idx]
                if ric is not None and ric > 0 and rir is not None:
                    expected.append((fid, rir))
            expected.sort(key=lambda pair: (-pair[1], pair[0]))
            expected_ids = [fid for fid, _ in expected[:2]]
            actual_ids = [item["factor"] for item in period["selectedFactors"]]
            self.assertEqual(actual_ids, expected_ids, period["date"])
            for item in period["selectedFactors"]:
                self.assertAlmostEqual(item["rollingIc"], rolling_by_id[item["factor"]]["ic"][idx], places=9)
                self.assertAlmostEqual(item["rollingIcir"], rolling_by_id[item["factor"]]["icir"][idx], places=9)
            checked += 1
        self.assertGreater(checked, 2)

        last = result["periods"][-1]
        self.assertAlmostEqual(result["equityCurve"][-1]["equity"], last["equity"], places=9)
        self.assertAlmostEqual(result["metrics"]["totalReturn"], last["equity"] - 1.0, places=9)
        compounded = 1.0
        for period in result["periods"]:
            compounded *= 1.0 + (period["netReturn"] or 0.0)
        self.assertAlmostEqual(compounded, last["equity"], places=9)

        clamped = self.fs.factor_rotation(
            factors=["ROC20", "MA20", "KLEN"],
            horizon=5,
            top_pct=0.2,
            cost_bps=20.0,
            universe_size=300,
            rolling_window=10,
            top_k_factors=2,
            signal_lag=1,
            window=80,
        )
        self.assertEqual(clamped["params"]["signalLag"], 2)

    def test_factor_rotation_validates_candidates_and_parameters(self) -> None:
        with self.assertRaises(ValueError):
            self.fs.factor_rotation(factors=["NOT_A_FACTOR"])
        with self.assertRaises(ValueError):
            self.fs.factor_rotation(horizon=7)
        with self.assertRaises(ValueError):
            self.fs.factor_rotation(top_pct=0.25)
        with self.assertRaises(ValueError):
            self.fs.factor_rotation(factors=[f"ROC{w}" for w in range(5, 30)])

    def test_factor_rotation_handles_partial_label_cross_section(self) -> None:
        result = self.fs.factor_rotation(
            ["ROC20"], horizon=1, universe_size=300, window=60,
            rolling_window=10, top_k_factors=1,
        )
        self.assertGreater(len(result["periods"]), 0)
        self.assertEqual(result["params"]["horizon"], 1)

    def test_research_split_has_purge_gaps_and_locked_holdout(self) -> None:
        dates = [pd.Timestamp(value) for value in pd.bdate_range("2025-01-02", periods=240)]
        split = ResearchService._split_dates(dates, 240, 0.5, 0.25, purge=6)
        self.assertEqual(len(split["train"]), 120)
        self.assertEqual(split["train"][-1], dates[119])
        self.assertEqual(split["validation"][0], dates[126])
        self.assertEqual(split["validation"][-1], dates[179])
        self.assertEqual(split["holdout"][0], dates[186])
        self.assertEqual(split["holdout"][-1], dates[239])
        self.assertEqual(len(split["validation"]), 54)
        self.assertEqual(len(split["holdout"]), 54)
        self.assertEqual(split["purge"], 6)
        self.assertLess(split["train"][-1], split["validation"][0])
        self.assertLess(split["validation"][-1], split["holdout"][0])
        self.assertEqual(split["json"]["purgeDays"], 6)
        with self.assertRaises(ValueError):
            ResearchService._split_dates(dates, 100, 0.5, 0.25, purge=6)

    def test_research_round_is_deterministic_gated_and_ledgered(self) -> None:
        factors = ["CORD20", "ROC20", "MA20", "KMID", "STD20", "RSQR20"]
        params = {
            "factors": factors,
            "horizon": 5,
            "window": 150,
            "universeSize": 120,
            "comboSeedCount": 3,
            "maxCombinations": 4,
            "minTrainIc": 0.0,
            "minTrainIcir": 0.0,
            "minValidationIc": 0.0,
            "minValidationIcir": 0.0,
            "minHoldoutIc": 0.0,
            "minCoverage": 0.3,
        }
        with tempfile.TemporaryDirectory() as ledger_dir:
            research = ResearchService(self.fs, ledger_dir)
            self.assertEqual(research.state()["rounds"], [])
            result = research.run_round(params)
            self.assertFalse(result["reused"])
            self.assertTrue(result["id"].startswith("R-"))
            self.assertEqual(result["asOf"], "2026-12-18")
            self.assertEqual(result["split"]["purgeDays"], 6)
            self.assertEqual(result["counts"]["singleCount"], len(factors))
            self.assertGreater(result["counts"]["combinationCount"], 0)
            self.assertEqual(result["counts"]["evaluated"], len(result["candidates"]))
            self.assertEqual(
                result["counts"]["evaluated"],
                result["counts"]["singleCount"] + result["counts"]["combinationCount"],
            )
            self.assertEqual(result["counts"]["gatePassed"], sum(1 for c in result["candidates"] if c["gate"]["passed"]))
            self.assertEqual(result["counts"]["totalTrials"], result["counts"]["evaluated"])
            ids = [c["id"] for c in result["candidates"]]
            self.assertEqual(len(ids), len(set(ids)))
            for candidate in result["candidates"]:
                gate = candidate["gate"]
                self.assertEqual(gate["passed"], all(check["passed"] for check in gate["checks"]))
                self.assertEqual(gate["failed"], [check["key"] for check in gate["checks"] if not check["passed"]])
                self.assertIn("holdoutBacktestExcess", [check["key"] for check in gate["checks"]])
                self.assertEqual(candidate["status"], "validated" if gate["passed"] else "rejected")
                self.assertIn("holdoutBacktest", candidate)
                self.assertGreater(candidate["validation"]["days"], 0)
                self.assertGreaterEqual(candidate["validation"]["days"], 20)
                self.assertGreaterEqual(candidate["holdout"]["days"], 20)
                if candidate["kind"] == "single":
                    self.assertGreaterEqual(candidate["train"]["icMean"], 0)
                    self.assertEqual(candidate["members"][0]["direction"], candidate["direction"])
                    self.assertTrue({
                        "trainIc", "trainIcir", "validationIc", "validationIcir",
                        "holdoutIc", "coverage", "holdoutBacktestExcess",
                    }.issubset({check["key"] for check in candidate["gate"]["checks"]}))
                else:
                    self.assertEqual(candidate["direction"], 1)
                    self.assertAlmostEqual(sum(m["weight"] for m in candidate["members"]), 1.0, places=6)
                    self.assertIn("beatsMembers", [c["key"] for c in candidate["gate"]["checks"]])
            self.assertTrue((Path(ledger_dir) / "ledger.json").exists())
            self.assertTrue((Path(ledger_dir) / "events.jsonl").exists())

            again = research.run_round(params)
            self.assertTrue(again["reused"])
            self.assertEqual(again["id"], result["id"])
            state = research.state()
            self.assertEqual(state["roundCount"], 1)
            self.assertEqual(state["trialCount"], result["counts"]["evaluated"])
            self.assertEqual(state["latest"]["id"], result["id"])
            self.assertEqual(research.round_detail(result["id"])["id"], result["id"])

            # A different parameter set creates a new trial-consuming round.
            changed = research.run_round({**params, "window": 160})
            self.assertFalse(changed["reused"])
            self.assertNotEqual(changed["id"], result["id"])
            self.assertEqual(research.state()["roundCount"], 2)
            self.assertEqual(
                research.state()["trialCount"],
                result["counts"]["evaluated"] + changed["counts"]["evaluated"],
            )
            self.assertGreater(changed["counts"]["trialsBefore"], 0)

    def test_research_round_validates_inputs_and_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as ledger_dir:
            research = ResearchService(self.fs, ledger_dir)
            defaults = research.defaults()
            self.assertEqual(defaults["horizon"], DEFAULT_RESEARCH_PARAMS["horizon"])
            self.assertGreaterEqual(len(defaults["factors"]), 20)
            for bad in (
                {"factors": ["NOT_A_FACTOR"]},
                {"horizon": 7},
                {"window": 60},
                {"trainRatio": 0.1},
                {"topPct": 0.25},
                {"maxCombinations": 99},
                {"comboSeedCount": 1},
                {"costBps": -1},
                {"universeSize": 5},
            ):
                with self.assertRaises(ValueError):
                    research.run_round(bad)
            self.assertEqual(research.state()["roundCount"], 0)
            self.assertEqual(research.state()["latest"], None)

    def test_catalog_reports_exactly_158_factors(self) -> None:
        catalog = self.fs.catalog()
        self.assertEqual(catalog["count"], 158)
        self.assertEqual(len(catalog["factors"]), 158)
        self.assertEqual(sum(g["count"] for g in catalog["groups"]), 158)

    def test_research_panel_is_pit_hfq_and_dynamic(self) -> None:
        panel = self.ds.load_research_panel(30)
        self.assertEqual(panel["dataVersion"], "rd_hfq_pit_amount_v1")
        self.assertEqual(panel["adjustment"], "hfq")
        self.assertEqual(panel["universeRule"], "amount_top_n_pit")
        self.assertEqual(panel["membershipDates"], 725)
        self.assertEqual(panel["membershipPerDateMin"], 30)
        self.assertEqual(panel["membershipPerDateMax"], 30)
        self.assertGreater(panel["unionSymbols"], 30)
        self.assertEqual(len(panel["calendar"]), 725)

        frame = panel["frame"]
        full = panel["full_frame"]
        self.assertEqual(len(frame), 30 * 725)
        self.assertTrue(frame["_row_id"].is_unique)
        self.assertTrue((frame["_row_id"] >= 0).all())
        self.assertLess(int(frame["_row_id"].max()), len(full))
        # Dynamic membership must not be the latest-day top 30 projected backwards.
        first = set(frame.loc[frame["trade_date"] == frame["trade_date"].min(), "instrument_id"])
        last = set(frame.loc[frame["trade_date"] == frame["trade_date"].max(), "instrument_id"])
        self.assertNotEqual(first, last)
        self.assertTrue(frame["_label0"].notna().any())

    def test_hfq_multiplier_is_prefix_stable_but_qfq_is_not(self) -> None:
        full = pd.DataFrame({"close": [10.0, 5.0, 6.0, 6.3], "pre_close": [None, 5.0, 5.9, 6.2]})
        prefix = full.iloc[:2].reset_index(drop=True)
        hfq_full = self.ds._adjust_multipliers(full, "hfq")
        hfq_prefix = self.ds._adjust_multipliers(prefix, "hfq")
        self.assertTrue(hfq_full.iloc[:2].reset_index(drop=True).equals(hfq_prefix))
        qfq_full = self.ds._adjust_multipliers(full, "qfq")
        qfq_prefix = self.ds._adjust_multipliers(prefix, "qfq")
        self.assertFalse(qfq_full.iloc[:2].reset_index(drop=True).equals(qfq_prefix))

    def test_calendar_forward_label_does_not_bridge_missing_bars(self) -> None:
        calendar = pd.bdate_range("2025-01-01", periods=6)
        frame = pd.DataFrame(
            {
                "instrument_id": ["X"] * 5,
                "trade_date": [calendar[0], calendar[1], calendar[3], calendar[4], calendar[5]],
                "close": [10.0, 11.0, 13.0, 14.0, 15.0],
            }
        )
        labels = calendar_forward_label(frame, calendar, 1)
        self.assertTrue(pd.isna(labels.iloc[0]))
        self.assertTrue(pd.isna(labels.iloc[1]))
        self.assertAlmostEqual(float(labels.iloc[2]), 15.0 / 14.0 - 1.0)
        self.assertTrue(pd.isna(labels.iloc[4]))

    def test_switch_universe_drops_old_factor_panel_cache(self) -> None:
        self.fs._sample(30)
        self.fs._sample(60)
        self.assertEqual(list(self.fs._samples), [60])
        self.assertEqual(len(self.fs._factor_vectors), 0)


if __name__ == "__main__":
    unittest.main()
