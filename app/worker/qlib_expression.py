"""Qlib-compatible daily/period expression evaluator for TDXView.

This module parses a safe subset of Qlib's Python-like expression language with
``ast.parse`` and evaluates it directly over one OHLCV series.  It never calls
Python ``eval``/``exec``, never imports modules from the expression and rejects
attribute/subscript access and unknown identifiers.

Supported
---------
* Fields: ``$open``, ``$high``, ``$low``, ``$close``, ``$volume``, ``$amount``,
  ``$vwap`` (amount / volume).
* Arithmetic/comparison/logical operators (``+ - * / ** %``, comparisons,
  ``& | ~`` and ``And/Or/Not``; ``and/or/not`` are accepted as logical aliases).
* Qlib operators: Abs, Sign, Log, Power, Greater, Less, Gt, Ge, Lt, Le, Eq, Ne,
  And, Or, Not, If, Ref, Mean, Sum, Std, Var, Skew, Kurt, Max, IdxMax, Min,
  IdxMin, Quantile, Med, Mad, Rank, Count, Delta, Slope, Rsquare, Resi, WMA,
  EMA, Corr, Cov.
* TDXView extension: the 158 built-in Alpha158 factor IDs (for example
  ``ROC20``, ``RSQR60``) may be used directly as variables.  They are evaluated
  with the same formula on the current period's bars.

Qlib itself evaluates expressions by translating them to Python objects.  This
implementation follows Qlib's operator semantics (including ``min_periods=1``
rolling windows) but uses the local OHLCV frame and therefore has no Qlib
runtime dependency.
"""
from __future__ import annotations

import ast
import math
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np
import pandas as pd

from qlib_alpha158 import (
    FACTOR_IDS,
    _residual,
    _rsquare,
    _slope,
    compute_factor,
    get_factor_meta,
)

MAX_EXPRESSION_LENGTH = 1000
MAX_EVAL_NODES = 600
_FACTOR_SET = set(FACTOR_IDS)
_FIELD_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
_FIELD_NAMES = ("open", "high", "low", "close", "volume", "amount", "vwap")

_OP_ALIASES: dict[str, str] = {
    "abs": "Abs",
    "sign": "Sign",
    "log": "Log",
    "power": "Power",
    "greater": "Greater",
    "less": "Less",
    "gt": "Gt",
    "ge": "Ge",
    "lt": "Lt",
    "le": "Le",
    "eq": "Eq",
    "ne": "Ne",
    "and": "And",
    "or": "Or",
    "not": "Not",
    "if": "If",
    "ref": "Ref",
    "mean": "Mean",
    "sum": "Sum",
    "std": "Std",
    "var": "Var",
    "skew": "Skew",
    "kurt": "Kurt",
    "max": "Max",
    "idxmax": "IdxMax",
    "min": "Min",
    "idxmin": "IdxMin",
    "quantile": "Quantile",
    "med": "Med",
    "mad": "Mad",
    "rank": "Rank",
    "count": "Count",
    "delta": "Delta",
    "slope": "Slope",
    "rsquare": "Rsquare",
    "resi": "Resi",
    "wma": "WMA",
    "ema": "EMA",
    "corr": "Corr",
    "cov": "Cov",
    "add": "Add",
    "sub": "Sub",
    "mul": "Mul",
    "div": "Div",
}

_OPERATOR_NAMES = set(_OP_ALIASES.values())


@dataclass
class ExpressionResult:
    values: pd.Series
    is_boolean: bool
    used_fields: list[str] = field(default_factory=list)
    used_factors: list[str] = field(default_factory=list)
    used_operators: list[str] = field(default_factory=list)
    lookahead: bool = False
    warnings: list[str] = field(default_factory=list)


