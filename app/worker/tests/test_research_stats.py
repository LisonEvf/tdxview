import math
import sys
import unittest
from pathlib import Path

import numpy as np

WORKER_DIR = Path(__file__).resolve().parents[1]
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from research_stats import (  # noqa: E402
    bh_fdr, block_bootstrap_mean, cpcv_best_sharpe, cscv_pbo, deflated_sharpe_ratio, hac_mean_test, ic_diagnostics,
)


class ResearchStatsTests(unittest.TestCase):
    def test_hac_lag_zero_matches_iid_t(self) -> None:
        values = np.linspace(-1.0, 2.0, 41)
        result = hac_mean_test(values, lags=0)
        mean = float(np.mean(values))
        se = math.sqrt(float(np.var(values)) / len(values))
        self.assertAlmostEqual(result["se"], se, places=12)
        self.assertAlmostEqual(result["t"], mean / se, places=12)
        self.assertGreater(result["pOneSided"], 0.0)
        self.assertLess(result["pOneSided"], 0.5)

    def test_hac_positive_autocorrelation_has_larger_se_than_iid(self) -> None:
        rng = np.random.default_rng(17)
        values = np.zeros(300)
        for i in range(1, len(values)):
            values[i] = 0.92 * values[i - 1] + rng.normal(0, 0.2) + 0.02
        result = hac_mean_test(values, lags=5)
        iid = hac_mean_test(values, lags=0)
        self.assertGreater(result["se"], iid["se"])
        self.assertIsNotNone(result["pOneSided"])

    def test_block_bootstrap_is_deterministic_and_seeded(self) -> None:
        values = np.linspace(0.01, 0.05, 80)
        a = block_bootstrap_mean(values, block_length=6, n_boot=200, seed="same")
        b = block_bootstrap_mean(values, block_length=6, n_boot=200, seed="same")
        c = block_bootstrap_mean(values, block_length=6, n_boot=200, seed="other")
        self.assertEqual(a, b)
        self.assertNotEqual(a["lower"], c["lower"])
        self.assertTrue(0 <= a["pOneSided"] <= 1)
        self.assertLess(a["lower"], a["mean"])

    def test_bh_fdr_uses_full_family_and_missing_p(self) -> None:
        q = bh_fdr({"a": 0.01, "b": 0.04, "c": 0.03, "d": None})
        self.assertAlmostEqual(q["a"], 0.04)
        self.assertAlmostEqual(q["b"], 0.04 * 4 / 3)
        self.assertAlmostEqual(q["c"], 0.04 * 4 / 3)
        self.assertIsNone(q["d"])

    def test_small_or_constant_series_do_not_fake_significance(self) -> None:
        self.assertIsNone(hac_mean_test([0.1, 0.2, 0.3]))
        constant = hac_mean_test([0.1] * 30, lags=5)
        self.assertIsNone(constant["pOneSided"])
        self.assertIsNone(block_bootstrap_mean([0.1] * 5, block_length=6, n_boot=100, seed="x"))

    def test_ic_diagnostics_shape(self) -> None:
        values = [0.01 * (i % 3) for i in range(60)]
        result = ic_diagnostics(values, horizon=5, seed="x", n_boot=50)
        self.assertEqual(result["days"], 60)
        self.assertIn("pOneSided", result["hac"])
        self.assertEqual(result["bootstrap"]["blockLength"], 6)

    def test_deflated_sharpe_fails_closed_and_bounds_probability(self) -> None:
        returns = [0.02, -0.01, 0.015, 0.03, -0.005, 0.01, 0.025, -0.002] * 3
        self.assertIsNone(deflated_sharpe_ratio(returns, n_trials=1, trial_sharpe_variance=0.02))
        self.assertIsNone(deflated_sharpe_ratio(returns, n_trials=20, trial_sharpe_variance=0.0))
        result = deflated_sharpe_ratio(returns, n_trials=20, trial_sharpe_variance=0.02)
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result["dsr"], 0.0)
        self.assertLessEqual(result["dsr"], 1.0)
        self.assertGreater(result["srZero"], 0.0)
        self.assertEqual(result["nTrials"], 20)

    def test_pbo_zero_when_one_candidate_dominates_all_periods(self) -> None:
        strong = {f"p{i}": (0.02 if i % 2 else 0.01) for i in range(20)}
        weak = {f"p{i}": (0.0 if i % 2 else -0.01) for i in range(20)}
        result = cscv_pbo({"strong": strong, "weak": weak}, n_splits=10)
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result["pbo"], 0.0)
        self.assertEqual(result["combinations"], 252)
        self.assertIsNone(cscv_pbo({"only": strong}, n_splits=10))

    def test_cpcv_paths_prefer_the_dominant_candidate(self) -> None:
        strong = {f"p{i}": (0.02 if i % 2 else 0.01) for i in range(20)}
        weak = {f"p{i}": (0.0 if i % 2 else -0.01) for i in range(20)}
        result = cpcv_best_sharpe({"strong": strong, "weak": weak}, n_splits=4)
        self.assertIsNotNone(result)
        self.assertEqual(result["splits"], 4)
        self.assertEqual(result["paths"], 6)
        self.assertGreater(result["meanBestOosSharpe"], 0)
        self.assertEqual(result["positivePathShare"], 1.0)
        self.assertIsNone(cpcv_best_sharpe({"only": strong}))


if __name__ == "__main__":
    unittest.main()
