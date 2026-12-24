from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = APP_DIR.parent
WORKER_SCRIPT = APP_DIR / "worker" / "tdxview_worker.py"
WAREHOUSE = Path(os.environ.get("TDXVIEW_WAREHOUSE_ROOT", REPO_ROOT / "data" / "warehouse" / "2026_12_parquet"))


@unittest.skipUnless(WAREHOUSE.exists(), "canonical Parquet warehouse not present")
class StdioWorkerProtocolTests(unittest.TestCase):
    def test_json_lines_round_trip_and_error_envelope(self) -> None:
        env = os.environ.copy()
        env.update(
            {
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUTF8": "1",
                "PYTHONUNBUFFERED": "1",
                "TDXVIEW_WAREHOUSE_ROOT": str(WAREHOUSE),
            }
        )
        requests = [
            {"id": 1, "method": "ping", "params": {}},
            {"id": 2, "method": "search", "params": {"query": "600519", "limit": 3}},
            {"id": 3, "method": "ohlcv", "params": {"symbol": "CN.SH.600519", "interval": "1W"}},
            {"id": 4, "method": "factor_catalog", "params": {}},
            {"id": 5, "method": "does_not_exist", "params": {}},
            {
                "id": 6,
                "method": "evaluate_expression",
                "params": {"symbol": "CN.SH.600519", "interval": "1D", "expression": "$close > Mean($close, 20)"},
            },
            {"id": 7, "method": "custom_factor_list", "params": {}},
            {
                "id": 8,
                "method": "custom_factor_register",
                "params": {
                    "id": "OF_TEST_PROTOCOL_01",
                    "version": "0.1.0",
                    "name": "Protocol test only",
                    "hypothesis": "worker protocol test; no research result",
                    "formula": "Mean($close, 5) / $close",
                    "priorSign": 1,
                    "horizon": 5,
                },
            },
            {"id": 9, "method": "custom_factor_list", "params": {}},
            {"id": 10, "method": "factor_research_p2_list", "params": {}},
            {"id": 11, "method": "factor_research_p2_holdout_status", "params": {}},
            {"id": 12, "method": "factor_research_p2_brief", "params": {}},
            {"id": 13, "method": "factor_research_p2_memory", "params": {}},
            {
                "id": 14, "method": "factor_research_hypothesis_register",
                "params": {
                    "hypothesisId": "H-PROTOCOL-01", "title": "协议测试假设",
                    "thesis": "只验证 worker 方法，不是研究结论。", "factorIds": ["ROC20"],
                    "priorSign": 1, "horizon": 5, "falsify": ["验证窗 block bootstrap 下界 <= 0"],
                    "nextCheck": "2000-01-01",
                },
            },
            {"id": 15, "method": "factor_research_hypothesis_list", "params": {}},
            {"id": 18, "method": "factor_research_p2_brief", "params": {}},
            {
                "id": 16, "method": "factor_research_hypothesis_review",
                "params": {"hypothesisId": "H-PROTOCOL-01", "outcome": "falsified", "note": "协议测试" },
            },
            {"id": 17, "method": "factor_research_hypothesis_list", "params": {}},
            {"id": 19, "method": "factor_research_g0b_audit", "params": {}},
            {"id": 20, "method": "factor_research_tradability_diagnostics", "params": {}},
        ]
        payload = "\n".join(json.dumps(req, ensure_ascii=False) for req in requests) + "\n"
        with tempfile.TemporaryDirectory() as cache_dir:
            worker_cache = os.path.join(cache_dir, "factor-cache")
            os.makedirs(worker_cache, exist_ok=True)
            env["TDXVIEW_CACHE_DIR"] = worker_cache
            proc = subprocess.run(
                [sys.executable, str(WORKER_SCRIPT)],
                input=payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                timeout=90,
                cwd=str(APP_DIR),
            )
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        messages = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        self.assertEqual(len(messages), 20)
        by_id = {m["id"]: m for m in messages}
        self.assertTrue(by_id[1]["ok"])
        self.assertEqual(by_id[1]["result"]["pong"], True)
        self.assertEqual(by_id[2]["result"]["items"][0]["code"], "600519")
        self.assertEqual(by_id[3]["result"]["interval"], "1W")
        self.assertGreater(len(by_id[3]["result"]["bars"]), 100)
        self.assertEqual(by_id[4]["result"]["count"], 158)
        self.assertFalse(by_id[5]["ok"])
        self.assertEqual(by_id[5]["error"]["code"], "UNKNOWN_METHOD")
        self.assertTrue(by_id[6]["ok"])
        self.assertEqual(by_id[6]["result"]["symbol"], "CN.SH.600519")
        self.assertEqual(by_id[6]["result"]["barCount"], 725)
        self.assertGreater(by_id[6]["result"]["count"], 0)
        self.assertTrue(by_id[7]["ok"])
        self.assertEqual(by_id[7]["result"]["count"], 0)
        self.assertTrue(by_id[8]["ok"])
        self.assertTrue(by_id[8]["result"]["created"])
        self.assertEqual(by_id[8]["result"]["record"]["factorKey"], "OF_TEST_PROTOCOL_01@0.1.0")
        self.assertEqual(by_id[9]["result"]["count"], 1)
        self.assertTrue(by_id[10]["ok"])
        self.assertEqual(by_id[10]["result"]["count"], 0)
        self.assertTrue(by_id[11]["ok"])
        self.assertIn("consumed", by_id[11]["result"])
        self.assertTrue(by_id[12]["ok"])
        self.assertIn("actions", by_id[12]["result"])
        self.assertTrue(by_id[13]["ok"])
        self.assertEqual(by_id[13]["result"]["count"], 0)
        self.assertTrue(by_id[14]["ok"])
        self.assertEqual(by_id[14]["result"]["hypothesisId"], "H-PROTOCOL-01")
        self.assertEqual(by_id[15]["result"]["count"], 1)
        self.assertEqual(by_id[15]["result"]["dueCount"], 1)
        self.assertEqual(by_id[18]["result"]["actions"][0]["code"], "REVIEW_DUE_HYPOTHESES")
        self.assertEqual(by_id[18]["result"]["dueHypothesisCount"], 1)
        self.assertEqual(by_id[18]["result"]["dueWorkup"][0]["hypothesisId"], "H-PROTOCOL-01")
        self.assertEqual(by_id[18]["result"]["dueWorkup"][0]["factorIds"], ["ROC20"])
        self.assertTrue(by_id[16]["ok"])
        self.assertEqual(by_id[16]["result"]["status"], "falsified")
        self.assertEqual(by_id[17]["result"]["hypotheses"][0]["status"], "falsified")
        self.assertTrue(by_id[19]["ok"])
        self.assertIn("pit_st", by_id[19]["result"]["missing"])
        self.assertTrue(by_id[20]["ok"])
        self.assertGreater(by_id[20]["result"]["totalRows"], 0)
        self.assertFalse(by_id[20]["result"]["appliedToBacktest"])
        self.assertIn("[tdxview-worker] ready", proc.stderr)
        # Worker stdout must only contain protocol JSON, never banners/logs.
        for line in proc.stdout.splitlines():
            self.assertNotIn("[tdxview-worker]", line)


if __name__ == "__main__":
    unittest.main()