class _EvaluationContext:
    def __init__(self, frame: pd.DataFrame):
        self.frame = frame
        self.n = len(frame)
        self.index = pd.RangeIndex(self.n)
        self.used_fields: list[str] = []
        self.used_factors: list[str] = []
        self.used_operators: list[str] = []
        self.lookahead = False
        self.warnings: list[str] = []
        self.factor_cache: dict[str, pd.Series] = {}
        self.field_cache: dict[str, pd.Series] = {}
        self.factor_frame: pd.DataFrame | None = None

    # ---- value normalisation ------------------------------------------------
    def series(self, value: Any) -> pd.Series:
        if isinstance(value, pd.Series):
            if len(value) != self.n:
                raise ValueError("内部错误：表达式序列长度不一致")
            return value
        if isinstance(value, (bool, np.bool_)):
            return pd.Series(np.full(self.n, bool(value), dtype=bool), index=self.index)
        if isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, (bool, np.bool_)):
            return pd.Series(np.full(self.n, float(value), dtype="float64"), index=self.index)
        raise ValueError(f"表达式中的非数值常量或参数不受支持: {type(value).__name__}")

    def numeric(self, value: Any) -> pd.Series:
        series = self.series(value)
        if pd.api.types.is_bool_dtype(series.dtype):
            return series.astype("float64")
        return pd.to_numeric(series, errors="coerce").astype("float64")

    def boolean(self, value: Any) -> pd.Series:
        series = self.series(value)
        if pd.api.types.is_bool_dtype(series.dtype):
            return series
        return series.fillna(0).astype("float64").ne(0)

    @staticmethod
    def scalar(value: Any, name: str = "参数") -> float:
        if isinstance(value, pd.Series):
            if len(value) == 0:
                raise ValueError(f"{name}不能是空序列")
            if value.nunique(dropna=False) != 1:
                raise ValueError(f"{name}必须是常量（不能依赖时间）")
            value = value.iloc[0]
        if isinstance(value, (bool, np.bool_)):
            raise ValueError(f"{name}必须是数字")
        try:
            result = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name}必须是数字") from exc
        if not math.isfinite(result):
            raise ValueError(f"{name}不能是 NaN 或无穷大")
        return result

    def window(self, value: Any, name: str = "窗口") -> int:
        number = self.scalar(value, name)
        rounded = int(round(number))
        if abs(number - rounded) > 1e-9:
            raise ValueError(f"{name}必须是整数")
        return rounded

    def mark_field(self, name: str) -> None:
        if name not in self.used_fields:
            self.used_fields.append(name)

    def mark_factor(self, name: str) -> None:
        if name not in self.used_factors:
            self.used_factors.append(name)

    def mark_operator(self, name: str) -> None:
        if name not in self.used_operators:
            self.used_operators.append(name)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    # ---- data access --------------------------------------------------------
    def field(self, name: str) -> pd.Series:
        name = name.lower()
        if name not in _FIELD_NAMES:
            raise ValueError(
                f"不支持的 Qlib 字段 ${name}；当前可用字段: " + ", ".join("$" + n for n in _FIELD_NAMES)
            )
        self.mark_field(name)
        if name in self.field_cache:
            return self.field_cache[name]
        amount = pd.to_numeric(self.frame["amount"], errors="coerce").astype("float64").reset_index(drop=True) if "amount" in self.frame.columns else pd.Series(np.nan, index=self.index, dtype="float64")
        if name == "vwap":
            volume = pd.to_numeric(self.frame["volume"], errors="coerce").astype("float64")
            series = amount / volume.replace(0, np.nan)
            if amount.isna().all():
                self.warn("当前周期 K 线没有 amount 字段（分钟线原始 amount 为空），$vwap 结果为 NaN。")
        else:
            if name not in self.frame.columns:
                raise ValueError(f"当前行情缺少字段 {name}")
            series = pd.to_numeric(self.frame[name], errors="coerce").astype("float64")
            if name == "amount" and series.isna().all():
                self.warn("当前周期 K 线没有 amount 字段（分钟线原始 amount 为空），$amount 结果为 NaN。")
        series = series.reset_index(drop=True)
        self.field_cache[name] = series
        return series

    def factor(self, name: str) -> pd.Series:
        fid = name.upper()
        self.mark_factor(fid)
        if fid in self.factor_cache:
            return self.factor_cache[fid]
        if self.factor_frame is None:
            frame = pd.DataFrame(
                {
                    "open": self.frame["open"].to_numpy(),
                    "high": self.frame["high"].to_numpy(),
                    "low": self.frame["low"].to_numpy(),
                    "close": self.frame["close"].to_numpy(),
                    "volume": self.frame["volume"].to_numpy(),
                    "amount": self.frame["amount"].to_numpy() if "amount" in self.frame.columns else np.full(self.n, np.nan),
                }
            )
            frame.insert(0, "instrument_id", "EXPR")
            frame.insert(1, "trade_date", pd.date_range("2000-01-01", periods=self.n, freq="min"))
            self.factor_frame = frame
        result = compute_factor(self.factor_frame, fid).reset_index(drop=True).astype("float64")
        self.factor_cache[fid] = result
        return result


