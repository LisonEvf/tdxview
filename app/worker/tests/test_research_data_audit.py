import sys
import unittest
from pathlib import Path

WORKER_DIR = Path(__file__).resolve().parents[1]
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from research_data_audit import build_g0b_audit  # noqa: E402


class ResearchDataAuditTests(unittest.TestCase):
    def test_empty_inventory_does_not_claim_g0b_ready(self) -> None:
        audit = build_g0b_audit({"asOf": "2026-12-18"}, [])
        self.assertFalse(audit["g0bReady"])
        self.assertIn("pit_st", audit["missing"])
        self.assertIn("historical_industry", audit["missing"])
        self.assertEqual(len(audit["items"]), 4)

    def test_present_tables_are_reported_from_inventory(self) -> None:
        rows = [
            {"table": "ref.industry", "rows_current": "10"},
            {"table": "ref.st_status_history", "rows_current": "5"},
            {"table": "ref.delisted_history", "rows_current": "3"},
            {"table": "ref.suspension_history", "rows_current": "2"},
        ]
        audit = build_g0b_audit({"asOf": "2026-12-18"}, rows)
        self.assertTrue(audit["g0bReady"])
        self.assertEqual(audit["missing"], [])


if __name__ == "__main__":
    unittest.main()
