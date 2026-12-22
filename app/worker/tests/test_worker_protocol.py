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
        ]
        payload = "\n".join(json.dumps(req, ensure_ascii=False) for req in requests) + "\n"
        with tempfile.TemporaryDirectory() as cache_dir:
            env["TDXVIEW_CACHE_DIR"] = cache_dir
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
        self.assertEqual(len(messages), 6)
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
        self.assertIn("[tdxview-worker] ready", proc.stderr)
        # Worker stdout must only contain protocol JSON, never banners/logs.
        for line in proc.stdout.splitlines():
            self.assertNotIn("[tdxview-worker]", line)


if __name__ == "__main__":
    unittest.main()