def _as_bool(ctx: _EvaluationContext, value: Any) -> pd.Series:
    return ctx.boolean(value)


def _numeric_binary(ctx: _EvaluationContext, a: Any, b: Any, op: Callable[[Any, Any], Any]) -> pd.Series:
    left = ctx.numeric(a)
    right = ctx.numeric(b)
    with np.errstate(all="ignore"):
        result = op(left, right)
    return ctx.series(result).reset_index(drop=True)


def _rolling_apply(ctx: _EvaluationContext, series: pd.Series, window: int, func: Callable[[np.ndarray], float]) -> pd.Series:
    if window < 0:
        raise ValueError("滚动窗口不能为负数（Ref/Delta 的时间偏移除外）")
    if window == 0:
        return series.expanding(min_periods=1).apply(func, raw=True)
    return series.rolling(window, min_periods=1).apply(func, raw=True)


def _weighted_mean(values: np.ndarray) -> float:
    if not np.isfinite(values).any():
        return float("nan")
    # Match Qlib's WMA: weights span the full window, then np.nanmean skips
    # missing observations without re-normalising the remaining weights.
    w = np.arange(1, len(values) + 1, dtype="float64")
    w /= w.sum()
    return float(np.nanmean(w * values))


def _mad(values: np.ndarray) -> float:
    valid = values[np.isfinite(values)]
    if len(valid) == 0:
        return float("nan")
    return float(np.mean(np.abs(valid - valid.mean())))


def _idxmax(values: np.ndarray) -> float:
    valid = np.isfinite(values)
    if not valid.any():
        return float("nan")
    # Qlib's IdxMax returns 1..len(window) (not zero-based).
    return float(np.nanargmax(values) + 1)


def _idxmin(values: np.ndarray) -> float:
    valid = np.isfinite(values)
    if not valid.any():
        return float("nan")
    return float(np.nanargmin(values) + 1)


def _ema_expanding(values: np.ndarray) -> float:
    valid = np.isfinite(values)
    if not valid.any():
        return float("nan")
    a = 1.0 - 2.0 / (1.0 + len(values))
    w = a ** np.arange(len(values), dtype="float64")[::-1]
    return float(np.nansum(w * values) / w.sum())


