import sys
import tempfile
import unittest
from pathlib import Path

WORKER_DIR = Path(__file__).resolve().parents[1]
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from hypothesis_service import HypothesisError, HypothesisService  # noqa: E402


def _payload(**overrides):
    base = {
        "hypothesisId": "H-TEST-01",
        "title": "测试假设",
        "thesis": "仅用于单元测试的假设，不是结论。",
        "factorIds": ["ROC20"],
        "priorSign": 1,
        "horizon": 5,
        "falsify": ["验证窗 HAC p 的 BH q > 0.10", "验证窗 block bootstrap 下界 <= 0"],
        "nextCheck": "next_snapshot",
    }
    base.update(overrides)
    return base


class HypothesisServiceTests(unittest.TestCase):
    def test_register_list_and_retire_append_only(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            svc = HypothesisService(Path(td) / "hypotheses.jsonl")
            created = svc.register(_payload())
            self.assertEqual(created["status"], "idea")
            self.assertEqual(created["hypothesisId"], "H-TEST-01")
            self.assertEqual(len(svc.list_hypotheses()["hypotheses"]), 1)
            with self.assertRaises(HypothesisError) as ctx:
                svc.register(_payload())
            self.assertEqual(ctx.exception.code, "HYPOTHESIS_EXISTS")
            retired = svc.retire({"hypothesisId": "H-TEST-01", "reason": "test cleanup"})
            self.assertEqual(retired["status"], "retired")
            again = svc.retire({"hypothesisId": "H-TEST-01"})
            self.assertTrue(again["reused"])
            lines = (Path(td) / "hypotheses.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)

    def test_register_requires_falsify_and_valid_fields(self) -> None:
        svc = HypothesisService()
        with self.assertRaises(HypothesisError) as ctx:
            svc.register(_payload(falsify=[]))
        self.assertEqual(ctx.exception.code, "BAD_HYPOTHESIS")
        with self.assertRaises(HypothesisError) as ctx:
            svc.register(_payload(horizon=7))
        self.assertEqual(ctx.exception.code, "BAD_HYPOTHESIS")
        with self.assertRaises(HypothesisError) as ctx:
            svc.register(_payload(priorSign=0))
        self.assertEqual(ctx.exception.code, "BAD_HYPOTHESIS")
        with self.assertRaises(HypothesisError) as ctx:
            svc.register(_payload(hypothesisId="bad id"))
        self.assertEqual(ctx.exception.code, "BAD_HYPOTHESIS_ID")

    def test_generated_id_is_stable_shape(self) -> None:
        svc = HypothesisService()
        record = svc.register(_payload(hypothesisId=""))
        self.assertRegex(record["hypothesisId"], r"^H-\d{8}-\d{6}-[A-F0-9]{4}$")

    def test_tampered_hypothesis_ledger_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "hypotheses.jsonl"
            svc = HypothesisService(path)
            svc.register(_payload())
            path.write_text(path.read_text(encoding="utf-8").replace("测试假设", "被篡改"), encoding="utf-8")
            with self.assertRaises(HypothesisError) as ctx:
                svc.list_hypotheses()
            self.assertEqual(ctx.exception.code, "HYPOTHESIS_CORRUPT")

    def test_due_when_snapshot_advances_or_date_reached(self) -> None:
        svc = HypothesisService()
        svc.register(_payload(createdAsOf="2026-12-18", nextCheck="next_snapshot"))
        self.assertFalse(svc.list_hypotheses(as_of="2026-12-18")["hypotheses"][0]["due"])
        self.assertTrue(svc.list_hypotheses(as_of="2026-12-19")["hypotheses"][0]["due"])
        svc.register(_payload(
            hypothesisId="H-DATED-01", createdAsOf="2026-12-18", nextCheck="2027-01-05",
        ))
        before = svc.list_hypotheses(as_of="2027-01-04")["hypotheses"]
        after = svc.list_hypotheses(as_of="2027-01-05")["hypotheses"]
        self.assertFalse(next(item for item in before if item["hypothesisId"] == "H-DATED-01")["due"])
        self.assertTrue(next(item for item in after if item["hypothesisId"] == "H-DATED-01")["due"])
        svc.retire({"hypothesisId": "H-DATED-01"})
        self.assertFalse(next(
            item for item in svc.list_hypotheses(as_of="2027-01-06")["hypotheses"]
            if item["hypothesisId"] == "H-DATED-01"
        )["due"])

    def test_review_appends_outcome_and_falsified_is_no_longer_due(self) -> None:
        svc = HypothesisService()
        svc.register(_payload(createdAsOf="2026-12-18", nextCheck="next_snapshot"))
        reviewed = svc.review({
            "hypothesisId": "H-TEST-01", "outcome": "falsified",
            "note": "验证窗 bootstrap 下界 <= 0", "evidenceBatchId": "B-test",
        })
        self.assertEqual(reviewed["status"], "falsified")
        self.assertEqual(reviewed["lastReview"]["outcome"], "falsified")
        listed = svc.list_hypotheses(as_of="2027-01-06")["hypotheses"][0]
        self.assertEqual(listed["status"], "falsified")
        self.assertFalse(listed["due"])
        with self.assertRaises(HypothesisError) as ctx:
            svc.review({"hypothesisId": "H-TEST-01", "outcome": "nonsense", "note": "bad"})
        self.assertEqual(ctx.exception.code, "BAD_REVIEW")

    def test_still_open_review_defers_due_until_next_snapshot(self) -> None:
        svc = HypothesisService()
        svc.register(_payload(createdAsOf="2026-12-18", nextCheck="next_snapshot"))
        self.assertTrue(svc.list_hypotheses(as_of="2026-12-19")["hypotheses"][0]["due"])
        svc.review({
            "hypothesisId": "H-TEST-01", "outcome": "still_open",
            "note": "本轮证据不足，等下一快照", "asOf": "2026-12-19",
        })
        same = svc.list_hypotheses(as_of="2026-12-19")["hypotheses"][0]
        next_snapshot = svc.list_hypotheses(as_of="2026-12-20")["hypotheses"][0]
        self.assertFalse(same["due"])
        self.assertTrue(next_snapshot["due"])
        self.assertEqual(same["status"], "idea")

    def test_review_can_set_a_later_next_check(self) -> None:
        svc = HypothesisService()
        svc.register(_payload(createdAsOf="2026-12-18", nextCheck="next_snapshot"))
        svc.review({
            "hypothesisId": "H-TEST-01", "outcome": "still_open", "note": "等月度数据",
            "asOf": "2026-12-19", "nextCheck": "2027-02-01",
        })
        self.assertFalse(svc.list_hypotheses(as_of="2026-12-20")["hypotheses"][0]["due"])
        self.assertTrue(svc.list_hypotheses(as_of="2027-02-01")["hypotheses"][0]["due"])
        with self.assertRaises(HypothesisError) as ctx:
            svc.review({
                "hypothesisId": "H-TEST-01", "outcome": "still_open", "note": "bad date",
                "asOf": "2027-02-01", "nextCheck": "tomorrow",
            })
        self.assertEqual(ctx.exception.code, "BAD_REVIEW")


if __name__ == "__main__":
    unittest.main()
