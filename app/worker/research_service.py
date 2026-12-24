"""Deterministic auto factor research (P0/P1).

A research round does four things on a frozen warehouse snapshot:

1. split the recent valid dates into train / validation / locked holdout
   (with a purge gap around the label horizon);
2. screen a user-selectable pool of Alpha158 and/or registered custom factors
   (direction learned on train only) and generate simple equal-weight rank
   combinations from the best training candidates;
3. evaluate both kinds on validation and holdout against a hard gate;
4. append the round and its candidates to a small persistent research
   ledger.  Repeating the same snapshot + parameters is idempotent.

Inputs use the corrected research panel (PIT daily amount top N + HFQ), and a
round key includes the data version and factor-definition fingerprints.  The
LLM is deliberately not involved here.  Everything numeric and every
acceptance decision is deterministic; optional LLM hypothesis generation can
be layered on later by feeding expressions through the same evaluator.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
import uuid
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from data_service import RESEARCH_DATA_VERSION, _f
from qlib_alpha158 import QLIB_VERSION

# A deliberately small but diverse first-round pool.  All IDs are ordinary
# Alpha158 factors; users can pass their own list (up to 40 IDs) instead.
DEFAULT_RESEARCH_FACTORS = [
    "KMID", "KLEN", "KUP", "KLOW",
    "ROC5", "ROC20", "ROC60", "RANK20", "RSV20", "SUMP20",
    "MA20", "MA60", "BETA20", "RSQR20", "CORR20", "RESI20",
    "STD5", "STD20", "STD60", "VSTD20", "WVMA20", "CORD20",
    "CNTP20", "VMA20", "VSUMP20", "VWAP0",
]

DEFAULT_RESEARCH_PARAMS = {
    "horizon": 5,
    "window": 240,
    "trainRatio": 0.5,
    "validationRatio": 0.25,
    "universeSize": 300,
    "costBps": 20.0,
    "topPct": 0.2,
    "maxCombinations": 12,
    "comboSeedCount": 5,
    "minTrainIc": 0.01,
    "minTrainIcir": 0.05,
    "minValidationIc": 0.01,
    "minValidationIcir": 0.05,
    "minHoldoutIc": 0.005,
    "minCoverage": 0.5,
    "maxCorrelation": 0.8,
}
_VALID_HORIZONS = {1, 5, 10, 20, 40}
_VALID_TOP_PCT = {0.1, 0.2, 0.3, 0.5}
_LEDGER_VERSION = 1
_MAX_ROUNDS_KEPT = 16
_MAX_LEDGER_BYTES = 8 * 1024 * 1024


def _num(value: Any, digits: int = 10) -> float | None:
    """Finite JSON-friendly float or None."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, digits)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _timestamp(value: Any) -> pd.Timestamp:
    return pd.Timestamp(value)


def _date_str(value: Any) -> str:
    return pd.Timestamp(value).strftime("%Y-%m-%d")


def _rank_corr_by_date(frame: pd.DataFrame) -> pd.Series:
    """Same daily Spearman IC convention as FactorService._rank_corr_by_date."""
    if frame.empty:
        return pd.Series(dtype="float64")
    ev = frame[["trade_date", "_factor", "_label"]].replace([np.inf, -np.inf], np.nan).dropna().copy()
    if ev.empty:
        return pd.Series(dtype="float64")
    counts = ev.groupby("trade_date")["_factor"].transform("size")
    ev = ev[counts >= 20].copy()
    if ev.empty:
        return pd.Series(dtype="float64")
    ev["_fr"] = ev.groupby("trade_date")["_factor"].rank(method="average")
    ev["_lr"] = ev.groupby("trade_date")["_label"].rank(method="average")
    out: dict[pd.Timestamp, float] = {}
    for dt, group in ev.groupby("trade_date", sort=True):
        if group["_factor"].nunique() < 2 or group["_label"].nunique() < 2:
            continue
        value = group["_fr"].corr(group["_lr"])
        if value is not None and math.isfinite(float(value)):
            out[pd.Timestamp(dt)] = float(value)
    return pd.Series(out, dtype="float64").sort_index()


def _segment_metrics(ic: pd.Series, dates: list[pd.Timestamp], direction: int = 1) -> dict[str, Any]:
    """IC statistics on a date segment (direction +1 or -1 applied)."""
    values = ic.reindex(dates).dropna().to_numpy(dtype="float64") * float(direction)
    n = int(len(values))
    if n == 0:
        return {"days": 0, "icMean": None, "icStd": None, "icir": None, "icWinRate": None, "tStat": None}
    mean = float(np.mean(values))
    std = float(np.std(values, ddof=1)) if n > 1 else float("nan")
    icir = mean / std if math.isfinite(std) and std > 1e-15 else None
    t_stat = mean / std * math.sqrt(n) if math.isfinite(std) and std > 1e-15 else None
    return {
        "days": n,
        "icMean": _num(mean),
        "icStd": _num(std),
        "icir": _num(icir),
        "icWinRate": _num(float(np.mean(values > 0))),
        "tStat": _num(t_stat),
    }


def _check(key: str, label: str, value: float | None, threshold: float | None, op: str = ">=") -> dict[str, Any]:
    passed = False
    if value is not None:
        if threshold is None:
            passed = True
        elif op == ">=":
            passed = value >= threshold
        elif op == ">":
            passed = value > threshold
        elif op == "<=":
            passed = value <= threshold
        elif op == "<":
            passed = value < threshold
    return {
        "key": key,
        "label": label,
        "value": _num(value, 8) if value is not None else None,
        "threshold": _num(threshold, 8) if threshold is not None else None,
        "op": op,
        "passed": bool(passed),
    }