def _apply_operator(ctx: _EvaluationContext, name: str, args: list[Any]) -> Any:
    """Apply a Qlib operator call to already-evaluated arguments."""
    ctx.mark_operator(name)

    def need(lo: int, hi: int | None = None) -> None:
        if len(args) < lo or (hi is not None and len(args) > hi):
            expected = str(lo) if hi == lo else (f"{lo}–{hi}" if hi is not None else f"至少 {lo}")
            raise ValueError(f"算子 {name} 参数个数错误：需要 {expected} 个，实际 {len(args)} 个")

    if name == "Gt":
        need(2, 2)
        return ctx.numeric(args[0]).gt(ctx.numeric(args[1]))
    if name == "Ge":
        need(2, 2); return ctx.numeric(args[0]).ge(ctx.numeric(args[1]))
    if name == "Lt":
        need(2, 2); return ctx.numeric(args[0]).lt(ctx.numeric(args[1]))
    if name == "Le":
        need(2, 2); return ctx.numeric(args[0]).le(ctx.numeric(args[1]))
    if name == "Eq":
        need(2, 2); return ctx.numeric(args[0]).eq(ctx.numeric(args[1]))
    if name == "Ne":
        need(2, 2); return ctx.numeric(args[0]).ne(ctx.numeric(args[1]))
    if name == "And":
        need(2, 2); return _as_bool(ctx, args[0]) & _as_bool(ctx, args[1])
    if name == "Or":
        need(2, 2); return _as_bool(ctx, args[0]) | _as_bool(ctx, args[1])
    if name == "Not":
        need(1, 1); return ~_as_bool(ctx, args[0])
    if name == "If":
        need(3, 3)
        cond = _as_bool(ctx, args[0])
        left = ctx.series(args[1]).reset_index(drop=True)
        right = ctx.series(args[2]).reset_index(drop=True)
        result = pd.Series(np.where(cond.to_numpy(dtype=bool), left.to_numpy(), right.to_numpy()))
        return result

    if name == "Add":
        need(2, 2); return _numeric_binary(ctx, args[0], args[1], lambda a, b: a + b)
    if name == "Sub":
        need(2, 2); return _numeric_binary(ctx, args[0], args[1], lambda a, b: a - b)
    if name == "Mul":
        need(2, 2); return _numeric_binary(ctx, args[0], args[1], lambda a, b: a * b)
    if name == "Div":
        need(2, 2); return _numeric_binary(ctx, args[0], args[1], lambda a, b: a / b)
    if name == "Power":
        need(2, 2); return _numeric_binary(ctx, args[0], args[1], lambda a, b: np.power(a, b))
    if name in {"Greater", "Less"}:
        need(2, 2)
        func = np.maximum if name == "Greater" else np.minimum
        return _numeric_binary(ctx, args[0], args[1], func)
    if name in {"Abs", "Sign", "Log"}:
        need(1, 1)
        value = ctx.numeric(args[0])
        with np.errstate(all="ignore"):
            if name == "Abs":
                result = value.abs()
            elif name == "Sign":
                result = np.sign(value)
            else:
                result = np.log(value.where(value > 0))
        return pd.Series(result).reset_index(drop=True).astype("float64")

    if name == "Ref":
        need(2, 2)
        s = ctx.numeric(args[0])
        offset = ctx.window(args[1], "Ref 的偏移")
        if offset < 0:
            ctx.lookahead = True
            ctx.warn(f"表达式包含 Ref(..., {offset}) 未来引用；信号/曲线会使用未来数据，仅适合研究，请勿直接作为交易信号。")
        if offset == 0:
            return pd.Series(float(s.iloc[0]) if len(s) else float("nan"), index=s.index, dtype="float64")
        return s.shift(offset)

    if name in {"Mean", "Sum", "Std", "Var", "Skew", "Kurt", "Max", "Min", "Med", "Rank", "Count"}:
        need(2, 2)
        s = ctx.numeric(args[0])
        w = ctx.window(args[1])
        if name == "Skew" and w != 0 and w < 3:
            raise ValueError("Skew 的窗口必须 ≥ 3（或为 0 表示扩展窗口）")
        if name == "Kurt" and w != 0 and w < 4:
            raise ValueError("Kurt 的窗口必须 ≥ 4（或为 0 表示扩展窗口）")
        if w < 0:
            raise ValueError("滚动窗口不能为负数")
        rolling = s.expanding(min_periods=1) if w == 0 else s.rolling(w, min_periods=1)
        method = {
            "Mean": "mean", "Sum": "sum", "Std": "std", "Var": "var", "Skew": "skew",
            "Kurt": "kurt", "Max": "max", "Min": "min", "Med": "median", "Rank": "rank",
            "Count": "count",
        }[name]
        if name == "Rank":
            return rolling.rank(pct=True)
        if name == "Count":
            return rolling.count().astype("float64")
        return getattr(rolling, method)()
    if name in {"IdxMax", "IdxMin"}:
        need(2, 2)
        s = ctx.numeric(args[0])
        w = ctx.window(args[1])
        if w < 0:
            raise ValueError("滚动窗口不能为负数")
        return _rolling_apply(ctx, s, w, _idxmax if name == "IdxMax" else _idxmin)
    if name == "Quantile":
        need(3, 3)
        s = ctx.numeric(args[0])
        w = ctx.window(args[1])
        q = ctx.scalar(args[2], "Quantile 的分位数")
        if not 0 <= q <= 1:
            raise ValueError("Quantile 的分位数必须在 0 到 1 之间")
        if w < 0:
            raise ValueError("滚动窗口不能为负数")
        rolling = s.expanding(min_periods=1) if w == 0 else s.rolling(w, min_periods=1)
        return rolling.quantile(q)
    if name == "Mad":
        need(2, 2)
        s = ctx.numeric(args[0])
        w = ctx.window(args[1])
        if w < 0:
            raise ValueError("滚动窗口不能为负数")
        return _rolling_apply(ctx, s, w, _mad)
    if name == "WMA":
        need(2, 2)
        s = ctx.numeric(args[0])
        w = ctx.window(args[1])
        if w < 0:
            raise ValueError("滚动窗口不能为负数")
        return _rolling_apply(ctx, s, w, _weighted_mean)
    if name == "EMA":
        need(2, 2)
        s = ctx.numeric(args[0])
        raw = ctx.scalar(args[1], "EMA 的窗口/alpha")
        if raw == 0:
            return _rolling_apply(ctx, s, 0, _ema_expanding)
        if 0 < raw < 1:
            return s.ewm(alpha=raw, min_periods=1).mean()
        if raw < 0:
            raise ValueError("EMA 的窗口/alpha 必须 ≥ 0")
        return s.ewm(span=raw, min_periods=1).mean()
    if name == "Delta":
        need(2, 2)
        s = ctx.numeric(args[0])
        offset = ctx.window(args[1])
        if offset < 0:
            ctx.lookahead = True
            ctx.warn("表达式包含 Delta(..., 负数) 未来引用，请检查是否存在前视。")
        return s - s.shift(offset)
    if name in {"Slope", "Rsquare", "Resi"}:
        need(2, 2)
        s = ctx.numeric(args[0])
        w = ctx.window(args[1])
        if w < 0:
            raise ValueError("滚动窗口不能为负数")
        func = {"Slope": _slope, "Rsquare": _rsquare, "Resi": _residual}[name]
        result = _rolling_apply(ctx, s, w, func)
        if name == "Rsquare":
            std = s.expanding(min_periods=1).std() if w == 0 else s.rolling(w, min_periods=1).std()
            result = result.mask(std.abs() < 2e-5, np.nan)
        return result
    if name in {"Corr", "Cov"}:
        need(3, 3)
        left = ctx.numeric(args[0])
        right = ctx.numeric(args[1])
        w = ctx.window(args[2])
        if w < 0:
            raise ValueError("滚动窗口不能为负数")
        left_roll = left.expanding(min_periods=1) if w == 0 else left.rolling(w, min_periods=1)
        return left_roll.corr(right) if name == "Corr" else left_roll.cov(right)
    raise ValueError(f"未实现的 Qlib 算子: {name}")


