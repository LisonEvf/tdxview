import json
import sys
import tempfile
import unittest
from pathlib import Path

WORKER_DIR = Path(__file__).resolve().parents[1]
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from data_service import DataService
from factor_service import FactorService
from research_p2 import ResearchP2Error, StrictResearchService


class StrictResearchP2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.ds = DataService(str(Path(__file__).resolve().parents[3] / "data" / "warehouse" / "2026_12_parquet"))
        cls.factors = FactorService(cls.ds, root / "factor-cache")
        cls.svc = StrictResearchService(cls.factors, root / "factor-research" / "v2", root / "factor-research" / "ledger.json")
        cls.batch_id = ""

    @classmethod
    def tearDownClass(cls) -> None:
        cls.ds.close()
        cls.tmp.cleanup()

    def test_01_screen_only_uses_train_validation_and_is_idempotent(self) -> None:
        result = self.svc.screen({"factors": ["ROC20"], "window": 240, "requireTradability": True, "hypothesisId": "H-P2-TEST-01"})
        self.assertEqual(result["counts"]["evaluated"], 1)
        self.assertEqual(result["counts"]["screened"], 1)
        self.assertEqual(result["params"]["hypothesisId"], "H-P2-TEST-01")
        self.assertEqual(result["counts"]["tradabilityShadowPassed"], 1)
        self.assertIn("entryConstrainedExcess", [c["key"] for c in result["candidates"][0]["gate"]["checks"]])
        self.assertEqual(result["candidates"][0]["gate"]["totalChecks"], 11)
        self.assertNotIn("holdout", json.dumps(result, ensure_ascii=False).lower())
        self.assertEqual(set(result["split"]), {"window", "purgeDays", "train", "validation", "note"})
        self.assertNotIn("holdoutBacktest", json.dumps(result, ensure_ascii=False))
        stats = result["candidates"][0]["validationStats"]
        self.assertEqual(stats["days"], result["split"]["validation"]["days"])
        self.assertIn("hac", stats)
        self.assertIn("bootstrap", stats)
        self.assertIsNotNone(stats["bhQ"])
        type(self).batch_id = result["batchId"]
        brief = self.svc.brief()
        self.assertEqual(brief["latest"]["batchId"], self.batch_id)
        self.assertEqual(brief["actions"][0]["code"], "FREEZE")
        memory = self.svc.memory()
        self.assertEqual(memory["count"], 1)
        self.assertIn("single|ROC20:+1", memory["hypotheses"][0]["hypothesisKey"])
        before = len(self.svc._events())
        again = self.svc.screen({"factors": ["ROC20"], "window": 240, "requireTradability": True, "hypothesisId": "H-P2-TEST-01"})
        self.assertTrue(again["reused"])
        self.assertEqual(len(self.svc._events()), before)
        self.assertEqual([e["type"] for e in self.svc._events()], ["batch_registered", "batch_screened"])

    def test_02_freeze_is_immutable(self) -> None:
        frozen = self.svc.freeze({"batchId": self.batch_id})
        self.assertFalse(frozen["reused"])
        self.assertEqual(frozen["candidateIds"], ["single:ROC20:+1"])
        same = self.svc.freeze({"batchId": self.batch_id, "candidateIds": ["single:ROC20:+1"]})
        self.assertTrue(same["reused"])
        self.assertEqual(self.svc.brief()["actions"][0]["code"], "READY_TO_REVEAL")
        with self.assertRaises(ResearchP2Error) as ctx:
            self.svc.freeze({"batchId": self.batch_id, "candidateIds": []})
        self.assertEqual(ctx.exception.code, "BATCH_ALREADY_FROZEN")

    def test_03_reveal_consumes_snapshot_and_is_reused(self) -> None:
        revealed = self.svc.reveal({"batchId": self.batch_id})
        self.assertEqual(revealed["stage"], "revealed")
        self.assertFalse(revealed["reused"])
        self.assertEqual(revealed["counts"]["evaluated"], 1)
        self.assertIn(revealed["candidates"][0]["status"], {"research_candidate", "rejected"})
        self.assertTrue(all(c["maxGrade"] == "research_candidate" for c in revealed["candidates"]))
        before = len(self.svc._events())
        again = self.svc.reveal({"batchId": self.batch_id})
        self.assertTrue(again["reused"])
        self.assertEqual(len(self.svc._events()), before)
        status = self.svc.holdout_status()
        self.assertTrue(status["consumed"])
        self.assertEqual(status["reason"], "strict_reveal")
        self.assertIn(self.svc.brief()["actions"][0]["code"], {"REVIEW_CANDIDATE", "NO_CANDIDATE_REVEALED"})
        self.assertEqual(self.svc.memory()["rejectedCount"], 1)
        self.assertTrue(self.svc.memory()["doNotRepeat"])

    def test_04_second_batch_on_consumed_snapshot_is_rejected(self) -> None:
        second = self.svc.screen({
            "factors": ["CORR20"], "window": 240,
            "maxBhQ": 1.0, "minBootstrapLower": -1.0,
        })
        self.svc.freeze({"batchId": second["batchId"]})
        with self.assertRaises(ResearchP2Error) as ctx:
            self.svc.reveal({"batchId": second["batchId"]})
        self.assertEqual(ctx.exception.code, "HOLDOUT_CONSUMED")