def _metric_from_checks(checks: list[dict[str, Any]], key: str) -> float | None:
    for item in checks:
        if item["key"] == key:
            return item.get("value")
    return None


class ResearchService:
    def __init__(self, factors: Any, ledger_dir: str | Path | None = None):
        self.factors = factors
        self.ledger_dir = Path(ledger_dir) if ledger_dir else None
        if self.ledger_dir is not None:
            self.ledger_dir.mkdir(parents=True, exist_ok=True)
        self._memory_ledger: dict[str, Any] = self._fresh_ledger()
        self._last_round: dict[str, Any] | None = None

    # ------------------------------------------------------------------
    # Ledger helpers
    # ------------------------------------------------------------------
    def _fresh_ledger(self) -> dict[str, Any]:
        return {
            "version": _LEDGER_VERSION,
            "createdAt": _now(),
            "updatedAt": _now(),
            "roundCount": 0,
            "totalTrials": 0,
            "rounds": [],
        }

    def _ledger_path(self) -> Path | None:
        return self.ledger_dir / "ledger.json" if self.ledger_dir else None

    def _read_ledger(self) -> dict[str, Any]:
        path = self._ledger_path()
        if path is None or not path.exists():
            return deepcopy(self._memory_ledger) if path is None else self._fresh_ledger()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("rounds"), list):
                raise ValueError("ledger shape invalid")
            raw.setdefault("roundCount", len(raw["rounds"]))
            raw.setdefault("totalTrials", sum(int(r.get("counts", {}).get("evaluated", 0)) for r in raw["rounds"]))
            return raw
        except Exception as exc:  # noqa: BLE001 - keep the original file untouched
            raise ValueError(f"研究台账无法读取，未覆盖原文件：{exc}") from exc

    def _write_ledger(self, ledger: dict[str, Any]) -> None:
        ledger["updatedAt"] = _now()
        path = self._ledger_path()
        if path is None:
            self._memory_ledger = ledger
            return
        data = json.dumps(ledger, ensure_ascii=False, allow_nan=False, default=str)
        if len(data.encode("utf-8")) > _MAX_LEDGER_BYTES:
            # Drop oldest detail but keep round summaries in an extra key?  The
            # 16-round cap makes this practically unreachable; fail visibly.
            raise ValueError("研究台账超过大小上限，请先归档旧台账文件")
        tmp = path.with_suffix(".tmp")
        tmp.write_text(data, encoding="utf-8")
        tmp.replace(path)

    def _append_event(self, event: dict[str, Any]) -> None:
        if self.ledger_dir is None:
            return
        try:
            with (self.ledger_dir / "events.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False, allow_nan=False, default=str) + "\n")
        except OSError:
            # Events are an audit convenience; the ledger itself is authoritative.
            pass

    @staticmethod
    def _round_summary(round_result: dict[str, Any]) -> dict[str, Any]:
        counts = round_result.get("counts", {})
        leader = round_result.get("leader") or None
        return {
            "id": round_result.get("id"),
            "createdAt": round_result.get("createdAt"),
            "dataAsOf": round_result.get("asOf"),
            "roundKey": round_result.get("roundKey"),
            "params": round_result.get("params"),
            "gatePassed": counts.get("gatePassed", 0),
            "evaluated": counts.get("evaluated", 0),
            "singleCount": counts.get("singleCount", 0),
            "combinationCount": counts.get("combinationCount", 0),
            "trialCount": counts.get("totalTrials", 0),
            "decision": round_result.get("decision"),
            "stopReason": round_result.get("stopReason"),
            "leader": (
                {
                    "id": leader.get("id"),
                    "name": leader.get("name"),
                    "kind": leader.get("kind"),
                    "validationIc": leader.get("validation", {}).get("icMean"),
                    "validationIcir": leader.get("validation", {}).get("icir"),
                    "holdoutIc": leader.get("holdout", {}).get("icMean"),
                }
                if isinstance(leader, dict) else None
            ),
        }

    def defaults(self) -> dict[str, Any]:
        return {"factors": list(DEFAULT_RESEARCH_FACTORS), **deepcopy(DEFAULT_RESEARCH_PARAMS)}

    def _factor_fingerprints(self, factors: list[str]) -> list[dict[str, Any]]:
        fingerprints = []
        for fid in factors:
            meta = self.factors.factor_meta(fid)
            if meta.get("source") == "custom":
                fingerprints.append(
                    {"factor": fid, "formulaHash": meta.get("formulaHash"), "version": meta.get("version")}
                )
            else:
                fingerprints.append({"factor": fid, "qlibVersion": QLIB_VERSION})
        return fingerprints

    def state(self, limit: int = 8) -> dict[str, Any]:
        ledger = self._read_ledger()
        rounds = ledger.get("rounds", [])
        limit = max(1, min(int(limit or 8), 16))
        latest = deepcopy(rounds[-1]) if rounds else None
        summaries = [self._round_summary(round_result) for round_result in rounds[-limit:]][::-1]
        return {
            "asOf": self.factors.data.health().get("asOf"),
            "roundCount": int(ledger.get("roundCount", len(rounds))),
            "trialCount": int(ledger.get("totalTrials", 0)),
            "rounds": summaries,
            "latest": latest,
            "defaults": self.defaults(),
            "ledgerAvailable": self.ledger_dir is not None,
            "methodNote": "同一数据快照与参数重复运行会复用已有轮次；自动研究不会把候选直接晋级到轮动/策略池。",
        }

    def round_detail(self, round_id: str) -> dict[str, Any]:
        ledger = self._read_ledger()
        for round_result in reversed(ledger.get("rounds", [])):
            if round_result.get("id") == round_id:
                return deepcopy(round_result)
        raise ValueError(f"未找到研究轮次：{round_id}")

    # ------------------------------------------------------------------
    # Parameter validation
    # ------------------------------------------------------------------
    def _normalize_factors(self, factors: list[str] | None) -> list[str]:
        raw = factors if isinstance(factors, (list, tuple)) else []
        ids: list[str] = []
        for value in raw:
            if not isinstance(value, str) or not value.strip():
                continue
            fid = value.strip().upper()
            if fid not in ids:
                ids.append(fid)
        if not ids:
            ids = list(DEFAULT_RESEARCH_FACTORS)
        if len(ids) > 40:
            raise ValueError("自动研究候选因子最多 40 个；可分批探索")
        catalog = self.factors.available_factor_ids()
        for fid in ids:
            if fid not in catalog:
                raise ValueError(f"未知因子：{fid}（Alpha158 用裸 ID；自研因子用完整的 OF_...@version）")
        return sorted(ids)

    @staticmethod
    def _normalize_params(params: dict[str, Any]) -> dict[str, Any]:
        info = params if isinstance(params, dict) else {}

        def number(key: str, default: float) -> float:
            try:
                value = float(info.get(key, default))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"参数 {key} 必须是数字") from exc
            if not math.isfinite(value):
                raise ValueError(f"参数 {key} 必须是有限数字")
            return value

        horizon = int(number("horizon", DEFAULT_RESEARCH_PARAMS["horizon"]))
        if horizon not in _VALID_HORIZONS:
            raise ValueError("horizon 仅支持 1/5/10/20/40 个交易日")
        window = int(number("window", DEFAULT_RESEARCH_PARAMS["window"]))
        if not (120 <= window <= 500):
            raise ValueError("window 必须在 120 到 500 个有效交易日之间")
        train_ratio = number("trainRatio", DEFAULT_RESEARCH_PARAMS["trainRatio"])
        validation_ratio = number("validationRatio", DEFAULT_RESEARCH_PARAMS["validationRatio"])
        if not (0.30 <= train_ratio <= 0.65):
            raise ValueError("trainRatio 必须在 0.30 到 0.65 之间")
        if not (0.15 <= validation_ratio <= 0.35):
            raise ValueError("validationRatio 必须在 0.15 到 0.35 之间")
        if train_ratio + validation_ratio > 0.85:
            raise ValueError("trainRatio + validationRatio 不能超过 0.85")
        universe = int(number("universeSize", DEFAULT_RESEARCH_PARAMS["universeSize"]))
        if not (30 <= universe <= 1000):
            raise ValueError("universeSize 必须在 30 到 1000 之间")
        cost_bps = number("costBps", DEFAULT_RESEARCH_PARAMS["costBps"])
        if not (0 <= cost_bps <= 200):
            raise ValueError("costBps 必须在 0 到 200 之间")
        top_pct = number("topPct", DEFAULT_RESEARCH_PARAMS["topPct"])
        if top_pct not in _VALID_TOP_PCT:
            raise ValueError("topPct 仅支持 0.1/0.2/0.3/0.5")
        max_combinations = int(number("maxCombinations", DEFAULT_RESEARCH_PARAMS["maxCombinations"]))
        if not (0 <= max_combinations <= 20):
            raise ValueError("maxCombinations 必须在 0 到 20 之间")
        combo_seeds = int(number("comboSeedCount", DEFAULT_RESEARCH_PARAMS["comboSeedCount"]))
        if not (2 <= combo_seeds <= 8):
            raise ValueError("comboSeedCount 必须在 2 到 8 之间")
        min_train_ic = number("minTrainIc", DEFAULT_RESEARCH_PARAMS["minTrainIc"])
        min_train_icir = number("minTrainIcir", DEFAULT_RESEARCH_PARAMS["minTrainIcir"])
        min_validation_ic = number("minValidationIc", DEFAULT_RESEARCH_PARAMS["minValidationIc"])
        min_validation_icir = number("minValidationIcir", DEFAULT_RESEARCH_PARAMS["minValidationIcir"])
        min_holdout_ic = number("minHoldoutIc", DEFAULT_RESEARCH_PARAMS["minHoldoutIc"])
        min_coverage = number("minCoverage", DEFAULT_RESEARCH_PARAMS["minCoverage"])
        max_correlation = number("maxCorrelation", DEFAULT_RESEARCH_PARAMS["maxCorrelation"])
        for key, value in (
            ("minTrainIc", min_train_ic), ("minTrainIcir", min_train_icir),
            ("minValidationIc", min_validation_ic), ("minValidationIcir", min_validation_icir),
            ("minHoldoutIc", min_holdout_ic), ("maxCorrelation", max_correlation),
        ):
            if not (-1 <= value <= 1):
                raise ValueError(f"{key} 必须在 -1 到 1 之间")
        if not (0 < min_coverage <= 1):
            raise ValueError("minCoverage 必须在 0 到 1 之间")
        return {
            "horizon": horizon,
            "window": window,
            "trainRatio": round(train_ratio, 4),
            "validationRatio": round(validation_ratio, 4),
            "universeSize": universe,
            "costBps": round(cost_bps, 4),
            "topPct": top_pct,
            "maxCombinations": max_combinations,
            "comboSeedCount": combo_seeds,
            "minTrainIc": round(min_train_ic, 6),
            "minTrainIcir": round(min_train_icir, 6),
            "minValidationIc": round(min_validation_ic, 6),
            "minValidationIcir": round(min_validation_icir, 6),
            "minHoldoutIc": round(min_holdout_ic, 6),
            "minCoverage": round(min_coverage, 6),
            "maxCorrelation": round(max_correlation, 6),
        }

    # ------------------------------------------------------------------
    # One research round
    # ------------------------------------------------------------------
    def run_round(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        info = params if isinstance(params, dict) else {}
        factors = self._normalize_factors(info.get("factors"))
        p = self._normalize_params(info)
        health = self.factors.data.health()
        as_of = health.get("asOf")
        ts = _now()
        snapshot = (
            f"{as_of}|{health.get('dailyBars')}|{health.get('lastDate')}|"
            f"qlib:{QLIB_VERSION}|data:{RESEARCH_DATA_VERSION}"
        )
        fingerprints = self._factor_fingerprints(factors)
        key_obj = {"snapshot": snapshot, "factors": factors, "factorFingerprints": fingerprints, "params": p}
        round_key = hashlib.sha1(json.dumps(key_obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]
        ledger = self._read_ledger()
        existing = next((r for r in reversed(ledger.get("rounds", [])) if r.get("roundKey") == round_key), None)
        if existing is not None:
            reused = deepcopy(existing)
            reused["reused"] = True
            return reused

        started = time.time()
        result = self._compute_round(factors, p, as_of, snapshot, round_key, health)
        trial_before = int(ledger.get("totalTrials", 0))
        result["counts"]["totalTrials"] = trial_before + result["counts"]["evaluated"]
        result["counts"]["trialsBefore"] = trial_before
        ledger["rounds"].append(result)
        ledger["rounds"] = ledger["rounds"][-_MAX_ROUNDS_KEPT:]
        ledger["roundCount"] = int(ledger.get("roundCount", 0)) + 1
        ledger["totalTrials"] = trial_before + result["counts"]["evaluated"]
        self._write_ledger(ledger)
        self._last_round = result
        self._append_event({
            "type": "round_completed",
            "roundId": result["id"],
            "roundKey": round_key,
            "createdAt": result["createdAt"],
            "dataAsOf": as_of,
            "counts": result["counts"],
            "decision": result["decision"],
            "stopReason": result["stopReason"],
        })
        response = deepcopy(result)
        response["reused"] = False
        return response

    @staticmethod
    def _split_dates(
        valid_dates: list[pd.Timestamp],
        window: int,
        train_ratio: float,
        validation_ratio: float,
        purge: int,
    ) -> dict[str, Any]:
        dates = [pd.Timestamp(d) for d in valid_dates[-window:]]
        n = len(dates)
        train_n = int(n * train_ratio)
        val_end_n = int(n * (train_ratio + validation_ratio))
        val_start = train_n + purge
        hold_start = val_end_n + purge
        if train_n < 40 or val_start >= val_end_n or hold_start >= n:
            raise ValueError("window 太短：训练/验证/留出段至少需要 40/20/20 个有效交易日（含 purge）")
        train = dates[:train_n]
        validation = dates[val_start:val_end_n]
        holdout = dates[hold_start:n]
        if len(validation) < 20 or len(holdout) < 20:
            raise ValueError("window 太短：验证段与留出段各自至少需要 20 个有效交易日")
        return {
            "dates": dates,
            "train": train,
            "validation": validation,
            "holdout": holdout,
            "purge": purge,
            "json": {
                "window": n,
                "purgeDays": purge,
                "train": {"start": _date_str(train[0]), "end": _date_str(train[-1]), "days": len(train)},
                "validation": {"start": _date_str(validation[0]), "end": _date_str(validation[-1]), "days": len(validation)},
                "holdout": {"start": _date_str(holdout[0]), "end": _date_str(holdout[-1]), "days": len(holdout)},
                "note": "按日期切分；段间移除 purgeDays=horizon+1 个交易日，防止标签窗口重叠。holdout 是最终闸门，不参与方向/候选生成。",
            },
        }

    def _compute_round(
        self,
        factors: list[str],
        p: dict[str, Any],
        as_of: str | None,
        snapshot: str,
        round_key: str,
        health: dict[str, Any],
    ) -> dict[str, Any]:
        started = time.time()
        horizon = p["horizon"]
        universe = p["universeSize"]
        window = p["window"]
        purge = horizon + 1
        sample = self.factors._sample(universe)
        frame = sample["frame"]
        label = pd.to_numeric(self.factors._hold_label(universe, horizon), errors="coerce").replace(
            [np.inf, -np.inf], np.nan
        )
        base = pd.DataFrame({
            "instrument_id": frame["instrument_id"].to_numpy(),
            "trade_date": frame["trade_date"].to_numpy(),
            "_label": label.to_numpy(dtype="float64"),
        })
        valid_dates = base.loc[base["_label"].notna(), "trade_date"].drop_duplicates().sort_values().tolist()
        if len(valid_dates) < window:
            raise ValueError("有效交易日不足，无法构建训练/验证/留出窗口")
        split = self._split_dates(valid_dates, window, p["trainRatio"], p["validationRatio"], purge)
        dates = split["dates"]
        train, validation, holdout = split["train"], split["validation"], split["holdout"]
        window_set = {pd.Timestamp(d) for d in dates}
        row_mask = frame["trade_date"].isin(window_set).to_numpy()
        wf = frame.loc[row_mask, ["instrument_id", "trade_date"]].reset_index(drop=True)
        label_w = base.loc[row_mask, "_label"].reset_index(drop=True)
        dates_w = wf["trade_date"]
        split_masks = {
            "train": dates_w.isin({pd.Timestamp(d) for d in train}).to_numpy(),
            "validation": dates_w.isin({pd.Timestamp(d) for d in validation}).to_numpy(),
            "holdout": dates_w.isin({pd.Timestamp(d) for d in holdout}).to_numpy(),
        }
        rank_win: dict[str, pd.Series] = {}
        score_win: dict[str, pd.Series] = {}
        all_ic: dict[str, pd.Series] = {}
        meta_map: dict[str, dict[str, Any]] = {}
        for fid in factors:
            meta_map[fid] = self.factors.factor_meta(fid)
            vec, _ = self.factors._factor_vector(universe, fid)
            raw_w = pd.to_numeric(vec, errors="coerce").replace([np.inf, -np.inf], np.nan).to_numpy(dtype="float64")[
                np.asarray(row_mask, dtype=bool)
            ]
            raw_series = pd.Series(raw_w, index=wf.index)
            tmp = pd.DataFrame({"trade_date": dates_w.to_numpy(), "v": raw_w})
            rank_win[fid] = tmp.groupby("trade_date", sort=False)["v"].rank(pct=True)
            work = pd.DataFrame({"trade_date": dates_w.to_numpy(), "_factor": raw_w, "_label": label_w.to_numpy()})
            all_ic[fid] = _rank_corr_by_date(work)
            score_win[fid] = raw_series

        def coverage(values: pd.Series) -> dict[str, float]:
            valid = values.notna().to_numpy()
            return {name: _num(float(valid[mask].mean())) for name, mask in split_masks.items()}

        # ---------------- singles: direction learned on TRAIN only ----------
        candidates: list[dict[str, Any]] = []
        by_id: dict[str, dict[str, Any]] = {}
        for fid in factors:
            ic = all_ic[fid]
            train_raw = ic.reindex(train).dropna().to_numpy(dtype="float64")
            direction = 1 if (len(train_raw) == 0 or float(np.mean(train_raw)) >= 0) else -1
            meta = meta_map[fid]
            candidate = self._base_candidate(
                candidate_id=f"single:{fid}:{direction:+d}",
                kind="single",
                name=fid,
                display_name=f"{fid} {'反向' if direction < 0 else '正向'}",
                members=[{"factor": fid, "direction": direction, "weight": 1.0}],
                family=str(meta.get("category") or ""),
                source=(
                    f"custom:{meta.get('version')}"
                    if meta.get("source") == "custom"
                    else "Alpha158 catalog"
                ),
                expression=str(meta.get("expression") or fid),
                direction=direction,
            )
            self._fill_metrics(
                candidate, ic, direction, coverage(score_win[fid]), train, validation, holdout, p,
            )
            candidates.append(candidate)
            by_id[candidate["id"]] = candidate

        # ---------------- pairwise / triple rank combinations ---------------
        rank_frame = pd.DataFrame(rank_win)
        train_corr = rank_frame.loc[split_masks["train"]].corr(min_periods=20)
        val_corr = rank_frame.loc[split_masks["validation"]].corr(min_periods=20)

        def train_ok(candidate: dict[str, Any]) -> bool:
            return all(c["passed"] for c in candidate["gate"]["checks"] if c["key"] in ("trainIc", "trainIcir"))

        seeds: list[str] = []
        seed_order = sorted(
            [c for c in candidates if c["kind"] == "single" and train_ok(c)],
            key=lambda c: (-(c["train"]["icir"] or -999), c["id"]),
        )
        for candidate in seed_order:
            fid = candidate["members"][0]["factor"]
            if any(
                abs(float(train_corr.loc[fid, other])) >= p["maxCorrelation"]
                for other in seeds
                if pd.notna(train_corr.loc[fid, other])
            ):
                continue
            seeds.append(fid)
            if len(seeds) >= p["comboSeedCount"]:
                break

        def pair_ok(a: str, b: str) -> bool:
            value = train_corr.loc[a, b]
            return pd.isna(value) or abs(float(value)) < p["maxCorrelation"]

        combo_specs: list[list[str]] = []
        if p["maxCombinations"] > 0 and len(seeds) >= 2:
            variants: list[list[str]] = []
            for i in range(len(seeds)):
                for j in range(i + 1, len(seeds)):
                    if pair_ok(seeds[i], seeds[j]):
                        variants.append([seeds[i], seeds[j]])
            if len(seeds) >= 3:
                # One triple is useful as a sanity check but keep pairs first.
                variants.append(seeds[:3])
            seen_spec: set[tuple[str, ...]] = set()
            for spec in variants:
                if len(combo_specs) >= p["maxCombinations"]:
                    break
                key = tuple(sorted(spec))
                if key in seen_spec:
                    continue
                seen_spec.add(key)
                combo_specs.append(spec)

        single_by_factor = {c["members"][0]["factor"]: c for c in candidates if c["kind"] == "single"}
        for spec in combo_specs:
            members = []
            parts: list[pd.Series] = []
            for fid in spec:
                sd = single_by_factor[fid]["members"][0]["direction"]
                members.append({"factor": fid, "direction": int(sd), "weight": _num(1.0 / len(spec), 8)})
                parts.append((rank_win[fid] - 0.5) * sd)
            composite = pd.concat(parts, axis=1).mean(axis=1, skipna=True)
            # Enforce finite values only; leave other NaNs as missing.
            composite = pd.to_numeric(composite, errors="coerce").replace([np.inf, -np.inf], np.nan)
            work = pd.DataFrame({"trade_date": dates_w.to_numpy(), "_factor": composite.to_numpy(), "_label": label_w.to_numpy()})
            ic = _rank_corr_by_date(work)
            label_text = " + ".join(
                f"-{fid}" if single_by_factor[fid]["members"][0]["direction"] < 0 else fid for fid in spec
            )
            candidate = self._base_candidate(
                candidate_id="combo:" + "+".join(spec),
                kind="combination",
                name=" + ".join(spec),
                display_name="rank组合: " + label_text,
                members=members,
                family=" + ".join(sorted({str(meta_map[fid].get("category") or "") for fid in spec})),
                source="equal-weight rank combination",
                expression="mean(" + ", ".join(
                    f"{'-' if single_by_factor[fid]['members'][0]['direction'] < 0 else '+'}pct_rank({fid})"
                    for fid in spec
                ) + ")",
                direction=1,
            )
            self._fill_metrics(candidate, ic, 1, coverage(composite), train, validation, holdout, p)
            # Combination must justify itself against its best member.
            member_val = [
                single_by_factor[fid]["validation"]["icMean"]
                for fid in spec if single_by_factor[fid]["validation"]["icMean"] is not None
            ]
            best_member = max(member_val) if member_val else None
            incremental = (
                candidate["validation"]["icMean"] - best_member
                if candidate["validation"]["icMean"] is not None and best_member is not None
                else None
            )
            candidate["incrementalValidationIc"] = _num(incremental)
            candidate["bestMemberValidationIc"] = _num(best_member)
            candidate["gate"]["checks"].append(
                _check("beatsMembers", "组合验证窗 RankIC 高于最佳成员", incremental, 0.0, ">")
            )
            candidate["members"] = members
            candidates.append(candidate)

        # ---------------- gate: redundancy for passing singles ---------------
        passing_singles = sorted(
            [c for c in candidates if c["kind"] == "single" and all(x["passed"] for x in c["gate"]["checks"])],
            key=lambda c: (-(c["validation"]["icir"] if c["validation"]["icir"] is not None else -999), c["id"]),
        )
        accepted_singles: list[str] = []
        for candidate in passing_singles:
            fid = candidate["members"][0]["factor"]
            scored: list[tuple[str, float]] = []
            for other in accepted_singles:
                if fid in val_corr.index and other in val_corr.columns and pd.notna(val_corr.loc[fid, other]):
                    scored.append((other, abs(float(val_corr.loc[fid, other]))))
            scored.sort(key=lambda item: -item[1])
            top_corr = scored[0][1] if scored else 0.0
            related = scored[0][0] if scored else None
            redundant = bool(scored and scored[0][1] >= p["maxCorrelation"])
            candidate["gate"]["checks"].append(
                {
                    "key": "redundancy",
                    "label": f"与已通过单因子的最大 |截面相关| < {p['maxCorrelation']:.2f}",
                    "value": _num(top_corr, 6),
                    "threshold": p["maxCorrelation"],
                    "op": "<",
                    "passed": not redundant,
                    **({"related": related} if related else {}),
                }
            )
            if not redundant:
                accepted_singles.append(fid)
        # ---------------- holdout-only bucket backtests ---------------------
        # For transparency we compute a small top-pct backtest on the final
        # holdout for every candidate.  The cost-adjusted excess return is
        # part of the final gate because a positive RankIC alone does not pay
        # for the long-only top-pct portfolio used by the product.
        for candidate in candidates:
            if candidate["kind"] == "single":
                fid = candidate["members"][0]["factor"]
                score = score_win[fid] * candidate["members"][0]["direction"]
            else:
                parts = [
                    (rank_win[m["factor"]] - 0.5) * m["direction"] for m in candidate["members"]
                ]
                score = pd.concat(parts, axis=1).mean(axis=1, skipna=True)
            candidate["holdoutBacktest"] = self._bucket_backtest(
                score, label_w, wf["trade_date"], holdout, p["topPct"], p["costBps"], horizon,
            )
            candidate["gate"]["checks"].append(
                _check(
                    "holdoutBacktestExcess",
                    "留出窗扣费后 Top 多头组合超额 > 0",
                    candidate["holdoutBacktest"].get("excessTotalReturn"),
                    0.0,
                    ">",
                )
            )

        # Recompute passed / failed lists after all gate checks.
        for candidate in candidates:
            checks = candidate["gate"]["checks"]
            candidate["gate"]["passed"] = all(bool(c["passed"]) for c in checks)
            candidate["gate"]["failed"] = [c["key"] for c in checks if not c["passed"]]
            candidate["gate"]["failedLabels"] = [c["label"] for c in checks if not c["passed"]]
            candidate["status"] = "validated" if candidate["gate"]["passed"] else "rejected"
            candidate["gate"]["passedChecks"] = sum(1 for c in checks if c["passed"])
            candidate["gate"]["totalChecks"] = len(checks)

        candidates.sort(
            key=lambda c: (
                0 if c["gate"]["passed"] else 1,
                -(c["validation"]["icir"] if c["validation"]["icir"] is not None else -999),
                -(c["validation"]["icMean"] if c["validation"]["icMean"] is not None else -999),
                c["id"],
            )
        )
        passed = [c for c in candidates if c["gate"]["passed"]]
        leader = deepcopy(passed[0]) if passed else None
        failure_counts: dict[str, int] = {}
        for candidate in candidates:
            for key in candidate["gate"]["failed"]:
                failure_counts[key] = failure_counts.get(key, 0) + 1
        counts = {
            "singleCount": sum(1 for c in candidates if c["kind"] == "single"),
            "combinationCount": sum(1 for c in candidates if c["kind"] == "combination"),
            "evaluated": len(candidates),
            "gatePassed": len(passed),
            "validatedSingles": sum(1 for c in passed if c["kind"] == "single"),
            "validatedCombinations": sum(1 for c in passed if c["kind"] == "combination"),
            "comboSeeds": len(seeds),
            "comboSeedFactors": seeds,
            "gateFailureCounts": failure_counts,
        }
        decision = "validated" if passed else "no_validated_candidate"
        stop_reason = (
            f"本轮 {len(passed)} 个候选通过验证闸门，等待人工审阅；未自动晋级到轮动/策略池。"
            if passed
            else "本轮没有候选通过验证闸门；不将就，不自动晋级。可调整假设/参数或等待新数据快照。"
        )
        round_id = f"R-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
        result = {
            "id": round_id,
            "roundKey": round_key,
            "createdAt": _now(),
            "asOf": as_of,
            "dataVersion": RESEARCH_DATA_VERSION,
            "snapshot": snapshot,
            "factorFingerprints": self._factor_fingerprints(factors),
            "params": {**p, "factors": factors},
            "split": split["json"],
            "counts": counts,
            "decision": decision,
            "stopReason": stop_reason,
            "leader": leader,
            "candidates": candidates,
            "thresholds": {k: p[k] for k in (
                "minTrainIc", "minTrainIcir", "minValidationIc", "minValidationIcir",
                "minHoldoutIc", "minCoverage", "maxCorrelation",
            )},
            "method": {
                "universe": (
                    f"每个交易日按当日成交额取前 {universe} 只 A 股（历史 PIT 动态样本池）；"
                    "仓库仅含当前上市标的，未建模停牌/涨跌停/ST 与滑点，幸存者偏差未完全消除。"
                ),
                "adjustment": "后复权价格（HFQ，成交量反向调整、成交额不变）。",
                "split": "仅使用最近 window 个有效日期；按日期先训练、后验证、最后留出。段间 purge = horizon + 1 个交易日，防止标签窗口重叠。holdout 仅用于最终闸门，不用于方向/候选生成。",
                "direction": "单因子方向由训练窗 RankIC 均值符号决定；之后所有比较都用同一方向。",
                "combination": "从训练窗通过预筛、且训练窗截面相关 < maxCorrelation 的前 comboSeedCount 个因子里生成等权 rank 组合（pair 优先，另外至多一个 triple）。组合须在验证窗 RankIC 高于最佳成员才可通过该门。",
                "gate": "硬门槛见 thresholds；训练/验证/留出均需同向达标；单因子通过后还要与已通过单因子做验证窗相关性去重；所有候选还要通过留出窗扣费 Top 多头相对等权基准的超额 > 0。失败条目留在台账，不会被删除。",
                "holdoutBacktest": f"留出段逐 {horizon} 个有效日调仓、等权做多模型分数最高的 {int(p['topPct']*100)}%，按每次调仓扣 {p['costBps']:g}bp；benchmark 为同窗同池等权、不扣成本。持仓换手为相邻期名单差异。",
                "multiplicity": "本轮所有候选（含失败）数量计入台账 totalTrials；当前实现只做台帐记录与样本外闸门，尚未实现 DSR / 多重检验校正后的最终显著性判定。",
                "warning": "这是历史样本上的自动化研究候选，不是未来收益承诺或投资建议；模型/参数/候选池是人工选择的，验证结果可能过拟合，必须经人工复核才能进入轮动/策略池。",
            },
            "durationMs": int((time.time() - started) * 1000),
        }
        return result

    def _base_candidate(
        self,
        *,
        candidate_id: str,
        kind: str,
        name: str,
        display_name: str,
        members: list[dict[str, Any]],
        family: str,
        source: str,
        expression: str,
        direction: int,
    ) -> dict[str, Any]:
        return {
            "id": candidate_id,
            "signature": candidate_id,
            "kind": kind,
            "name": name,
            "displayName": display_name,
            "family": family,
            "source": source,
            "expression": expression,
            "direction": direction,
            "members": members,
            "train": {},
            "validation": {},
            "holdout": {},
            "coverage": {},
            "gate": {"passed": False, "checks": [], "failed": [], "failedLabels": []},
            "status": "rejected",
        }

    def _fill_metrics(
        self,
        candidate: dict[str, Any],
        ic: pd.Series,
        direction: int,
        cov: dict[str, float],
        train: list[pd.Timestamp],
        validation: list[pd.Timestamp],
        holdout: list[pd.Timestamp],
        p: dict[str, Any],
    ) -> None:
        train_m = _segment_metrics(ic, train, direction)
        val_m = _segment_metrics(ic, validation, direction)
        hold_m = _segment_metrics(ic, holdout, direction)
        candidate["train"] = train_m
        candidate["validation"] = val_m
        candidate["holdout"] = hold_m
        candidate["coverage"] = cov
        checks = [
            _check("trainIc", f"训练窗 RankIC ≥ {p['minTrainIc']:g}", train_m["icMean"], p["minTrainIc"]),
            _check("trainIcir", f"训练窗 ICIR ≥ {p['minTrainIcir']:g}", train_m["icir"], p["minTrainIcir"]),
            _check("validationIc", f"验证窗 RankIC ≥ {p['minValidationIc']:g}", val_m["icMean"], p["minValidationIc"]),
            _check("validationIcir", f"验证窗 ICIR ≥ {p['minValidationIcir']:g}", val_m["icir"], p["minValidationIcir"]),
            _check("holdoutIc", f"留出窗 RankIC ≥ {p['minHoldoutIc']:g}", hold_m["icMean"], p["minHoldoutIc"]),
            _check("coverage", f"验证窗覆盖率 ≥ {p['minCoverage']:.2f}", cov.get("validation"), p["minCoverage"]),
        ]
        candidate["gate"]["checks"] = checks

    # ------------------------------------------------------------------
    # Small holdout bucket backtest
    # ------------------------------------------------------------------
    @staticmethod
    def _bucket_backtest(
        score: pd.Series,
        labels: pd.Series,
        trade_dates: pd.Series,
        period_dates: list[pd.Timestamp],
        top_pct: float,
        cost_bps: float,
        horizon: int,
        entry_blocked: Any | None = None,
        exit_blocked: Any | None = None,
        unknown_tradability: Any | None = None,
    ) -> dict[str, Any]:
        """Top-pct long-only equal-weight backtest on one date segment."""
        if len(period_dates) == 0:
            return {"periods": 0, "totalReturn": None}
        dates = [pd.Timestamp(d) for d in period_dates]
        rebal = dates[::horizon]
        s_arr = score.to_numpy(dtype="float64")
        l_arr = labels.to_numpy(dtype="float64")
        d_arr = pd.to_datetime(trade_dates).to_numpy()
        cost = cost_bps / 10000.0
        equity = 1.0
        benchmark = 1.0
        peak = 1.0
        max_dd = 0.0
        rets: list[float] = []
        bench_rets: list[float] = []
        period_rows: list[dict[str, Any]] = []
        prev_names: set[str] | None = None
        turnovers: list[float] = []
        entry_arr = np.asarray(entry_blocked, dtype="float64") if entry_blocked is not None else None
        exit_arr = np.asarray(exit_blocked, dtype="float64") if exit_blocked is not None else None
        unknown_arr = np.asarray(unknown_tradability, dtype="float64") if unknown_tradability is not None else None
        selected_total = 0
        entry_blocked_selected = 0
        exit_blocked_selected = 0
        unknown_selected = 0
        for dt in rebal:
            mask = (d_arr == np.datetime64(dt))
            day_s = s_arr[mask]
            day_l = l_arr[mask]
            good = np.isfinite(day_s) & np.isfinite(day_l)
            if int(good.sum()) < 20:
                continue
            s_good = day_s[good]
            l_good = day_l[good]
            n = len(l_good)
            k = max(1, int(math.ceil(n * top_pct)))
            order = np.argsort(-s_good, kind="mergesort")
            chosen = order[:k]
            selected_total += int(len(chosen))
            if entry_arr is not None:
                entry_blocked_selected += int(np.nansum(entry_arr[mask][good][chosen]))
            if exit_arr is not None:
                exit_blocked_selected += int(np.nansum(exit_arr[mask][good][chosen]))
            if unknown_arr is not None:
                unknown_selected += int(np.nansum(unknown_arr[mask][good][chosen]))
            gross = float(np.mean(l_good[chosen]))
            net = gross - cost
            bench = float(np.mean(l_good))
            equity *= 1.0 + net
            benchmark *= 1.0 + bench
            peak = max(peak, equity)
            max_dd = min(max_dd, equity / peak - 1.0)
            rets.append(net)
            bench_rets.append(bench)
            # Tick-level day labels are the instrument_id column; use row ids
            # as stable names inside this small diagnostic backtest.
            names = set(np.flatnonzero(good)[chosen].tolist())
            if prev_names is not None and names:
                entered = len(names - prev_names)
                turnovers.append(entered / len(names))
            prev_names = names
            period_rows.append({
                "date": _date_str(dt),
                "grossReturn": _num(gross),
                "netReturn": _num(net),
                "benchmarkReturn": _num(bench),
                "selected": int(k),
                "equity": _num(equity),
                "benchmark": _num(benchmark),
            })
        if not rets:
            return {"periods": 0, "totalReturn": None}
        arr = np.asarray(rets, dtype="float64")
        b_arr = np.asarray(bench_rets, dtype="float64")
        span = max(1, len(rets) * horizon)
        vol = float(np.std(arr, ddof=1)) if len(arr) > 1 else float("nan")
        ann_vol = vol * math.sqrt(252.0 / horizon) if math.isfinite(vol) else float("nan")
        sharpe = float(np.mean(arr) * (252.0 / horizon) / ann_vol) if math.isfinite(ann_vol) and ann_vol > 1e-15 else None
        diff = arr - b_arr
        info_ratio = None
        dstd = float(np.std(diff, ddof=1)) if len(diff) > 1 else float("nan")
        if math.isfinite(dstd) and dstd > 1e-15:
            info_ratio = float(np.mean(diff) * (252.0 / horizon) / (dstd * math.sqrt(252.0 / horizon)))
        result = {
            "periods": len(rets),
            "totalReturn": _num(equity - 1.0),
            "benchmarkTotalReturn": _num(benchmark - 1.0),
            "excessTotalReturn": _num((equity - 1.0) - (benchmark - 1.0)),
            "annualizedReturn": _num(equity ** (252.0 / span) - 1.0 if equity > 0 else -1.0),
            "maxDrawdown": _num(max_dd),
            "sharpe": _num(sharpe),
            "winRate": _num(float(np.mean(arr > 0))),
            "informationRatio": _num(info_ratio),
            "averageTurnover": _num(float(np.mean(turnovers))) if turnovers else None,
            "equityCurve": period_rows,
        }
        if entry_arr is not None or exit_arr is not None or unknown_arr is not None:
            result["tradabilitySelected"] = {
                "selectedRows": selected_total,
                "entryLimitUpSelected": entry_blocked_selected,
                "exitLimitDownSelected": exit_blocked_selected,
                "entryShare": (entry_blocked_selected / selected_total) if selected_total else None,
                "exitShare": (exit_blocked_selected / selected_total) if selected_total else None,
                "unknownNameSelected": unknown_selected,
                "unknownNameShare": (unknown_selected / selected_total) if selected_total else None,
                "note": "仅按验证窗已选中的 Top 多头行统计；不改变选股、收益或门槛。",
            }
        return result