class _AstEvaluator(ast.NodeVisitor):
    def __init__(self, ctx: _EvaluationContext, tree: ast.Expression):
        self.ctx = ctx
        self.tree = tree

    def evaluate(self) -> Any:
        return self.visit(self.tree.body)

    def generic_visit(self, node: ast.AST) -> Any:
        raise ValueError(
            "表达式包含不支持的语法: "
            + type(node).__name__
            + "（仅支持字段、常量、Qlib 算子调用、算术/比较/逻辑运算）"
        )

    def visit_Constant(self, node: ast.Constant) -> Any:
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node.value, bool):
            return node.value
        raise ValueError("表达式只接受数字或布尔常量")

    def visit_Name(self, node: ast.Name) -> Any:
        if node.id.startswith("FIELD_"):
            return self.ctx.field(node.id[6:])
        upper = node.id.upper()
        if upper in _FACTOR_SET:
            return self.ctx.factor(node.id)
        if node.id in {"True", "False"}:
            return node.id == "True"
        raise ValueError(
            f"未知标识符 {node.id}；字段请写 ${node.id.lower()}，或使用内置 Alpha158 因子 ID（如 ROC20）。"
        )

    def visit_BinOp(self, node: ast.BinOp) -> Any:
        left = self.visit(node.left)
        right = self.visit(node.right)
        if isinstance(node.op, ast.BitAnd):
            self.ctx.mark_operator("And")
            return _as_bool(self.ctx, left) & _as_bool(self.ctx, right)
        if isinstance(node.op, ast.BitOr):
            self.ctx.mark_operator("Or")
            return _as_bool(self.ctx, left) | _as_bool(self.ctx, right)
        if isinstance(node.op, ast.Mod):
            self.ctx.mark_operator("Mod")
            return _numeric_binary(self.ctx, left, right, lambda a, b: a % b)
        if isinstance(node.op, ast.BitXor):
            raise ValueError("不支持按位异或 ^；逻辑请使用 &、|、Not")
        funcs = {
            ast.Add: ("Add", lambda a, b: a + b),
            ast.Sub: ("Sub", lambda a, b: a - b),
            ast.Mult: ("Mul", lambda a, b: a * b),
            ast.Div: ("Div", lambda a, b: a / b),
            ast.Pow: ("Power", lambda a, b: np.power(a, b)),
        }
        for cls, (name, func) in funcs.items():
            if isinstance(node.op, cls):
                self.ctx.mark_operator(name)
                return _numeric_binary(self.ctx, left, right, func)
        raise ValueError(f"不支持的二元运算符: {type(node.op).__name__}")

    def visit_UnaryOp(self, node: ast.UnaryOp) -> Any:
        value = self.visit(node.operand)
        if isinstance(node.op, ast.USub):
            self.ctx.mark_operator("Sub")
            return -self.ctx.numeric(value)
        if isinstance(node.op, ast.UAdd):
            return self.ctx.numeric(value)
        if isinstance(node.op, (ast.Not, ast.Invert)):
            self.ctx.mark_operator("Not")
            return ~_as_bool(self.ctx, value)
        raise ValueError(f"不支持的一元运算符: {type(node.op).__name__}")

    def visit_BoolOp(self, node: ast.BoolOp) -> Any:
        values = [self.visit(value) for value in node.values]
        result = _as_bool(self.ctx, values[0])
        for value in values[1:]:
            if isinstance(node.op, ast.And):
                self.ctx.mark_operator("And")
                result = result & _as_bool(self.ctx, value)
            elif isinstance(node.op, ast.Or):
                self.ctx.mark_operator("Or")
                result = result | _as_bool(self.ctx, value)
            else:
                raise ValueError("不支持的逻辑运算符")
        return result

    def visit_Compare(self, node: ast.Compare) -> Any:
        left = self.visit(node.left)
        result: pd.Series | None = None
        for op, comparator in zip(node.ops, node.comparators):
            right = self.visit(comparator)
            a = self.ctx.numeric(left)
            b = self.ctx.numeric(right)
            if isinstance(op, ast.Gt):
                self.ctx.mark_operator("Gt")
                piece = a.gt(b)
            elif isinstance(op, ast.GtE):
                self.ctx.mark_operator("Ge")
                piece = a.ge(b)
            elif isinstance(op, ast.Lt):
                self.ctx.mark_operator("Lt")
                piece = a.lt(b)
            elif isinstance(op, ast.LtE):
                self.ctx.mark_operator("Le")
                piece = a.le(b)
            elif isinstance(op, ast.Eq):
                self.ctx.mark_operator("Eq")
                piece = a.eq(b)
            elif isinstance(op, ast.NotEq):
                self.ctx.mark_operator("Ne")
                piece = a.ne(b)
            else:
                raise ValueError("不支持的比较运算；请使用 > >= < <= == !=")
            result = piece if result is None else (result & piece)
            left = right
        assert result is not None
        return result

    def visit_IfExp(self, node: ast.IfExp) -> Any:
        cond = _as_bool(self.ctx, self.visit(node.test))
        left = self.ctx.series(self.visit(node.body)).reset_index(drop=True)
        right = self.ctx.series(self.visit(node.orelse)).reset_index(drop=True)
        return pd.Series(np.where(cond.to_numpy(dtype=bool), left.to_numpy(), right.to_numpy()))

    def visit_Call(self, node: ast.Call) -> Any:
        if not isinstance(node.func, ast.Name):
            raise ValueError("只允许直接调用 Qlib 算子（例如 Mean、Ref、Gt），不允许属性/方法调用")
        if node.keywords:
            raise ValueError("Qlib 算子只接受位置参数，不接受关键字参数")
        raw_name = node.func.id
        canonical = _OP_ALIASES.get(raw_name.lower())
        if canonical is None:
            raise ValueError(f"不支持的 Qlib 算子/函数: {raw_name}")
        args = [self.visit(arg) for arg in node.args]
        return _apply_operator(self.ctx, canonical, args)


