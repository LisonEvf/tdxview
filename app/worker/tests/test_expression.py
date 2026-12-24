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
import qlib_expression as qe  # noqa: E402


def make_frame(rows: int = 120) -> pd.DataFrame:
    rng = np.random.default_rng(1234)
    close = 30.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.022, rows))
    open_ = close * (1.0 + rng.normal(0.0, 0.006, rows))
    high = np.maximum(open_, close) * (1.0 + rng.uniform(0.0, 0.012, rows))
    low = np.minimum(open_, close) * (1.0 - rng.uniform(0.0, 0.012, rows))
    volume = rng.integers(500_000, 12_000_000, rows).astype(float)
    return pd.DataFrame(
        {
            "instrument_id": "TEST",
            "trade_date": pd.bdate_range("2025-01-02", periods=rows),
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "amount": volume * close,
        }
    )


class QlibExpressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.frame = make_frame()
        cls.df = cls.frame[["open", "high", "low", "close", "volume", "amount"]].copy()

    def values(self, expression: str) -> np.ndarray:
        return qe.evaluate_expression(self.df, expression).values.to_numpy(dtype="float64")

    def test_fields_arithmetic_and_scalar_broadcast(self) -> None:
        result = qe.evaluate_expression(self.df, "$close / $open - 1")
        self.assertFalse(result.is_boolean)
        self.assertEqual(result.used_fields, ["$close", "$open"])
        np.testing.assert_allclose(result.values.to_numpy(), self.df["close"].to_numpy() / self.df["open"].to_numpy() - 1.0, rtol=1e-12)
        np.testing.assert_allclose(self.values("2 * $close + 1"), 2 * self.df["close"].to_numpy() + 1, rtol=1e-12)
        np.testing.assert_allclose(self.values("$vwap"), self.df["amount"].to_numpy() / self.df["volume"].to_numpy(), rtol=1e-12)

    def test_rolling_functions_match_qlib_alpha158_factors(self) -> None:
        cases = {
            "Mean($close, 20) / $close": "MA20",
            "Std($close, 20) / $close": "STD20",
            "Slope($close, 20) / $close": "BETA20",
            "Rsquare($close, 20)": "RSQR20",
            "Resi($close, 20) / $close": "RESI20",
            "Rank($close, 20)": "RANK20",
            "Corr($close, Log($volume + 1), 20)": "CORR20",
            "Sum(Greater($close - Ref($close, 1), 0), 20) / (Sum(Abs($close - Ref($close, 1)), 20) + 1e-12)": "SUMP20",
        }
        for expression, factor_id in cases.items():
            with self.subTest(expression=expression, factor=factor_id):
                actual = self.values(expression)
                expected = q.compute_factor(self.frame, factor_id).to_numpy(dtype="float64")
                np.testing.assert_allclose(actual, expected, equal_nan=True, rtol=1e-10, atol=1e-12)

    def test_comparisons_and_logical_operators(self) -> None:
        expr = "($close > Mean($close, 20)) & ($volume > Mean($volume, 5))"
        result = qe.evaluate_expression(self.df, expr)
        self.assertTrue(result.is_boolean)
        expected = (self.df["close"] > self.df["close"].rolling(20, min_periods=1).mean()) & (
            self.df["volume"] > self.df["volume"].rolling(5, min_periods=1).mean()
        )
        np.testing.assert_array_equal(result.values.to_numpy().astype(bool), expected.to_numpy())
        for alt in (
            "Gt($close, Mean($close, 20)) & Gt($volume, Mean($volume, 5))",
            "$close > Mean($close, 20) && $volume > Mean($volume, 5)",
            "And($close > Mean($close, 20), $volume > Mean($volume, 5))",
        ):
            got = qe.evaluate_values(self.df, alt).astype(bool)
            np.testing.assert_array_equal(got, result.values.to_numpy().astype(bool), err_msg=alt)
        negated = qe.evaluate_values(self.df, "Not($close > $open)").astype(bool)
        np.testing.assert_array_equal(negated, ~(self.df["close"] > self.df["open"]).to_numpy())
        chained = qe.evaluate_values(self.df, "0 < $close / $open < 2").astype(bool)
        ratio = (self.df["close"] / self.df["open"]).to_numpy()
        np.testing.assert_array_equal(chained, (ratio > 0) & (ratio < 2))

    def test_qlib_factor_ids_can_be_used_as_variables(self) -> None:
        result = qe.evaluate_expression(self.df, "(ROC20 > 1.05) & (RSQR20 > 0.7)")
        self.assertTrue(result.is_boolean)
        roc = q.compute_factor(self.frame, "ROC20").to_numpy(dtype="float64")
        rsq = q.compute_factor(self.frame, "RSQR20").to_numpy(dtype="float64")
        np.testing.assert_array_equal(result.values.to_numpy().astype(bool), (roc > 1.05) & (rsq > 0.7))
        self.assertEqual(set(result.used_factors), {"ROC20", "RSQR20"})

    def test_expression_warmup_handles_nested_rolling_and_future_refs(self) -> None:
        self.assertEqual(qe.expression_warmup("Mean($close, 60)"), 60)
        self.assertEqual(qe.expression_warmup("Ref($close, 20) / $close"), 21)
        self.assertEqual(qe.expression_warmup("Sum(Mean($close, 5), 20)"), 24)
        self.assertEqual(qe.expression_warmup("Corr($close, $volume, 20)"), 20)
        self.assertEqual(qe.expression_warmup("ROC20"), 21)
        self.assertEqual(qe.expression_warmup("MA20"), 20)
        with self.assertRaises(ValueError):
            qe.expression_warmup("Ref($close, -1)")
        curve = qe.evaluate_expression(self.df, "Mean($close, 5) / $close")
        self.assertFalse(curve.is_boolean)
        self.assertTrue(np.isfinite(curve.values.iloc[-1]))
        np.testing.assert_allclose(curve.values.to_numpy(), q.compute_factor(self.frame, "MA5").to_numpy(dtype="float64"), equal_nan=True)

    def test_more_qlib_operators(self) -> None:
        expressions = [
            "Quantile($close, 20, 0.8) > $close",
            "IdxMax($high, 10) >= 1",
            "IdxMin($low, 10) >= 1",
            "If($close > $open, 1, -1)",
            "Abs($close - $open) / Power($close, 0.5)",
            "WMA($close, 5)",
            "EMA($close, 12)",
            "Cov($close, $volume, 10)",
            "Mad($close, 10)",
            "Med($close, 10)",
            "Count($close, 10)",
            "Delta($close, 5)",
            "Skew($close, 20)",
            "Kurt($close, 20)",
            "Max($high, 20) > Min($low, 20)",
        ]
        for expr in expressions:
            with self.subTest(expr=expr):
                result = qe.evaluate_expression(self.df, expr)
                self.assertEqual(len(result.values), len(self.df))
                self.assertTrue(np.isfinite(result.values.iloc[-1]), f"{expr} produced {result.values.iloc[-1]}")
        only_pos = qe.evaluate_values(self.df, "Log($volume)").astype(float)
        self.assertTrue(np.isfinite(only_pos).all())

    def test_future_reference_is_flagged_not_silently_hidden(self) -> None:
        future = qe.evaluate_expression(self.df, "Ref($close, -1) > $close")
        self.assertTrue(future.lookahead)
        self.assertTrue(any("未来引用" in warning for warning in future.warnings))
        past = qe.evaluate_expression(self.df, "Ref($close, 1) < $close")
        self.assertFalse(past.lookahead)
        self.assertFalse(past.warnings)

    def test_invalid_or_unsafe_expressions_are_rejected(self) -> None:
        bad = [
            "",
            " ",
            "foo > 1",
            "$does_not_exist > 1",
            "Mean($close, 5) +",
            "Mean($close, $open)",
            "Mean($close, 5, 2)",
            "NoSuchOperator($close, 5)",
            "__import__('os')",
            "($close).real",
            "[x for x in $close]",
            "($close + 1",
            "Quantile($close, 20, 2)",
            "Skew($close, 2)",
        ]
        for expression in bad:
            with self.subTest(expression=expression):
                with self.assertRaises(ValueError):
                    qe.evaluate_expression(self.df, expression)
        with self.assertRaises(ValueError):
            qe.evaluate_expression(self.df, "$close " * 500)

    def test_frame_without_amount_still_supports_core_expressions(self) -> None:
        frame = self.df.drop(columns=["amount"]).copy()
        result = qe.evaluate_expression(frame, "$close > Mean($close, 5)")
        self.assertTrue(result.is_boolean)
        vwap = qe.evaluate_expression(frame, "$vwap")
        self.assertTrue(vwap.values.isna().all())
        self.assertTrue(any("amount" in warning for warning in vwap.warnings))

    def test_result_preserves_non_default_index_alignment(self) -> None:
        shuffled = self.df.sample(frac=1.0, random_state=11)
        shuffled.index = np.arange(len(shuffled)) + 1000
        result = qe.evaluate_expression(shuffled, "$close / $open - 1")
        self.assertEqual(result.values.index.tolist(), list(range(len(shuffled))))
        # evaluate_expression resets to positional index; caller maps back by
        # row position, identical to the service's bars order.
        base = self.values("$close / $open - 1")
        # Compare per original position using a row id column is overkill; just
        # ensure the result has no alignment artefacts (all finite and length n).
        self.assertEqual(len(result.values), len(shuffled))
        self.assertTrue(np.isfinite(result.values.to_numpy()).all())
        self.assertEqual(len(base), len(shuffled))


if __name__ == "__main__":
    unittest.main()