class StrictResearchP2IntegrityTests(unittest.TestCase):
    def test_tampered_evidence_chain_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            svc = StrictResearchService(None, td)
            svc._append("batch_registered", "B-test", {"manifest": {"x": 1}})
            path = Path(td) / "events.jsonl"
            lines = path.read_text(encoding="utf-8").splitlines()
            event = json.loads(lines[0])
            event["payload"]["manifest"]["x"] = 999
            lines[0] = json.dumps(event, ensure_ascii=False)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            with self.assertRaises(ResearchP2Error) as ctx:
                svc._events()
            self.assertEqual(ctx.exception.code, "EVIDENCE_CORRUPT")

    def test_legacy_round_marks_snapshot_consumed(self) -> None:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from research_p2 import StrictResearchService as S

        with tempfile.TemporaryDirectory() as td:
            legacy = Path(td) / "ledger.json"
            legacy.write_text(json.dumps({"rounds": [{"asOf": "2026-12-18"}]}), encoding="utf-8")
            svc = S(None, Path(td) / "v2", legacy)
            self.assertTrue(svc._legacy_consumed("2026-12-18"))
            self.assertFalse(svc._legacy_consumed("2027-01-01"))


class StrictResearchP2CombinationTests(unittest.TestCase):
    def test_combination_can_be_screened_frozen_and_revealed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ds = DataService(str(Path(__file__).resolve().parents[3] / "data" / "warehouse" / "2026_12_parquet"))
            try:
                factors = FactorService(ds, root / "factor-cache")
                svc = StrictResearchService(factors, root / "factor-research" / "v2", root / "factor-research" / "ledger.json")
                strict = svc.screen({"factors": ["CORR20", "CORD20"], "window": 240})
                self.assertEqual(strict["counts"]["screened"], 0)
                self.assertTrue(all(
                    "multiplicity" in c["gate"]["failed"] or "bootstrapLower" in c["gate"]["failed"]
                    for c in strict["candidates"]
                ))
                # This lifecycle test exercises combinations independent of the
                # statistical gate; production defaults are covered elsewhere.
                screen = svc.screen({
                    "factors": ["CORR20", "CORD20"], "window": 240,
                    "maxBhQ": 1.0, "minBootstrapLower": -1.0,
                })
                combos = [c for c in screen["candidates"] if c["kind"] == "combination"]
                self.assertEqual(len(combos), 1)
                self.assertEqual(combos[0]["id"], "combo:CORR20+CORD20")
                self.assertEqual(combos[0]["status"], "screened")
                self.assertEqual(combos[0]["members"][0]["weight"], 0.5)
                self.assertIsNotNone(screen.get("pbo"))
                self.assertIsNotNone(screen.get("cpcv"))
                self.assertIsNotNone(screen.get("tradabilityExposure"))
                self.assertFalse(screen["tradabilityExposure"]["appliedToBacktest"])
                self.assertIn("validationBacktestEntryConstrained", screen["candidates"][0])
                self.assertIn("validationBacktestEntryExitStress", screen["candidates"][0])
                self.assertIn("validationBacktestExitDelayed1d", screen["candidates"][0])
                self.assertIn("validationBacktestExitDelayed", screen["candidates"][0])
                self.assertIn("tradabilityShadow", screen["candidates"][0])
                self.assertIn("tradabilitySelected", screen["candidates"][0]["validationBacktest"])
                self.assertIn("unknownNameSelected", screen["candidates"][0]["validationBacktest"]["tradabilitySelected"])
                self.assertIn("dsr", screen["candidates"][0]["validationStats"])
                frozen = svc.freeze({"batchId": screen["batchId"]})
                self.assertEqual(frozen["candidateIds"], [c["id"] for c in screen["candidates"] if c["status"] == "screened"])
                revealed = svc.reveal({"batchId": screen["batchId"]})
                combo_result = next(c for c in revealed["candidates"] if c["id"] == combos[0]["id"])
                self.assertEqual(combo_result["kind"], "combination")
                self.assertIn("holdout", combo_result)
                self.assertIn("holdoutStats", combo_result)
                self.assertIn("dsr", combo_result["holdoutStats"])
                self.assertIn(combo_result["status"], {"research_candidate", "rejected"})
            finally:
                ds.close()


if __name__ == "__main__":
    unittest.main()