def _normalise_script(expression: str) -> tuple[str, list[str], list[str], bool]:
    expr = expression.strip()
    if not expr:
        raise ValueError("请输入 Qlib 表达式")
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise ValueError(f"表达式过长（{len(expr)} 字符）；上限为 {MAX_EXPRESSION_LENGTH} 字符")
    # Common JSON/JavaScript-style logical aliases. They map to the low-
    # precedence boolean keywords so `a > b && c > d` behaves as expected;
    # Qlib/Python's native `&`/`|` bind tighter than comparisons and therefore
    # require parentheses around each comparison (matching Qlib semantics).
    prepared = expr.replace("&&", " and ").replace("||", " or ")
    seen_fields: list[str] = []
    seen_factors: list[str] = []
    lookahead_static = False

    def replace_field(match: re.Match[str]) -> str:
        name = match.group(1).lower()
        if name not in _FIELD_NAMES:
            raise ValueError(
                f"不支持的 Qlib 字段 ${match.group(1)}；当前可用字段: " + ", ".join("$" + n for n in _FIELD_NAMES)
            )
        if name not in seen_fields:
            seen_fields.append(name)
        return f"FIELD_{name}"

    prepared = _FIELD_RE.sub(replace_field, prepared)
    # Reject a stray '$' (for example someone writes $close$volume) with a
    # helpful message rather than letting Python produce an obscure SyntaxError.
    if "$" in prepared:
        raise ValueError("表达式中有无法识别的 $ 字段写法；字段应为 $close、$volume 等字母数字名称")
    try:
        tree = ast.parse(prepared, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"表达式语法错误：{exc.msg}（位置 {exc.offset or '?'}）") from exc
    node_count = 0
    for node in ast.walk(tree):
        node_count += 1
        if isinstance(node, ast.Name) and node.id.upper() in _FACTOR_SET:
            name = node.id.upper()
            if name not in seen_factors:
                seen_factors.append(name)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id.lower() in {"ref", "delta"}:
            if len(node.args) >= 2 and isinstance(node.args[1], ast.UnaryOp) and isinstance(node.args[1].op, ast.USub) and isinstance(node.args[1].operand, ast.Constant) and isinstance(node.args[1].operand.value, (int, float)):
                lookahead_static = True
    if node_count > MAX_EVAL_NODES:
        raise ValueError("表达式过于复杂，请拆分为更小的表达式")
    return prepared, seen_fields, seen_factors, lookahead_static


