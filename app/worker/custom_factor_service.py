"""User-defined formulaic factors: immutable registry and safe panel evaluation.

Definitions live under the app's writable user-data directory, not in the
read-only warehouse.  This module only evaluates the existing Qlib-style
expression subset; it never executes Python expressions or imports code from a
formula.
"""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from qlib_expression import evaluate_expression, expression_warmup

_ID_RE = re.compile(r"^OF_[A-Z0-9_]{2,40}$")
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_VALID_HORIZONS = {1, 5, 10, 20, 40}
_SEED = 20261218
_WARMUP_MODE = "full"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _validation_frame(rows: int) -> pd.DataFrame:
    """Deterministic OHLCV frame used only to validate a formula's shape."""
    rng = np.random.default_rng(_SEED)
    close = 30.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.018, rows))
    open_ = close * (1.0 + rng.normal(0.0, 0.006, rows))
    high = np.maximum(open_, close) * (1.0 + rng.uniform(0.0, 0.012, rows))
    low = np.minimum(open_, close) * (1.0 - rng.uniform(0.0, 0.012, rows))
    volume = rng.integers(500_000, 12_000_000, rows).astype(float)
    return pd.DataFrame(
        {
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "amount": volume * close,
        }
    )


class CustomFactorService:
    def __init__(self, registry_dir: str | Path | None):
        self.registry_dir = Path(registry_dir) if registry_dir else None
        self.registry_path = self.registry_dir / "registry.json" if self.registry_dir else None
        if self.registry_dir:
            self.registry_dir.mkdir(parents=True, exist_ok=True)
        self._memory: dict[str, Any] = self._fresh()

    @staticmethod
    def _fresh() -> dict[str, Any]:
        return {"version": 1, "factors": []}

    def _read(self) -> dict[str, Any]:
        if self.registry_path is None or not self.registry_path.exists():
            return deepcopy(self._memory)
        try:
            raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("factors"), list):
                raise ValueError("registry shape invalid")
            raw.setdefault("version", 1)
            return raw
        except Exception as exc:  # noqa: BLE001 - never overwrite a broken registry
            raise ValueError(f"自研因子注册表无法读取，未覆盖原文件：{exc}") from exc

    def _write(self, registry: dict[str, Any]) -> None:
        if self.registry_path is None:
            self._memory = registry
            return
        text = json.dumps(registry, ensure_ascii=False, allow_nan=False, indent=2)
        tmp = self.registry_path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.registry_path)

    def list_factors(self) -> dict[str, Any]:
        factors = deepcopy(self._read()["factors"])
        return {"count": len(factors), "factors": factors}

    def get(self, factor_key: str) -> dict[str, Any]:
        key = str(factor_key or "").strip()
        for record in self._read()["factors"]:
            if record.get("factorKey") == key:
                return deepcopy(record)
        raise KeyError(f"未知自研因子：{key or '(空)'}；请使用完整的 id@version，例如 OF_x@0.1.0")

    def meta(self, factor_key: str) -> dict[str, Any]:
        record = self.get(factor_key)
        return {
            "id": record["factorKey"],
            "factorKey": record["factorKey"],
            "base": "CUSTOM",
            "window": None,
            "title": record["name"],
            "category": "custom",
            "description": record.get("hypothesis") or "",
            "expression": record["formula"],
            "source": "custom",
            "version": record["version"],
            "formulaHash": record["formulaHash"],
            "warmup": record["warmup"],
            "priorSign": record["priorSign"],
            "horizon": record["horizon"],
        }

    def _validate_record(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("参数必须是对象")
        fid = str(payload.get("id") or "").strip().upper()
        if not _ID_RE.fullmatch(fid):
            raise ValueError("自研因子 id 必须以 OF_ 开头，只含大写字母/数字/下划线（长度 5–43）")
        version = str(payload.get("version") or "").strip()
        if not _VERSION_RE.fullmatch(version):
            raise ValueError("version 必须是 x.y.z 形式的语义化版本，例如 0.1.0")
        formula = str(payload.get("formula") or "").strip()
        if not formula:
            raise ValueError("公式不能为空")
        name = str(payload.get("name") or fid).strip()[:120]
        hypothesis = str(payload.get("hypothesis") or "").strip()[:1000]
        try:
            prior_sign = int(payload.get("priorSign"))
        except (TypeError, ValueError) as exc:
            raise ValueError("priorSign 必须是 +1 或 -1") from exc
        if prior_sign not in (-1, 1):
            raise ValueError("priorSign 必须是 +1 或 -1")
        try:
            horizon = int(payload.get("horizon", 5))
        except (TypeError, ValueError) as exc:
            raise ValueError("horizon 必须是允许的交易日数") from exc
        if horizon not in _VALID_HORIZONS:
            raise ValueError("horizon 仅支持 1/5/10/20/40")

        try:
            warmup = int(expression_warmup(formula))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"公式无效：{exc}") from exc
        if warmup > 720:
            raise ValueError("warmup 超过 720 个交易日，当前仓库不足以评价")
        rows = max(160, min(900, warmup + 20))
        try:
            result = evaluate_expression(_validation_frame(rows), formula)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"公式无效：{exc}") from exc
        if result.lookahead:
            raise ValueError("公式包含未来引用（负向 Ref/Delta），不能登记为因子")
        if result.is_boolean:
            raise ValueError("因子必须是数值表达式，不能是布尔条件")
        values = pd.to_numeric(result.values, errors="coerce").to_numpy(dtype="float64")
        finite = values[np.isfinite(values)]
        if len(finite) == 0:
            raise ValueError("公式在验证样本上没有有限值")
        if np.nanmax(finite) - np.nanmin(finite) <= 1e-15:
            raise ValueError("公式在验证样本上是常数列")
        # Canonicalise whitespace through the same parser used by evaluation.
        canonical = " ".join(formula.split())
        formula_hash = hashlib.sha256(
            json.dumps(
                {"formula": canonical, "warmupMode": _WARMUP_MODE},
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        factor_key = f"{fid}@{version}"
        return {
            "id": fid,
            "version": version,
            "factorKey": factor_key,
            "name": name,
            "hypothesis": hypothesis,
            "formula": canonical,
            "formulaHash": formula_hash,
            "priorSign": prior_sign,
            "horizon": horizon,
            "warmup": warmup,
            "warmupMode": _WARMUP_MODE,
            "createdAt": _now(),
        }

    def register(self, payload: dict[str, Any]) -> dict[str, Any]:
        record = self._validate_record(payload)
        registry = self._read()
        for existing in registry["factors"]:
            if existing.get("factorKey") == record["factorKey"]:
                stable = ("factorKey", "formula", "formulaHash", "priorSign", "horizon", "warmup", "warmupMode")
                if all(existing.get(k) == record.get(k) for k in stable):
                    return {"record": existing, "created": False, "reused": True}
                raise ValueError("该自研因子版本已存在但定义不同；请提升 version，不能原地改写历史定义")
        registry["factors"].append(record)
        self._write(registry)
        return {"record": record, "created": True, "reused": False}

    def evaluate_series(self, frame: pd.DataFrame, factor_key: str) -> pd.Series:
        record = self.get(factor_key)
        result = evaluate_expression(frame, record["formula"])
        if result.lookahead:
            raise ValueError("自研因子公式包含未来引用，拒绝评价")
        if result.is_boolean:
            raise ValueError("自研因子公式返回布尔值，不能作为因子")
        values = pd.to_numeric(result.values, errors="coerce").astype("float64").reset_index(drop=True)
        values = values.replace([np.inf, -np.inf], np.nan)
        warmup = int(record.get("warmup") or 1)
        if warmup > 1:
            values.iloc[: min(warmup - 1, len(values))] = np.nan
        return values

    def evaluate_panel(self, full_frame: pd.DataFrame, factor_key: str) -> pd.Series:
        record = self.get(factor_key)
        if not isinstance(full_frame, pd.DataFrame) or full_frame.empty:
            raise ValueError("自研因子求值缺少面板数据")
        required = {"instrument_id", "trade_date", "open", "high", "low", "close", "volume"}
        missing = sorted(required - set(full_frame.columns))
        if missing:
            raise ValueError("自研因子求值缺列: " + ", ".join(missing))
        out = pd.Series(np.nan, index=full_frame.index, dtype="float64")
        for _, group in full_frame.groupby("instrument_id", sort=False):
            out.loc[group.index] = self.evaluate_series(group, record["factorKey"]).to_numpy()
        return out
