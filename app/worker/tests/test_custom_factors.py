from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

APP_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = APP_DIR.parent
WORKER_DIR = APP_DIR / "worker"
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from custom_factor_service import CustomFactorService, _validation_frame  # noqa: E402
from data_service import DataService  # noqa: E402
from factor_service import FactorService  # noqa: E402
from research_service import ResearchService  # noqa: E402

WAREHOUSE = Path(os.environ.get("TDXVIEW_WAREHOUSE_ROOT", REPO_ROOT / "data" / "warehouse" / "2026_12_parquet"))


def _payload(**overrides):
    item = {
        "id": "OF_TEST_ONLY_01",
        "version": "0.1.0",
        "name": "Test only rolling bias",
        "hypothesis": "temporary test factor; never a candidate result",
        "formula": "Mean($close, 5) / $close",
        "priorSign": 1,
        "horizon": 5,
    }
    item.update(overrides)
    return item


class CustomFactorRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.svc = CustomFactorService(Path(self.tmp.name) / "custom-factors")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_register_is_versioned_idempotent_and_rejects_conflict(self) -> None:
        first = self.svc.register(_payload())
        self.assertTrue(first["created"])
        record = first["record"]
        self.assertEqual(record["factorKey"], "OF_TEST_ONLY_01@0.1.0")
        self.assertEqual(record["warmup"], 5)
        self.assertEqual(record["warmupMode"], "full")
        again = self.svc.register(_payload())
        self.assertTrue(again["reused"])
        self.assertFalse(again["created"])
        with self.assertRaises(ValueError):
            self.svc.register(_payload(formula="Mean($close, 10) / $close"))
        changed = self.svc.register(_payload(version="0.1.1", formula="Mean($close, 10) / $close"))
        self.assertTrue(changed["created"])
        self.assertEqual(self.svc.list_factors()["count"], 2)

    def test_register_rejects_future_boolean_unknown_and_bad_ids(self) -> None:
        bad = [
            _payload(formula="Ref($close, -1) / $close"),
            _payload(formula="$close > $open"),
            _payload(formula="NotARealField + 1"),
            _payload(id="Bad-ID"),
            _payload(version="v1"),
            _payload(priorSign=0),
            _payload(horizon=7),
        ]
        for payload in bad:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    self.svc.register(payload)
        self.assertEqual(self.svc.list_factors()["count"], 0)

    def test_corrupt_registry_is_not_overwritten(self) -> None:
        path = Path(self.tmp.name) / "custom-factors" / "registry.json"
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.svc.list_factors()
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")

    def test_full_window_evaluation_masks_early_rows(self) -> None:
        record = self.svc.register(_payload(formula="Mean($close, 5) / $close"))["record"]
        frame = pd.DataFrame(
            {
                "open": [1.0] * 10,
                "high": [1.0] * 10,
                "low": [1.0] * 10,
                "close": [float(i + 1) for i in range(10)],
                "volume": [100.0] * 10,
                "amount": [100.0] * 10,
            }
        )
        values = self.svc.evaluate_series(frame, record["factorKey"])
        self.assertTrue(values.iloc[:4].isna().all())
        self.assertTrue(values.iloc[4:].notna().all())

    def test_custom_factor_is_truncation_invariant(self) -> None:
        key = self.svc.register(_payload(formula="Mean($close, 5) / $close"))["record"]["factorKey"]
        frame = _validation_frame(100)
        full = self.svc.evaluate_series(frame, key)
        cut = self.svc.evaluate_series(frame.iloc[:73].copy(), key)
        np.testing.assert_allclose(full.iloc[:73].to_numpy(), cut.to_numpy(), rtol=1e-12, atol=1e-12, equal_nan=True)


@unittest.skipUnless(WAREHOUSE.exists(), "canonical Parquet warehouse not present")
class CustomFactorIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.ds = DataService(WAREHOUSE)
        cls.custom = CustomFactorService(Path(cls.tmp.name) / "custom-factors")
        cls.fs = FactorService(cls.ds, Path(cls.tmp.name) / "cache", cls.custom)
        cls.key = cls.fs.register_custom_factor(_payload())["record"]["factorKey"]

    @classmethod
    def tearDownClass(cls) -> None:
        cls.ds.close()
        cls.tmp.cleanup()

    def test_custom_factor_detail_uses_research_panel(self) -> None:
        detail = self.fs.factor_detail(self.key, universe_size=30, window=20, limit=5)
        self.assertEqual(detail["factor"]["factorKey"], self.key)
        self.assertEqual(detail["factor"]["source"], "custom")
        self.assertEqual(detail["dataVersion"], "rd_hfq_pit_amount_v1")
        self.assertEqual(detail["sample"]["adjustment"], "hfq")
        self.assertEqual(detail["sample"]["universeRule"], "amount_top_n_pit")
        self.assertEqual(len(detail["ranking"]), 5)
        self.assertTrue(any(v is not None for v in (
            detail["metrics"]["rankIc"], detail["metrics"]["icir"]
        )))

    def test_factor_cache_token_includes_definition_hash(self) -> None:
        meta = self.fs.factor_meta(self.key)
        token = self.fs._factor_cache_token(meta)
        self.assertIn(meta["formulaHash"], token)
        self.assertIn(meta["factorKey"], token)

    def test_custom_factor_can_be_rotated_and_researched(self) -> None:
        rotation = self.fs.factor_rotation(
            [self.key], horizon=5, top_pct=0.2, cost_bps=20,
            universe_size=30, rolling_window=10, top_k_factors=1, signal_lag=2, window=60,
        )
        self.assertEqual(rotation["dataVersion"], "rd_hfq_pit_amount_v1")
        self.assertIn(self.key, rotation["params"]["factors"])

        research = ResearchService(self.fs, Path(self.tmp.name) / "research")
        result = research.run_round({"factors": [self.key], "window": 120, "maxCombinations": 0})
        self.assertEqual(result["counts"]["evaluated"], 1)
        self.assertEqual(result["factorFingerprints"][0]["factor"], self.key)
        self.assertEqual(len(result["factorFingerprints"][0]["formulaHash"]), 64)
        self.assertIn("rd_hfq_pit_amount_v1", result["snapshot"])
        # A new immutable version changes the round key.
        v2 = self.key.replace("0.1.0", "0.1.1")
        self.fs.register_custom_factor(_payload(version="0.1.1", formula="Mean($close, 6) / $close"))
        second = research.run_round({"factors": [v2], "window": 120, "maxCombinations": 0})
        self.assertNotEqual(result["roundKey"], second["roundKey"])


if __name__ == "__main__":
    unittest.main()