def evaluate_expression(frame: pd.DataFrame, expression: str) -> ExpressionResult:
    """Evaluate one Qlib-style expression on a single-instrument OHLCV frame.

    ``frame`` must contain open/high/low/close/volume; amount is optional.
    Returns an :class:`ExpressionResult` whose ``values`` Series is aligned to
    the frame's positional order (index 0..n-1).
    """
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError("当前周期没有可用于表达式计算的 K 线")
    required = {"open", "high", "low", "close", "volume"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError("表达式计算缺少行情列: " + ", ".join(missing))
    work = frame.reset_index(drop=True).copy()
    ctx = _EvaluationContext(work)
    # Re-validate fields/factors up front.  The visitor also checks these; the
    # early pass yields consistent metadata even if a later operation fails.
    prepared, seen_fields, seen_factors, lookahead_static = _normalise_script(expression)
    for name in seen_fields:
        ctx.mark_field(name)
    for name in seen_factors:
        ctx.mark_factor(name)
    tree = ast.parse(prepared, mode="eval")
    result = _AstEvaluator(ctx, tree).evaluate()
    series = ctx.series(result).reset_index(drop=True)
    # A scalar constant expression (e.g. "1 > 0") becomes a bool Series.
    if pd.api.types.is_bool_dtype(series.dtype):
        is_boolean = True
        numeric = series.astype("float64")
    else:
        numeric = pd.to_numeric(series, errors="coerce").astype("float64")
        is_boolean = False
    numeric = numeric.replace([np.inf, -np.inf], np.nan)
    return ExpressionResult(
        values=numeric,
        is_boolean=is_boolean,
        used_fields=["$" + f for f in ctx.used_fields],
        used_factors=list(ctx.used_factors),
        used_operators=list(ctx.used_operators),
        lookahead=bool(ctx.lookahead or lookahead_static),
        warnings=list(ctx.warnings),
    )


def evaluate_values(frame: pd.DataFrame, expression: str) -> np.ndarray:
    """Convenience helper returning the numeric (0/1 for booleans) array."""
    return evaluate_expression(frame, expression).values.to_numpy(dtype="float64")


_WARMUP_ROLLING_UNARY = {
    "Mean", "Sum", "Std", "Var", "Skew", "Kurt", "Max", "Min", "Med",
    "Rank", "Count", "IdxMax", "IdxMin", "Quantile", "Mad", "WMA",
    "Slope", "Rsquare", "Resi",
}
_WARMUP_ROLLING_PAIR = {"Corr", "Cov"}
_FACTOR_WARMUP_CACHE: dict[str, int] = {}
_FACTOR_WARMUP_STACK: set[str] = set()


def _warmup_constant(node: ast.AST) -> int | float | None:
    """Best-effort literal numeric evaluation for a window/offset argument."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _warmup_constant(node.operand)
        if value is None:
            return None
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
        left = _warmup_constant(node.left)
        right = _warmup_constant(node.right)
        if left is None or right is None:
            return None
        try:
            with np.errstate(all="ignore"):
                if isinstance(node.op, ast.Add):
                    return left + right
                if isinstance(node.op, ast.Sub):
                    return left - right
                if isinstance(node.op, ast.Mult):
                    return left * right
                if isinstance(node.op, ast.Div):
                    return left / right
                return left ** right
        except (ArithmeticError, ValueError, OverflowError):
            return None
    return None


def _factor_warmup(fid: str) -> int:
    fid = fid.upper()
    if fid in _FACTOR_WARMUP_CACHE:
        return _FACTOR_WARMUP_CACHE[fid]
    if fid in _FACTOR_WARMUP_STACK:
        return 1
    _FACTOR_WARMUP_STACK.add(fid)
    try:
        meta = get_factor_meta(fid)
        expression = meta.get("expression")
        value = expression_warmup(expression) if expression else max(1, int(meta.get("window") or 1))
    finally:
        _FACTOR_WARMUP_STACK.discard(fid)
    _FACTOR_WARMUP_CACHE[fid] = max(1, int(value))
    return _FACTOR_WARMUP_CACHE[fid]


def expression_warmup(expression: str) -> int:
    """Minimum number of rows needed for a full-window value (first valid row = warmup - 1).

    The evaluator itself follows Qlib's ``min_periods=1`` semantics. Research
    factors that opt into full-window warmup use this helper to mask earlier
    rows per instrument. It understands nested rolling calls and references
    to Alpha158 factor IDs. ``window=0`` (expanding) adds no finite warmup.
    """
    prepared, _fields, _factors, lookahead_static = _normalise_script(expression)
    if lookahead_static:
        raise ValueError("表达式包含未来引用，不能登记为因子")
    tree = ast.parse(prepared, mode="eval")

    def walk(node: ast.AST) -> int:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant):
            return 1
        if isinstance(node, ast.Name):
            name = node.id.upper()
            if name in _FACTOR_SET:
                return _factor_warmup(name)
            return 1
        if isinstance(node, ast.BinOp):
            return max(walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp):
            return walk(node.operand)
        if isinstance(node, ast.BoolOp):
            return max((walk(v) for v in node.values), default=1)
        if isinstance(node, ast.Compare):
            return max([walk(node.left), *[walk(c) for c in node.comparators]])
        if isinstance(node, ast.IfExp):
            return max(walk(node.test), walk(node.body), walk(node.orelse))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            name = _OP_ALIASES.get(node.func.id.lower())
            if name is None:
                raise ValueError(f"不支持的 Qlib 算子/函数: {node.func.id}")
            args = [walk(arg) for arg in node.args]
            base = max(args, default=1)
            if name in {"Ref", "Delta"}:
                value = _warmup_constant(node.args[1]) if len(node.args) >= 2 else None
                if value is None:
                    raise ValueError(f"{name} 的偏移必须是常数")
                if value < 0:
                    raise ValueError("表达式包含未来引用")
                return args[0] + int(math.ceil(value))
            if name in _WARMUP_ROLLING_UNARY or name in _WARMUP_ROLLING_PAIR or name == "EMA":
                idx = 2 if name in _WARMUP_ROLLING_PAIR else 1
                value = _warmup_constant(node.args[idx]) if len(node.args) > idx else None
                if value is None:
                    raise ValueError(f"{name} 的窗口必须是常数")
                if value < 0:
                    raise ValueError("滚动窗口不能为负数")
                if name == "EMA":
                    if 0 < value < 1 or value == 0:
                        return base
                    return base + int(math.ceil(value)) - 1
                if value == 0:
                    return base
                if name in _WARMUP_ROLLING_PAIR:
                    return max(args[0], args[1]) + int(math.ceil(value)) - 1
                return args[0] + int(math.ceil(value)) - 1
            return base
        if isinstance(node, ast.Attribute) or isinstance(node, ast.Subscript):
            raise ValueError("表达式包含不支持的语法")
        return 1

    return max(1, int(walk(tree)))


__all__ = [
    "MAX_EXPRESSION_LENGTH",
    "ExpressionResult",
    "evaluate_expression",
    "evaluate_values",
    "expression_warmup",
]
