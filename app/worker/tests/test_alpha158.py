from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

WORKER_DIR = Path(__file__).resolve().parents[1]
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

import qlib_alpha158 as q  # noqa: E402


def make_frame(rows_per_symbol: int = 100, symbols: tuple[str, ...] = ("A", "B")) -> pd.DataFrame:
    rng = np.random.default_rng(20261218)
    frames = []
    for symbol in symbols:
        close = 20.0 * np.cumprod(1.0 + rng.normal(0.0007, 0.019, rows_per_symbol))
        open_ = close * (1.0 + rng.normal(0.0, 0.006, rows_per_symbol))
        high = np.maximum(open_, close) * (1.0 + rng.uniform(0.0, 0.012, rows_per_symbol))
        low = np.minimum(open_, close) * (1.0 - rng.uniform(0.0, 0.012, rows_per_symbol))
        volume = rng.integers(500_000, 12_000_000, rows_per_symbol).astype(float)
        frames.append(
            pd.DataFrame(
                {
                    "instrument_id": symbol,
                    "trade_date": pd.bdate_range("2025-01-02", periods=rows_per_symbol),
                    "open": open_,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": volume,
                    "amount": volume * close,
                }
            )
        )
    return pd.concat(frames, ignore_index=True)


class Alpha158CatalogueTests(unittest.TestCase):
    def test_catalogue_has_158_unique_factors_in_six_groups(self) -> None:
        catalog = q.get_catalog()
        self.assertEqual(catalog["count"], 158)
        self.assertEqual(len(catalog["factors"]), 158)
        self.assertEqual(len({f["id"] for f in catalog["factors"]}), 158)
        self.assertEqual(catalog["qlibVersion"], "0.9.7")
        self.assertEqual(catalog["license"], "MIT")
        counts = {g["id"]: g["count"] for g in catalog["groups"]}
        self.assertEqual(
            counts,
            {"kbar": 9, "price": 4, "momentum": 55, "trend": 30, "volatility": 25, "volume": 35},
        )
        self.assertEqual(sum(counts.values()), 158)

    def test_known_qlib_expressions_and_names(self) -> None:
        by_id = {f["id"]: f for f in q.get_catalog()["factors"]}
        self.assertEqual(by_id["KMID"]["expression"], "($close - $open) / $open")
        self.assertEqual(by_id["ROC20"]["expression"], "Ref($close, 20) / $close")
        self.assertEqual(by_id["BETA10"]["expression"], "Slope($close, 10) / $close")
        self.assertEqual(by_id["QTLU5"]["expression"], "Quantile($close, 5, 0.8) / $close")
        self.assertEqual(by_id["VWAP0"]["expression"], "$vwap / $close")
        self.assertIsNone(by_id["KMID"]["window"])
        self.assertEqual(by_id["MAX60"]["window"], 60)
        with self.assertRaises(KeyError):
            q.get_factor_meta("NOT_A_FACTOR")


class Alpha158ComputationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.frame = make_frame()
        cls.first = cls.frame[cls.frame["instrument_id"] == "A"].reset_index(drop=True)

    def test_all_158_factors_compute_on_every_row_set(self) -> None:
        values = q.compute_alpha158(self.frame)
        self.assertEqual(values.shape, (len(self.frame), 158))
        # The final row of a 100-bar history must have a finite value for every
        # factor under Qlib's min_periods=1 rolling semantics.
        nan_last = [cid for cid in q.FACTOR_IDS if not np.isfinite(values.iloc[-1][cid])]
        self.assertEqual(nan_last, [])

    def test_kbar_price_and_moving_average_manual_values(self) -> None:
        d = self.first
        close = d["close"].iloc[-1]
        open_ = d["open"].iloc[-1]
        high = d["high"].iloc[-1]
        low = d["low"].iloc[-1]
        self.assertAlmostEqual(q.compute_factor(d, "KMID").iloc[-1], (close - open_) / open_, places=12)
        self.assertAlmostEqual(q.compute_factor(d, "KLEN").iloc[-1], (high - low) / open_, places=12)
        self.assertAlmostEqual(q.compute_factor(d, "KMID2").iloc[-1], (close - open_) / (high - low + 1e-12), places=12)
        self.assertAlmostEqual(q.compute_factor(d, "OPEN0").iloc[-1], open_ / close, places=12)
        self.assertAlmostEqual(q.compute_factor(d, "ROC5").iloc[-1], d["close"].iloc[-6] / close, places=12)
        self.assertAlmostEqual(q.compute_factor(d, "MA20").iloc[-1], d["close"].iloc[-20:].mean() / close, places=12)
        self.assertAlmostEqual(q.compute_factor(d, "MAX20").iloc[-1], d["high"].iloc[-20:].max() / close, places=12)
        self.assertAlmostEqual(q.compute_factor(d, "MIN20").iloc[-1], d["low"].iloc[-20:].min() / close, places=12)

    def test_rsv_rank_volume_and_up_day_ratios(self) -> None:
        d = self.first
        close = d["close"].iloc[-1]
        hi = d["high"].iloc[-20:].max()
        lo = d["low"].iloc[-20:].min()
        self.assertAlmostEqual(q.compute_factor(d, "RSV20").iloc[-1], (close - lo) / (hi - lo + 1e-12), places=12)
        rank = q.compute_factor(d, "RANK20").iloc[-1]
        self.assertGreaterEqual(rank, 0.0)
        self.assertLessEqual(rank, 1.0)
        up = (d["close"] > d["close"].shift(1)).astype(float).iloc[-20:].mean()
        self.assertAlmostEqual(q.compute_factor(d, "CNTP20").iloc[-1], up, places=12)
        vma = d["volume"].iloc[-20:].mean() / (d["volume"].iloc[-1] + 1e-12)
        self.assertAlmostEqual(q.compute_factor(d, "VMA20").iloc[-1], vma, places=12)

    def test_constant_close_window_rsqr_is_masked(self) -> None:
        d = self.first.copy()
        d["close"] = 10.0
        out = q.compute_factor(d, "RSQR20")
        self.assertTrue(pd.isna(out.iloc[-1]))

    def test_factor_is_causal_no_lookahead(self) -> None:
        full = q.compute_factor(self.first, "BETA20")
        truncated = self.first.iloc[:70].reset_index(drop=True)
        short = q.compute_factor(truncated, "BETA20")
        np.testing.assert_allclose(short.to_numpy(), full.iloc[:70].to_numpy(), equal_nan=True, rtol=1e-12, atol=1e-12)

    def test_compute_factor_preserves_input_row_order(self) -> None:
        shuffled = self.frame.sample(frac=1.0, random_state=7)
        values = q.compute_factor(shuffled, "ROC20")
        self.assertEqual(values.index.tolist(), shuffled.index.tolist())
        baseline = q.compute_factor(self.frame, "ROC20").reindex(shuffled.index)
        merged = pd.DataFrame({"shuffled": values, "baseline": baseline}).dropna()
        self.assertGreater(len(merged), 100)
        np.testing.assert_allclose(merged["shuffled"], merged["baseline"], rtol=1e-12, atol=1e-12)

    def test_rolling_factor_values_align_for_shuffled_index(self) -> None:
        # MA and STD use the internal rolling helper; verify that arithmetic
        # does not rely on RangeIndex ordering when the input is shuffled.
        shuffled = self.frame.sample(frac=1.0, random_state=19)
        for fid in ("MA20", "STD20", "RSV20", "RANK20", "CORR20", "WVMA20"):
            values = q.compute_factor(shuffled, fid)
            baseline = q.compute_factor(self.frame, fid).reindex(shuffled.index)
            np.testing.assert_allclose(
                values.to_numpy(), baseline.to_numpy(), equal_nan=True, rtol=1e-12, atol=1e-12, err_msg=fid
            )


if __name__ == "__main__":
    unittest.main()
