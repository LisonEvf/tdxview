"""Strict research batches: screen on train/validation, freeze, reveal holdout once.

This is the P2 successor to the legacy ``ResearchService.run_round``.  The
legacy method is intentionally left unchanged: it has already seen holdout and
must never be used to grant a strict acceptance.  P2 writes only through an
append-only, hash-chained evidence log under ``<factor-research>/v2``.

Scope of this first P2 slice: single factors.  Combination screening, HAC /
block bootstrap, BH-FDR / DSR / PBO and the UI are later slices.  All gate
decisions here are deterministic Python; an LLM's prose cannot change them.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from data_service import RESEARCH_DATA_VERSION
from qlib_alpha158 import QLIB_VERSION
from research_service import (
    ResearchService,
    _check,
    _date_str,
    _now,
    _num,
    _rank_corr_by_date,
    _segment_metrics,
)
from research_stats import bh_fdr, cpcv_best_sharpe, cscv_pbo, deflated_sharpe_ratio, ic_diagnostics

P2_SCHEMA_VERSION = "research-p2/1"
P2_CODE_VERSION = "p2-screen/2-stats-gate"


class ResearchP2Error(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)


def _hash_obj(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _curve_returns(backtest: dict[str, Any] | None) -> list[float]:
    rows = (backtest or {}).get("equityCurve") or []
    return [float(row["netReturn"]) for row in rows if row.get("netReturn") is not None]


def _sharpe_of(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    arr = np.asarray(values, dtype="float64")
    std = float(np.std(arr, ddof=1))
    if not math.isfinite(std) or std <= 1e-15:
        return None
    return float(np.mean(arr) / std)


class StrictResearchService:
    """P2 batch state machine backed by an append-only evidence log."""

    def __init__(self, factors: Any, root_dir: str | Path | None, legacy_ledger_path: str | Path | None = None):
        self.factors = factors
        self.research = ResearchService(factors, None)
        self.root = Path(root_dir) if root_dir else None
        if self.root is not None:
            self.root.mkdir(parents=True, exist_ok=True)
        self.legacy_ledger_path = Path(legacy_ledger_path) if legacy_ledger_path else None
        self._memory_events: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Append-only log
    # ------------------------------------------------------------------
    def _events_path(self) -> Path | None:
        return self.root / "events.jsonl" if self.root else None

    @staticmethod
    def _event_hash(event: dict[str, Any]) -> str:
        return _hash_obj({key: value for key, value in event.items() if key != "hash"})

    def _events(self) -> list[dict[str, Any]]:
        path = self._events_path()
        if path is None:
            return deepcopy(self._memory_events)
        if not path.exists():
            return []
        events: list[dict[str, Any]] = []
        prev = "0" * 64
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ResearchP2Error("EVIDENCE_CORRUPT", f"研究证据台账第 {number} 行不是合法 JSON：{exc}") from exc
            if not isinstance(event, dict) or event.get("seq") != number or event.get("prevHash") != prev:
                raise ResearchP2Error("EVIDENCE_CORRUPT", f"研究证据台账第 {number} 行链断裂")
            if event.get("hash") != self._event_hash(event):
                raise ResearchP2Error("EVIDENCE_CORRUPT", f"研究证据台账第 {number} 行哈希不匹配")
            events.append(event)
            prev = str(event["hash"])
        return events

    def _append(self, event_type: str, batch_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        events = self._events()
        prev = str(events[-1]["hash"]) if events else "0" * 64
        event = {
            "seq": len(events) + 1,
            "type": event_type,
            "batchId": batch_id,
            "ts": _now(),
            "prevHash": prev,
            "payload": payload,
        }
        event["hash"] = self._event_hash(event)
        line = json.dumps(event, ensure_ascii=False, allow_nan=False, separators=(",", ":"), default=str)
        path = self._events_path()
        if path is None:
            self._memory_events.append(deepcopy(event))
            return event
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return event

    def _state(self) -> dict[str, dict[str, Any]]:
        state: dict[str, dict[str, Any]] = {}
        for event in self._events():
            batch_id = str(event.get("batchId") or "")
            slot = state.setdefault(batch_id, {"batchId": batch_id})
            if event["type"] == "batch_registered":
                slot["manifest"] = deepcopy(event["payload"].get("manifest"))
                slot["manifestHash"] = event["payload"].get("manifestHash")
                slot["registeredSeq"] = event["seq"]
            elif event["type"] == "batch_screened":
                slot["screen"] = deepcopy(event["payload"].get("screen"))
                slot["screenSeq"] = event["seq"]
            elif event["type"] == "batch_frozen":
                slot["freeze"] = deepcopy(event["payload"].get("freeze"))
                slot["freezeSeq"] = event["seq"]
            elif event["type"] == "holdout_revealed":
                slot["reveal"] = deepcopy(event["payload"].get("reveal"))
                slot["revealSeq"] = event["seq"]
        return state

    # ------------------------------------------------------------------
    # Snapshot / data preparation
    # ------------------------------------------------------------------
    @staticmethod
    def _snapshot_info(health: dict[str, Any]) -> dict[str, Any]:
        return {
            "asOf": health.get("asOf"),
            "lastDate": health.get("lastDate"),
            "dailyBars": health.get("dailyBars"),
            "dataVersion": RESEARCH_DATA_VERSION,
            "qlibVersion": QLIB_VERSION,
        }

    @classmethod
    def _snapshot_key(cls, health: dict[str, Any]) -> str:
        return hashlib.sha256(_canonical(cls._snapshot_info(health)).encode("utf-8")).hexdigest()[:32]

    def _prepare(self, p: dict[str, Any]) -> dict[str, Any]:
        horizon = p["horizon"]
        universe = p["universeSize"]
        window = p["window"]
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
            raise ResearchP2Error("INSUFFICIENT_DATA", "有效交易日不足，无法构建训练/验证/留出窗口")
        split = self.research._split_dates(
            valid_dates, window, p["trainRatio"], p["validationRatio"], horizon + 1
        )
        return {"sample": sample, "frame": frame, "label": label, "base": base, "split": split}

    def _manifest(self, factors: list[str], p: dict[str, Any], health: dict[str, Any], split: dict[str, Any]) -> dict[str, Any]:
        return {
            "schemaVersion": P2_SCHEMA_VERSION,
            "codeVersion": P2_CODE_VERSION,
            "snapshotKey": self._snapshot_key(health),
            "snapshotInfo": self._snapshot_info(health),
            "asOf": health.get("asOf"),
            "dataVersion": RESEARCH_DATA_VERSION,
            "factors": factors,
            "factorFingerprints": self.research._factor_fingerprints(factors),
            "params": p,
            "split": split["json"],
        }

    @staticmethod
    def _split_public(split: dict[str, Any]) -> dict[str, Any]:
        j = split["json"]
        return {
            "window": j["window"],
            "purgeDays": j["purgeDays"],
            "train": j["train"],
            "validation": j["validation"],
            "note": "screen 只用 train + validation；最终留出段的日期与结果封装在未返回的清单里。",
        }

    # ------------------------------------------------------------------
    # Screen (train / validation only)
    # ------------------------------------------------------------------
    def screen(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        info = params if isinstance(params, dict) else {}
        factors = self.research._normalize_factors(info.get("factors"))
        p = self.research._normalize_params(info)
        try:
            max_bh_q = float(info.get("maxBhQ", 0.10))
            min_bootstrap_lower = float(info.get("minBootstrapLower", 0.0))
        except (TypeError, ValueError) as exc:
            raise ResearchP2Error("BAD_PARAMS", "maxBhQ / minBootstrapLower 必须是数字") from exc
        if not (0 < max_bh_q <= 1):
            raise ResearchP2Error("BAD_PARAMS", "maxBhQ 必须在 0 到 1 之间")
        if not (-1 <= min_bootstrap_lower <= 1):
            raise ResearchP2Error("BAD_PARAMS", "minBootstrapLower 必须在 -1 到 1 之间")
        p["maxBhQ"] = round(max_bh_q, 6)
        p["minBootstrapLower"] = round(min_bootstrap_lower, 6)
        p["requireTradability"] = bool(info.get("requireTradability", False))
        raw_hypothesis_id = str(info.get("hypothesisId") or "").strip()
        if raw_hypothesis_id:
            if len(raw_hypothesis_id) > 64:
                raise ResearchP2Error("BAD_PARAMS", "hypothesisId 最长 64 字符")
            p["hypothesisId"] = raw_hypothesis_id
        health = self.factors.data.health()
        ctx = self._prepare(p)
        manifest = self._manifest(factors, p, health, ctx["split"])
        manifest_hash = _hash_obj(manifest)
        batch_id = f"B-{manifest_hash[:16]}"
        state = self._state()
        slot = state.get(batch_id)
        if slot is None:
            self._append("batch_registered", batch_id, {"manifest": manifest, "manifestHash": manifest_hash})
            slot = {"manifest": manifest, "manifestHash": manifest_hash}
        elif slot.get("manifestHash") != manifest_hash or slot.get("manifest") != manifest:
            raise ResearchP2Error("BATCH_MANIFEST_MISMATCH", "同一 batchId 的已登记清单与当前计算结果不一致")
        if slot.get("screen") is not None:
            return {**deepcopy(slot["screen"]), "reused": True}
        if slot.get("freeze") is not None:
            raise ResearchP2Error("BATCH_ALREADY_FROZEN", "该批次已冻结，不能再追加 screen 结果")
        result = self._screen(manifest, ctx)
        result["batchId"] = batch_id
        self._append("batch_screened", batch_id, {"screen": result})
        return {**deepcopy(result), "reused": False}

    def _screen(self, manifest: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        started = time.time()
        p = manifest["params"]
        factors = manifest["factors"]
        split = ctx["split"]
        train, validation = split["train"], split["validation"]
        screen_dates = [pd.Timestamp(d) for d in train] + [pd.Timestamp(d) for d in validation]
        screen_set = set(screen_dates)
        frame = ctx["frame"]
        base = ctx["base"]
        label = ctx["label"]
        row_mask = frame["trade_date"].isin(screen_set).to_numpy()
        wf = frame.loc[row_mask, ["instrument_id", "trade_date"]].reset_index(drop=True)
        dates_w = wf["trade_date"]
        label_w = base.loc[row_mask, "_label"].reset_index(drop=True)
        masks = {
            "train": dates_w.isin(set(train)).to_numpy(),
            "validation": dates_w.isin(set(validation)).to_numpy(),
        }
        tradability_exposure: dict[str, Any] | None = None
        entry_block_all: pd.Series | None = None
        exit_block_all: pd.Series | None = None
        exit_rate_all: pd.Series | None = None
        exit_next_return_all: pd.Series | None = None
        exit_extension_all: pd.Series | None = None
        exit_delay_unresolved = 0
        unknown_name_all: pd.Series | None = None
        try:
            calendar = pd.DatetimeIndex(ctx["sample"]["calendar"]).sort_values().unique()
            cal_pos = {pd.Timestamp(value).normalize(): idx for idx, value in enumerate(calendar)}
            vf = wf.loc[masks["validation"]].copy()
            positions = vf["trade_date"].map(lambda value: cal_pos.get(pd.Timestamp(value).normalize()))
            entry_positions = positions.map(lambda value: np.nan if pd.isna(value) else int(value) + 1)
            exit_positions = positions.map(lambda value: np.nan if pd.isna(value) else int(value) + 1 + int(p["horizon"]))
            vf["entry_date"] = entry_positions.map(lambda value: calendar[int(value)] if pd.notna(value) and int(value) < len(calendar) else pd.NaT)
            vf["exit_date"] = exit_positions.map(lambda value: calendar[int(value)] if pd.notna(value) and int(value) < len(calendar) else pd.NaT)
            usable = vf.loc[vf["entry_date"].notna() & vf["exit_date"].notna()].copy()
            flags = self.factors.data.load_limit_flags(
                usable["instrument_id"].astype(str).unique().tolist(),
                usable["entry_date"].min(), calendar[-1],
            )
            if not flags.empty and len(usable):
                indexed = flags.set_index(["instrument_id", "trade_date"])
                entry_keys = pd.MultiIndex.from_arrays([
                    usable["instrument_id"].to_numpy(), pd.to_datetime(usable["entry_date"]).to_numpy(),
                ])
                exit_keys = pd.MultiIndex.from_arrays([
                    usable["instrument_id"].to_numpy(), pd.to_datetime(usable["exit_date"]).to_numpy(),
                ])
                entry_up = indexed["limit_up"].reindex(entry_keys).fillna(False).astype(bool).to_numpy()
                exit_down = indexed["limit_down"].reindex(exit_keys).fillna(False).astype(bool).to_numpy()
                exit_rate = indexed["rate"].reindex(exit_keys).fillna(0.0).astype(float).to_numpy()
                unknown_name = indexed["is_uncertain"].reindex(entry_keys).fillna(False).astype(bool).to_numpy()
                entry_block_all = pd.Series(False, index=wf.index, dtype=bool)
                entry_block_all.loc[usable.index] = entry_up
                exit_block_all = pd.Series(False, index=wf.index, dtype=bool)
                exit_block_all.loc[usable.index] = exit_down
                exit_rate_all = pd.Series(0.0, index=wf.index, dtype=float)
                exit_rate_all.loc[usable.index] = exit_rate
                unknown_name_all = pd.Series(False, index=wf.index, dtype=bool)
                unknown_name_all.loc[usable.index] = unknown_name
                full = ctx["sample"].get("full_frame")
                if full is not None and "_label0" in full.columns and len(usable):
                    next_lookup = full.set_index(["instrument_id", "trade_date"])["_label0"]
                    next_return = pd.to_numeric(
                        next_lookup.reindex(exit_keys), errors="coerce"
                    ).to_numpy(dtype="float64")
                    exit_next_return_all = pd.Series(np.nan, index=wf.index, dtype=float)
                    exit_next_return_all.loc[usable.index] = next_return
                    extension = np.ones(len(usable), dtype="float64")
                    for i in range(len(usable)):
                        if not bool(exit_down[i]):
                            continue
                        symbol = str(usable.iloc[i]["instrument_id"])
                        pos = int(exit_positions.loc[usable.index[i]])
                        acc = 1.0
                        while pos < len(calendar) and bool(indexed["limit_down"].get((symbol, pd.Timestamp(calendar[pos])), False)):
                            if pos + 1 >= len(calendar):
                                exit_delay_unresolved += 1
                                acc = 1.0
                                break
                            step = pd.to_numeric(pd.Series([next_lookup.get((symbol, pd.Timestamp(calendar[pos])), np.nan)])).iloc[0]
                            if not np.isfinite(step):
                                exit_delay_unresolved += 1
                                acc = 1.0
                                break
                            acc *= 1.0 + float(step)
                            pos += 1
                        # If p advanced at least one day, acc is the actual
                        # price ratio from exit close to the first non-limit day.
                        extension[i] = acc if pos > int(exit_positions.loc[usable.index[i]]) else 1.0
                    exit_extension_all = pd.Series(1.0, index=wf.index, dtype=float)
                    exit_extension_all.loc[usable.index] = extension
                affected = entry_up | exit_down
                tradability_exposure = {
                    "evaluatedRows": int(len(usable)),
                    "entryLimitUpRows": int(entry_up.sum()),
                    "exitLimitDownRows": int(exit_down.sum()),
                    "affectedRows": int(affected.sum()),
                    "affectedShare": float(affected.mean()) if len(affected) else None,
                    "exitDelayUnresolvedRows": int(exit_delay_unresolved),
                    "appliedToBacktest": False,
                    "partial": True,
                    "note": "按板块标准涨跌停候选估算验证窗中‘次日收盘买入受限/到期收盘卖出受限’的暴露；ST/IPO 规则未补齐，仅诊断，未从选股/收益中剔除。",
                }
        except Exception:
            tradability_exposure = None
        rank_win: dict[str, pd.Series] = {}
        score_win: dict[str, pd.Series] = {}
        result_candidates: list[dict[str, Any]] = []
        for fid in factors:
            meta = self.factors.factor_meta(fid)
            vec, _ = self.factors._factor_vector(p["universeSize"], fid)
            raw_w = pd.to_numeric(vec, errors="coerce").replace([np.inf, -np.inf], np.nan).to_numpy(dtype="float64")[
                np.asarray(row_mask, dtype=bool)
            ]
            score_win[fid] = pd.Series(raw_w, index=wf.index)
            tmp = pd.DataFrame({"trade_date": dates_w.to_numpy(), "v": raw_w})
            rank_win[fid] = tmp.groupby("trade_date", sort=False)["v"].rank(pct=True)
            work = pd.DataFrame({"trade_date": dates_w.to_numpy(), "_factor": raw_w, "_label": label_w.to_numpy()})
            ic = _rank_corr_by_date(work)
            train_raw = ic.reindex(train).dropna().to_numpy(dtype="float64")
            direction = 1 if (len(train_raw) == 0 or float(np.mean(train_raw)) >= 0) else -1
            valid = np.isfinite(raw_w)
            coverage = {key: _num(float(valid[mask].mean())) for key, mask in masks.items()}
            train_m = _segment_metrics(ic, train, direction)
            val_m = _segment_metrics(ic, validation, direction)
            candidate = self.research._base_candidate(
                candidate_id=f"single:{fid}:{direction:+d}",
                kind="single",
                name=fid,
                display_name=f"{fid} {'反向' if direction < 0 else '正向'}",
                members=[{"factor": fid, "direction": direction, "weight": 1.0}],
                family=str(meta.get("category") or ""),
                source=f"custom:{meta.get('version')}" if meta.get("source") == "custom" else "Alpha158 catalog",
                expression=str(meta.get("expression") or fid),
                direction=direction,
            )
            candidate["train"] = train_m
            candidate["validation"] = val_m
            candidate["coverage"] = coverage
            candidate.pop("holdout", None)
            score = score_win[fid] * direction
            val_backtest = ResearchService._bucket_backtest(
                score, label_w, wf["trade_date"], validation, p["topPct"], p["costBps"], p["horizon"],
                entry_blocked=entry_block_all, exit_blocked=exit_block_all, unknown_tradability=unknown_name_all,
            )
            candidate["validationBacktest"] = val_backtest
            if entry_block_all is not None:
                constrained_score = score.copy()
                constrained_mask = (
                    entry_block_all if unknown_name_all is None
                    else (entry_block_all | unknown_name_all)
                )
                constrained_score[constrained_mask] = np.nan
                candidate["validationBacktestEntryConstrained"] = ResearchService._bucket_backtest(
                    constrained_score, label_w, wf["trade_date"], validation,
                    p["topPct"], p["costBps"], p["horizon"],
                    exit_blocked=exit_block_all, unknown_tradability=unknown_name_all,
                )
                if exit_rate_all is not None:
                    stress_labels = label_w.copy()
                    stress_labels.loc[exit_block_all] = stress_labels.loc[exit_block_all] - exit_rate_all.loc[exit_block_all]
                    candidate["validationBacktestEntryExitStress"] = ResearchService._bucket_backtest(
                        constrained_score, stress_labels, wf["trade_date"], validation,
                        p["topPct"], p["costBps"], p["horizon"],
                        exit_blocked=exit_block_all, unknown_tradability=unknown_name_all,
                    )
                if exit_next_return_all is not None:
                    valid_delay = exit_block_all & exit_next_return_all.notna()
                    delayed_labels = label_w.copy()
                    delayed_labels.loc[valid_delay] = (
                        (1.0 + label_w.loc[valid_delay]) * (1.0 + exit_next_return_all.loc[valid_delay]) - 1.0
                    )
                    candidate["validationBacktestExitDelayed1d"] = ResearchService._bucket_backtest(
                        constrained_score, delayed_labels, wf["trade_date"], validation,
                        p["topPct"], p["costBps"], p["horizon"],
                        exit_blocked=exit_block_all, unknown_tradability=unknown_name_all,
                    )
                if exit_extension_all is not None:
                    extended_labels = label_w.copy()
                    extended_labels.loc[exit_block_all] = (
                        (1.0 + label_w.loc[exit_block_all]) * exit_extension_all.loc[exit_block_all] - 1.0
                    )
                    candidate["validationBacktestExitDelayed"] = ResearchService._bucket_backtest(
                        constrained_score, extended_labels, wf["trade_date"], validation,
                        p["topPct"], p["costBps"], p["horizon"],
                        exit_blocked=exit_block_all, unknown_tradability=unknown_name_all,
                    )
            checks = [
                _check("trainIc", f"训练窗 RankIC ≥ {p['minTrainIc']:g}", train_m["icMean"], p["minTrainIc"]),
                _check("trainIcir", f"训练窗 ICIR ≥ {p['minTrainIcir']:g}", train_m["icir"], p["minTrainIcir"]),
                _check("validationIc", f"验证窗 RankIC ≥ {p['minValidationIc']:g}", val_m["icMean"], p["minValidationIc"]),
                _check("validationIcir", f"验证窗 ICIR ≥ {p['minValidationIcir']:g}", val_m["icir"], p["minValidationIcir"]),
                _check("coverage", f"验证窗覆盖率 ≥ {p['minCoverage']:.2f}", coverage.get("validation"), p["minCoverage"]),
                _check(
                    "validationBacktestExcess",
                    f"验证窗扣 {p['costBps']:g}bp 后 Top 多头组合超额 > 0",
                    val_backtest.get("excessTotalReturn"), 0.0, ">",
                ),
            ]
            candidate["gate"]["checks"] = checks
            candidate["validationStats"] = ic_diagnostics(
                ic.reindex(validation).dropna() * direction,
                horizon=p["horizon"],
                seed=f"{manifest['snapshotKey']}|validation|{fid}|{direction:+d}",
            )
            candidate["gate"]["passed"] = all(c["passed"] for c in checks)
            candidate["status"] = "screened" if candidate["gate"]["passed"] else "rejected"
            result_candidates.append(candidate)

        # Equal-weight percentile-rank combinations.  Seeds and correlation
        # filtering use TRAIN only; validation is used only to screen them.
        single_by_factor = {
            c["members"][0]["factor"]: c for c in result_candidates if c["kind"] == "single"
        }
        rank_frame = pd.DataFrame({fid: rank_win[fid] for fid in factors})
        train_corr = rank_frame.loc[masks["train"]].corr(min_periods=20)

        def train_ok(candidate: dict[str, Any]) -> bool:
            return all(
                check["passed"] for check in candidate["gate"]["checks"]
                if check["key"] in ("trainIc", "trainIcir")
            )

        seeds: list[str] = []
        for candidate in sorted(
            [c for c in result_candidates if c["kind"] == "single" and train_ok(c)],
            key=lambda c: (-(c["train"]["icir"] if c["train"]["icir"] is not None else -999), c["id"]),
        ):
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

        for spec in combo_specs:
            members = []
            parts: list[pd.Series] = []
            for fid in spec:
                sd = int(single_by_factor[fid]["members"][0]["direction"])
                members.append({"factor": fid, "direction": sd, "weight": _num(1.0 / len(spec), 8)})
                parts.append((rank_win[fid] - 0.5) * sd)
            composite = pd.concat(parts, axis=1).mean(axis=1, skipna=True)
            composite = pd.to_numeric(composite, errors="coerce").replace([np.inf, -np.inf], np.nan)
            work = pd.DataFrame({
                "trade_date": dates_w.to_numpy(),
                "_factor": composite.to_numpy(),
                "_label": label_w.to_numpy(),
            })
            ic = _rank_corr_by_date(work)
            label_text = " + ".join(f"-{fid}" if single_by_factor[fid]["members"][0]["direction"] < 0 else fid for fid in spec)
            candidate_id = "combo:" + "+".join(spec)
            candidate = self.research._base_candidate(
                candidate_id=candidate_id,
                kind="combination",
                name=" + ".join(spec),
                display_name="rank组合: " + label_text,
                members=members,
                family=" + ".join(sorted({str(self.factors.factor_meta(fid).get("category") or "") for fid in spec})),
                source="equal-weight rank combination",
                expression="mean(" + ", ".join(
                    f"{'-' if single_by_factor[fid]['members'][0]['direction'] < 0 else '+'}pct_rank({fid})"
                    for fid in spec
                ) + ")",
                direction=1,
            )
            valid = np.isfinite(composite.to_numpy(dtype="float64"))
            coverage = {key: _num(float(valid[mask].mean())) for key, mask in masks.items()}
            train_m = _segment_metrics(ic, train, 1)
            val_m = _segment_metrics(ic, validation, 1)
            val_backtest = ResearchService._bucket_backtest(
                composite, label_w, wf["trade_date"], validation, p["topPct"], p["costBps"], p["horizon"],
                entry_blocked=entry_block_all, exit_blocked=exit_block_all, unknown_tradability=unknown_name_all,
            )
            constrained_composite = composite.copy()
            if entry_block_all is not None:
                constrained_mask = (
                    entry_block_all if unknown_name_all is None
                    else (entry_block_all | unknown_name_all)
                )
                constrained_composite[constrained_mask] = np.nan
                candidate["validationBacktestEntryConstrained"] = ResearchService._bucket_backtest(
                    constrained_composite, label_w, wf["trade_date"], validation,
                    p["topPct"], p["costBps"], p["horizon"],
                    exit_blocked=exit_block_all, unknown_tradability=unknown_name_all,
                )
                if exit_rate_all is not None:
                    stress_labels = label_w.copy()
                    stress_labels.loc[exit_block_all] = stress_labels.loc[exit_block_all] - exit_rate_all.loc[exit_block_all]
                    candidate["validationBacktestEntryExitStress"] = ResearchService._bucket_backtest(
                        constrained_composite, stress_labels, wf["trade_date"], validation,
                        p["topPct"], p["costBps"], p["horizon"],
                        exit_blocked=exit_block_all, unknown_tradability=unknown_name_all,
                    )
                if exit_next_return_all is not None:
                    valid_delay = exit_block_all & exit_next_return_all.notna()
                    delayed_labels = label_w.copy()
                    delayed_labels.loc[valid_delay] = (
                        (1.0 + label_w.loc[valid_delay]) * (1.0 + exit_next_return_all.loc[valid_delay]) - 1.0
                    )
                    candidate["validationBacktestExitDelayed1d"] = ResearchService._bucket_backtest(
                        constrained_composite, delayed_labels, wf["trade_date"], validation,
                        p["topPct"], p["costBps"], p["horizon"],
                        exit_blocked=exit_block_all, unknown_tradability=unknown_name_all,
                    )
                if exit_extension_all is not None:
                    extended_labels = label_w.copy()
                    extended_labels.loc[exit_block_all] = (
                        (1.0 + label_w.loc[exit_block_all]) * exit_extension_all.loc[exit_block_all] - 1.0
                    )
                    candidate["validationBacktestExitDelayed"] = ResearchService._bucket_backtest(
                        constrained_composite, extended_labels, wf["trade_date"], validation,
                        p["topPct"], p["costBps"], p["horizon"],
                        exit_blocked=exit_block_all, unknown_tradability=unknown_name_all,
                    )
            candidate["train"] = train_m
            candidate["validation"] = val_m
            candidate["coverage"] = coverage
            candidate.pop("holdout", None)
            candidate["validationBacktest"] = val_backtest
            checks = [
                _check("trainIc", f"训练窗 RankIC ≥ {p['minTrainIc']:g}", train_m["icMean"], p["minTrainIc"]),
                _check("trainIcir", f"训练窗 ICIR ≥ {p['minTrainIcir']:g}", train_m["icir"], p["minTrainIcir"]),
                _check("validationIc", f"验证窗 RankIC ≥ {p['minValidationIc']:g}", val_m["icMean"], p["minValidationIc"]),
                _check("validationIcir", f"验证窗 ICIR ≥ {p['minValidationIcir']:g}", val_m["icir"], p["minValidationIcir"]),
                _check("coverage", f"验证窗覆盖率 ≥ {p['minCoverage']:.2f}", coverage.get("validation"), p["minCoverage"]),
                _check(
                    "validationBacktestExcess",
                    f"验证窗扣 {p['costBps']:g}bp 后 Top 多头组合超额 > 0",
                    val_backtest.get("excessTotalReturn"), 0.0, ">",
                ),
            ]
            member_val = [
                single_by_factor[fid]["validation"]["icMean"] for fid in spec
                if single_by_factor[fid]["validation"]["icMean"] is not None
            ]
            best_member = max(member_val) if member_val else None
            incremental = val_m["icMean"] - best_member if val_m["icMean"] is not None and best_member is not None else None
            candidate["incrementalValidationIc"] = _num(incremental)
            candidate["bestMemberValidationIc"] = _num(best_member)
            checks.append(_check("beatsMembers", "组合验证窗 RankIC 高于最佳成员", incremental, 0.0, ">"))
            candidate["gate"]["checks"] = checks
            candidate["validationStats"] = ic_diagnostics(
                ic.reindex(validation).dropna(),
                horizon=p["horizon"],
                seed=f"{manifest['snapshotKey']}|validation|{candidate_id}",
            )
            candidate["gate"]["passed"] = all(c["passed"] for c in checks)
            candidate["status"] = "screened" if candidate["gate"]["passed"] else "rejected"
            result_candidates.append(candidate)

        hac_q = bh_fdr({
            c["id"]: ((c["validationStats"].get("hac") or {}).get("pOneSided"))
            for c in result_candidates
        })
        boot_q = bh_fdr({
            c["id"]: ((c["validationStats"].get("bootstrap") or {}).get("pOneSided"))
            for c in result_candidates
        })
        for candidate in result_candidates:
            candidate["validationStats"]["bhQ"] = hac_q.get(candidate["id"])
            candidate["validationStats"]["bootstrapBhQ"] = boot_q.get(candidate["id"])
        trial_sharpes = [
            value for value in (
                _sharpe_of(_curve_returns(c.get("validationBacktest"))) for c in result_candidates
            ) if value is not None
        ]
        trial_variance = float(np.var(trial_sharpes, ddof=1)) if len(trial_sharpes) >= 2 else None
        for candidate in result_candidates:
            returns = _curve_returns(candidate.get("validationBacktest"))
            candidate["validationStats"]["dsr"] = (
                deflated_sharpe_ratio(
                    returns, n_trials=len(result_candidates), trial_sharpe_variance=trial_variance
                )
                if trial_variance is not None and math.isfinite(trial_variance) and trial_variance > 0
                else None
            )
        validation_returns = {
            c["id"]: {
                str(row.get("date")): float(row["netReturn"])
                for row in ((c.get("validationBacktest") or {}).get("equityCurve") or [])
                if row.get("netReturn") is not None
            }
            for c in result_candidates
        }
        pbo = cscv_pbo(validation_returns, n_splits=10)
        cpcv = cpcv_best_sharpe(validation_returns, n_splits=4)
        # Pre-registered statistical checks for this code version (P2 v2):
        # HAC-BH q <= maxBhQ and the block-bootstrap 5% lower bound above
        # minBootstrapLower.  DSR/PBO remain diagnostics because the short
        # validation window cannot support a calibrated DSR threshold.
        for candidate in result_candidates:
            stats = candidate["validationStats"]
            bootstrap = stats.get("bootstrap") or {}
            candidate["gate"]["checks"].extend([
                _check(
                    "bootstrapLower",
                    f"验证窗 IC 的 block bootstrap 下界 > {p['minBootstrapLower']:g}",
                    bootstrap.get("lower"), p["minBootstrapLower"], ">",
                ),
                _check(
                    "multiplicity",
                    f"验证窗 HAC p 的 BH q ≤ {p['maxBhQ']:g}",
                    stats.get("bhQ"), p["maxBhQ"], "<=",
                ),
            ])
            candidate["gate"]["passed"] = all(c["passed"] for c in candidate["gate"]["checks"])
            candidate["status"] = "screened" if candidate["gate"]["passed"] else "rejected"
        # Redundancy among candidates that passed the numeric gates.
        val_rank = pd.DataFrame({fid: rank_win[fid] for fid in factors}).loc[masks["validation"]]
        val_corr = val_rank.corr(min_periods=20)
        accepted: list[str] = []
        for candidate in sorted(
            [c for c in result_candidates if c["gate"]["passed"] and c["kind"] == "single"],
            key=lambda c: (-(c["validation"]["icir"] if c["validation"]["icir"] is not None else -999), c["id"]),
        ):
            fid = candidate["members"][0]["factor"]
            scored: list[tuple[str, float]] = []
            for other in accepted:
                if fid in val_corr.index and other in val_corr.columns and pd.notna(val_corr.loc[fid, other]):
                    scored.append((other, abs(float(val_corr.loc[fid, other]))))
            scored.sort(key=lambda item: -item[1])
            top_corr = scored[0][1] if scored else 0.0
            related = scored[0][0] if scored else None
            redundant = bool(scored and scored[0][1] >= p["maxCorrelation"])
            candidate["gate"]["checks"].append({
                "key": "redundancy",
                "label": f"与已通过单因子的最大 |截面相关| < {p['maxCorrelation']:.2f}",
                "value": _num(top_corr, 6), "threshold": p["maxCorrelation"], "op": "<",
                "passed": not redundant, **({"related": related} if related else {}),
            })
            if not redundant:
                accepted.append(fid)
        for candidate in result_candidates:
            checks = candidate["gate"]["checks"]
            candidate["gate"]["passed"] = all(bool(c["passed"]) for c in checks)
            candidate["gate"]["failed"] = [c["key"] for c in checks if not c["passed"]]
            candidate["gate"]["failedLabels"] = [c["label"] for c in checks if not c["passed"]]
            candidate["gate"]["passedChecks"] = sum(1 for c in checks if c["passed"])
            candidate["gate"]["totalChecks"] = len(checks)
            candidate["status"] = "screened" if candidate["gate"]["passed"] else "rejected"
            shadow = [
                _check(
                    "entryConstrainedExcess",
                    "次日涨停买受限后验证窗超额 > 0",
                    (candidate.get("validationBacktestEntryConstrained") or {}).get("excessTotalReturn"),
                    0.0, ">",
                ),
                _check(
                    "exitDelayedExcess",
                    "entry 受限 + exit 跌停顺延至可卖后验证窗超额 > 0",
                    (candidate.get("validationBacktestExitDelayed") or {}).get("excessTotalReturn"),
                    0.0, ">",
                ),
            ]
            candidate["tradabilityShadow"] = {
                "passed": all(bool(item["passed"]) for item in shadow),
                "checks": shadow,
                "note": (
                    "已按 requireTradability=true 纳入正式 gate。"
                    if p.get("requireTradability")
                    else "影子门槛，仅供决策是否纳入正式 gate；不改变 status/gate。"
                ),
            }
            if p.get("requireTradability"):
                candidate["gate"]["checks"].extend(shadow)
                gate_checks = candidate["gate"]["checks"]
                candidate["gate"]["passed"] = all(bool(c["passed"]) for c in gate_checks)
                candidate["gate"]["failed"] = [c["key"] for c in gate_checks if not c["passed"]]
                candidate["gate"]["failedLabels"] = [c["label"] for c in gate_checks if not c["passed"]]
                candidate["gate"]["passedChecks"] = sum(1 for c in gate_checks if c["passed"])
                candidate["gate"]["totalChecks"] = len(gate_checks)
                candidate["status"] = "screened" if candidate["gate"]["passed"] else "rejected"
        result_candidates.sort(
            key=lambda c: (
                0 if c["gate"]["passed"] else 1,
                -(c["validation"]["icir"] if c["validation"]["icir"] is not None else -999),
                -(c["validation"]["icMean"] if c["validation"]["icMean"] is not None else -999),
                c["id"],
            )
        )
        return {
            "stage": "screened",
            "snapshotKey": manifest["snapshotKey"],
            "asOf": manifest["asOf"],
            "dataVersion": manifest["dataVersion"],
            "params": {k: v for k, v in p.items() if not k.startswith("minHoldout")},
            "split": self._split_public(split),
            "counts": {
                "evaluated": len(result_candidates),
                "screened": sum(1 for c in result_candidates if c["status"] == "screened"),
                "rejected": sum(1 for c in result_candidates if c["status"] == "rejected"),
                "singleCount": sum(1 for c in result_candidates if c["kind"] == "single"),
                "combinationCount": sum(1 for c in result_candidates if c["kind"] == "combination"),
                "screenedSingles": sum(1 for c in result_candidates if c["kind"] == "single" and c["status"] == "screened"),
                "screenedCombinations": sum(1 for c in result_candidates if c["kind"] == "combination" and c["status"] == "screened"),
                "comboSeeds": len(seeds),
                "tradabilityShadowPassed": sum(1 for c in result_candidates if c["tradabilityShadow"]["passed"]),
            },
            "candidates": result_candidates,
            "thresholds": {k: p[k] for k in (
                "minTrainIc", "minTrainIcir", "minValidationIc", "minValidationIcir",
                "minCoverage", "maxCorrelation", "maxBhQ", "minBootstrapLower",
                "requireTradability",
            )},
            "pbo": pbo,
            "cpcv": cpcv,
            "tradabilityExposure": tradability_exposure,
            "method": {
                "scope": "P2 screen: single factors + train-seeded equal-weight rank combinations; no DSR/PBO yet; statistics are diagnostics only.",
                "screen": "仅使用 train + validation 的因子值与标签；最终留出段不参与方向、去冗余或筛选。",
                "direction": "单因子方向由训练窗 RankIC 均值符号决定。",
                "gate": "train/validation IC/ICIR、验证覆盖率、验证窗扣费 Top 多头超额；单因子验证窗相关性去重，组合还须验证窗 RankIC 高于最佳成员；验证窗 block bootstrap 下界 > minBootstrapLower、HAC p 的 BH q ≤ maxBhQ。requireTradability=true 时（默认 false）还须 entry 涨停买受限后与 exit 跌停顺延后验证超额均 > 0。",
                "statistics": "validationStats 提供 HAC（Newey-West，lag=horizon）、循环块 bootstrap（block=horizon+1，B=1000）、全体候选 BH q 与 DSR；bootstrap 下界与 BH q 已进入 P2 v2 gate，DSR 与批次 pbo 仍仅作诊断。",
                "status": "screened 仅表示通过 train/validation 预筛，不等于通过严格留出。",
                "maxGrade": "research_candidate（G0b 未完成，仍不能到 research_ready）。",
            },
            "durationMs": int((time.time() - started) * 1000),
        }

    # ------------------------------------------------------------------
    # Freeze and reveal
    # ------------------------------------------------------------------
    def _require_batch(self, state: dict[str, Any], batch_id: str, what: str) -> dict[str, Any]:
        slot = state.get(batch_id)
        if slot is None or slot.get("manifest") is None:
            raise ResearchP2Error("BATCH_NOT_FOUND", f"未找到研究批次：{batch_id}")
        if slot.get(what) is None:
            raise ResearchP2Error("BATCH_NOT_READY", f"批次 {batch_id} 尚未完成 {what}")
        return slot

    def freeze(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        info = params if isinstance(params, dict) else {}
        batch_id = str(info.get("batchId") or "")
        state = self._state()
        slot = self._require_batch(state, batch_id, "screen")
        existing = slot.get("freeze")
        if existing is not None:
            requested = info.get("candidateIds")
            if requested is not None and list(requested) != existing.get("candidateIds"):
                raise ResearchP2Error("BATCH_ALREADY_FROZEN", "该批次已按另一候选集合冻结，不能更改")
            return {**deepcopy(existing), "reused": True}
        screen = slot["screen"]
        screened_ids = [c["id"] for c in screen.get("candidates", []) if c.get("status") == "screened"]
        requested = info.get("candidateIds")
        if requested is None:
            ids = screened_ids
        else:
            if not isinstance(requested, list) or not all(isinstance(item, str) for item in requested):
                raise ResearchP2Error("BAD_CANDIDATES", "candidateIds 必须是字符串数组")
            ids = list(dict.fromkeys(requested))
            if any(item not in screened_ids for item in ids):
                raise ResearchP2Error("BAD_CANDIDATES", "只能冻结本批次 status=screened 的候选；rejected 不可冻结")
        if not ids:
            raise ResearchP2Error("NO_SCREENED_CANDIDATE", "本批次没有通过预筛的候选，不能冻结留出")
        freeze = {
            "batchId": batch_id,
            "manifestHash": slot["manifestHash"],
            "candidateIds": ids,
            "frozenAt": _now(),
            "screenSeq": slot.get("screenSeq"),
        }
        self._append("batch_frozen", batch_id, {"freeze": freeze})
        return {**deepcopy(freeze), "reused": False}

    def _legacy_consumed(self, as_of: Any) -> bool:
        path = self.legacy_ledger_path
        if path is None or not path.exists():
            return False
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return any(str(round_row.get("asOf")) == str(as_of) for round_row in raw.get("rounds", []))
        except Exception as exc:  # noqa: BLE001 - never silently bypass a possible consumption
            raise ResearchP2Error("LEGACY_LEDGER_UNREADABLE", f"legacy 台账无法读取，保守拒绝留出：{exc}") from exc

    def holdout_status(self) -> dict[str, Any]:
        health = self.factors.data.health()
        snapshot_key = self._snapshot_key(health)
        state = self._state()
        revealed = [
            slot for slot in state.values()
            if slot.get("reveal") and slot.get("manifest", {}).get("snapshotKey") == snapshot_key
        ]
        legacy = self._legacy_consumed(health.get("asOf"))
        return {
            "snapshotKey": snapshot_key,
            "asOf": health.get("asOf"),
            "consumed": bool(legacy or revealed),
            "reason": "legacy_auto" if legacy else ("strict_reveal" if revealed else None),
            "consumedByBatch": revealed[0].get("batchId") if revealed else None,
            "note": "留出按快照消费；一旦 legacy auto 或任一严格 reveal 看过，同快照不能再次严格揭盲。",
        }

    def reveal(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        info = params if isinstance(params, dict) else {}
        batch_id = str(info.get("batchId") or "")
        state = self._state()
        slot = self._require_batch(state, batch_id, "freeze")
        existing = slot.get("reveal")
        if existing is not None:
            return {**deepcopy(existing), "reused": True}
        manifest = slot["manifest"]
        snapshot_key = manifest["snapshotKey"]
        for other in state.values():
            if other.get("batchId") != batch_id and other.get("reveal") and other.get("manifest", {}).get("snapshotKey") == snapshot_key:
                raise ResearchP2Error("HOLDOUT_CONSUMED", "该快照的严格留出已被另一批次消费；同快照不能再次揭盲。")
        if self._legacy_consumed(manifest.get("asOf")):
            raise ResearchP2Error("HOLDOUT_CONSUMED", "该快照的留出已被 legacy auto 查看；不能用于严格 G4。请等新快照。")
        health = self.factors.data.health()
        if self._snapshot_key(health) != snapshot_key:
            raise ResearchP2Error("SNAPSHOT_CHANGED", "数据快照已变化，冻结批次不能用新数据揭盲；请重新 screen + freeze。")
        result = self._reveal(manifest, slot["screen"], slot["freeze"])
        self._append("holdout_revealed", batch_id, {"reveal": result})
        return {**deepcopy(result), "reused": False}

    def _reveal(self, manifest: dict[str, Any], screen: dict[str, Any], freeze: dict[str, Any]) -> dict[str, Any]:
        started = time.time()
        p = manifest["params"]
        horizon = p["horizon"]
        ctx = self._prepare(p)
        split = ctx["split"]
        manifest_dates = manifest["split"]
        if (
            _date_str(split["train"][0]) != manifest_dates["train"]["start"]
            or _date_str(split["holdout"][-1]) != manifest_dates["holdout"]["end"]
        ):
            raise ResearchP2Error("SNAPSHOT_CHANGED", "重算的切分与已登记清单不一致，拒绝揭盲")
        holdout = split["holdout"]
        holdout_set = set(holdout)
        frame = ctx["frame"]
        base = ctx["base"]
        row_mask = frame["trade_date"].isin(holdout_set).to_numpy()
        hf = frame.loc[row_mask, ["instrument_id", "trade_date"]].reset_index(drop=True)
        dates_h = hf["trade_date"]
        label_h = base.loc[row_mask, "_label"].reset_index(drop=True)
        by_id = {c["id"]: c for c in screen.get("candidates", [])}
        held_ids = set(freeze.get("candidateIds", []))
        results: list[dict[str, Any]] = []
        for candidate_id in freeze.get("candidateIds", []):
            base_candidate = by_id.get(candidate_id)
            if base_candidate is None:
                raise ResearchP2Error("EVIDENCE_CORRUPT", f"冻结候选不在 screen 结果中：{candidate_id}")
            kind = str(base_candidate.get("kind") or "single")
            members = list(base_candidate.get("members") or [])
            if kind == "single":
                fid = members[0]["factor"]
                direction = int(members[0]["direction"])
                vec, _ = self.factors._factor_vector(p["universeSize"], fid)
                raw = pd.to_numeric(vec, errors="coerce").replace([np.inf, -np.inf], np.nan).to_numpy(dtype="float64")[
                    np.asarray(row_mask, dtype=bool)
                ]
                work = pd.DataFrame({"trade_date": dates_h.to_numpy(), "_factor": raw, "_label": label_h.to_numpy()})
                ic = _rank_corr_by_date(work)
                hold_m = _segment_metrics(ic, holdout, direction)
                score = pd.Series(raw, index=hf.index) * direction
                adjusted_ic = ic * direction
            else:
                direction = 1
                parts: list[pd.Series] = []
                for member in members:
                    mfid = str(member["factor"])
                    vec, _ = self.factors._factor_vector(p["universeSize"], mfid)
                    mraw = pd.to_numeric(vec, errors="coerce").replace([np.inf, -np.inf], np.nan).to_numpy(dtype="float64")[
                        np.asarray(row_mask, dtype=bool)
                    ]
                    tmp = pd.DataFrame({"trade_date": dates_h.to_numpy(), "v": mraw})
                    parts.append((tmp.groupby("trade_date", sort=False)["v"].rank(pct=True) - 0.5) * int(member["direction"]))
                composite = pd.concat(parts, axis=1).mean(axis=1, skipna=True)
                composite = pd.to_numeric(composite, errors="coerce").replace([np.inf, -np.inf], np.nan)
                fid = str(base_candidate.get("name") or candidate_id)
                work = pd.DataFrame({"trade_date": dates_h.to_numpy(), "_factor": composite.to_numpy(), "_label": label_h.to_numpy()})
                ic = _rank_corr_by_date(work)
                hold_m = _segment_metrics(ic, holdout, 1)
                score = composite
                adjusted_ic = ic
            hb = ResearchService._bucket_backtest(
                score, label_h, hf["trade_date"], holdout, p["topPct"], p["costBps"], horizon,
            )
            checks = [
                _check("holdoutIc", f"留出窗 RankIC ≥ {p['minHoldoutIc']:g}", hold_m["icMean"], p["minHoldoutIc"]),
                _check(
                    "holdoutBacktestExcess",
                    f"留出窗扣 {p['costBps']:g}bp 后 Top 多头组合超额 > 0",
                    hb.get("excessTotalReturn"), 0.0, ">",
                ),
            ]
            passed = bool(base_candidate["gate"]["passed"] and all(c["passed"] for c in checks))
            holdout_stats = ic_diagnostics(
                adjusted_ic,
                horizon=horizon,
                seed=f"{manifest['snapshotKey']}|holdout|{candidate_id}",
            )
            results.append({
                "id": candidate_id,
                "kind": kind,
                "members": members,
                "factor": fid,
                "direction": direction,
                "screenStatus": base_candidate["status"],
                "holdout": hold_m,
                "holdoutBacktest": hb,
                "holdoutStats": holdout_stats,
                "gate": {
                    "passed": passed,
                    "checks": checks,
                    "failed": [c["key"] for c in checks if not c["passed"]],
                    "failedLabels": [c["label"] for c in checks if not c["passed"]],
                },
                "status": "research_candidate" if passed else "rejected",
                "maxGrade": "research_candidate",
            })
        holdout_hac_q = bh_fdr({
            c["id"]: ((c["holdoutStats"].get("hac") or {}).get("pOneSided"))
            for c in results
        })
        holdout_boot_q = bh_fdr({
            c["id"]: ((c["holdoutStats"].get("bootstrap") or {}).get("pOneSided"))
            for c in results
        })
        for item in results:
            item["holdoutStats"]["bhQ"] = holdout_hac_q.get(item["id"])
            item["holdoutStats"]["bootstrapBhQ"] = holdout_boot_q.get(item["id"])
        trial_sharpes = [
            value for value in (
                _sharpe_of(_curve_returns(c.get("validationBacktest"))) for c in screen.get("candidates", [])
            ) if value is not None
        ]
        trial_variance = float(np.var(trial_sharpes, ddof=1)) if len(trial_sharpes) >= 2 else None
        for item in results:
            item["holdoutStats"]["dsr"] = (
                deflated_sharpe_ratio(
                    _curve_returns(item.get("holdoutBacktest")),
                    n_trials=len(screen.get("candidates", [])),
                    trial_sharpe_variance=trial_variance,
                )
                if trial_variance is not None and math.isfinite(trial_variance) and trial_variance > 0
                else None
            )
        passed_count = sum(1 for c in results if c["gate"]["passed"])
        return {
            "batchId": freeze["batchId"],
            "stage": "revealed",
            "snapshotKey": manifest["snapshotKey"],
            "asOf": manifest["asOf"],
            "revealedAt": _now(),
            "holdout": {"start": manifest["split"]["holdout"]["start"], "end": manifest["split"]["holdout"]["end"], "days": manifest["split"]["holdout"]["days"]},
            "candidates": results,
            "counts": {"evaluated": len(results), "researchCandidate": passed_count, "rejected": len(results) - passed_count},
            "maxGrade": "research_candidate",
            "statistics": "holdoutStats 是留出 IC 的 HAC/block bootstrap/DSR 诊断（BH q 按冻结候选计；DSR 的 N 与 trial Sharpe 方差来自整批 screen 候选），仅报告；最终判定仍是预注册的 IC 与扣费多头超额硬门槛。",
            "note": "严格留出只在本快照消费一次；G0b 未完成，因此最高 research_candidate，不是 research_ready，也不是交易信号。",
            "durationMs": int((time.time() - started) * 1000),
        }

    # ------------------------------------------------------------------
    # Read-only views
    # ------------------------------------------------------------------
    def brief(self) -> dict[str, Any]:
        """Deterministic next-action brief from P2 state; no LLM involved."""
        status = self.holdout_status()
        state = self._state()
        items: list[dict[str, Any]] = []
        for batch_id, slot in state.items():
            manifest = slot.get("manifest") or {}
            screen = slot.get("screen") or {}
            reveal = slot.get("reveal") or {}
            last_seq = max(
                int(slot.get(key) or 0) for key in ("registeredSeq", "screenSeq", "freezeSeq", "revealSeq")
            )
            items.append({
                "batchId": batch_id,
                "snapshotKey": manifest.get("snapshotKey"),
                "asOf": manifest.get("asOf"),
                "stage": "revealed" if reveal else ("frozen" if slot.get("freeze") else ("screened" if screen else "registered")),
                "counts": screen.get("counts") or {},
                "revealCounts": reveal.get("counts") or {},
                "lastSeq": last_seq,
                "slot": slot,
            })
        current = [item for item in items if item["snapshotKey"] == status["snapshotKey"]]
        latest = max(current, key=lambda item: item["lastSeq"]) if current else None
        actions: list[dict[str, Any]] = []
        if latest is None:
            if status["consumed"]:
                actions.append({
                    "code": "WAIT_NEW_SNAPSHOT", "priority": 1, "owner": "time",
                    "title": "等新快照；当前快照不能做严格 G4",
                    "detail": f"当前快照已被 {status.get('reason') or 'legacy'} 看过留出。仍可做 train/validation screen，但 strict reveal 会被拒绝。",
                })
            else:
                actions.append({
                    "code": "RUN_SCREEN", "priority": 1, "owner": "human",
                    "title": "先做严格预筛（仅训练/验证）",
                    "detail": "在「自动研究」顶部严格研究批次面板点「严格预筛」；这不是留出揭盲，不会消费快照留出。",
                })
        else:
            stage = latest["stage"]
            counts = latest["counts"]
            if stage == "registered":
                actions.append({
                    "code": "RUN_SCREEN", "priority": 1, "owner": "human",
                    "title": "补跑 screen",
                    "detail": f"批次 {latest['batchId']} 只登记了清单，还没有 train/validation 预筛结果。",
                })
            elif stage == "screened":
                if int(counts.get("screened") or 0) == 0:
                    actions.append({
                        "code": "NO_SCREENED", "priority": 1, "owner": "human",
                        "title": "本批没有候选通过预筛，不要急着冻结",
                        "detail": "回到假设和因子定义检查；不要在同快照反复换参数直到通过。需要新数据或预注册的新假设。",
                    })
                else:
                    actions.append({
                        "code": "FREEZE", "priority": 1, "owner": "human",
                        "title": f"核对并冻结 {counts.get('screened')} 个 screened 候选",
                        "detail": "冻结后不能更改候选集合；先确认公式、方向、区间与失败 check 都合理。",
                    })
            elif stage == "frozen":
                if status["consumed"]:
                    actions.append({
                        "code": "BLOCKED_HOLDOUT_CONSUMED", "priority": 1, "owner": "time", "blocked": True,
                        "title": "已冻结但留出已消费：不能揭盲",
                        "detail": f"原因 {status.get('reason')}；当前快照的 strict reveal 会被 HOLDOUT_CONSUMED 拒绝。等下一个快照重新 screen + freeze。",
                    })
                else:
                    actions.append({
                        "code": "READY_TO_REVEAL", "priority": 1, "owner": "human",
                        "title": "已冻结，可做一次性揭盲",
                        "detail": "在界面点「准备一次性揭盲…」并二次确认；会永久消费本快照留出并揭示全部冻结候选。",
                    })
            elif stage == "revealed":
                passed = int(latest["revealCounts"].get("researchCandidate") or 0)
                if passed > 0:
                    actions.append({
                        "code": "REVIEW_CANDIDATE", "priority": 1, "owner": "human",
                        "title": f"复核 {passed} 个 research_candidate；不能直接当信号",
                        "detail": "对照 G0b 缺口、成本压力、bootstrap/HAC 诊断、失败 check。最高等级仅为 research_candidate，禁止宣称 research_ready 或交易信号。",
                    })
                else:
                    actions.append({
                        "code": "NO_CANDIDATE_REVEALED", "priority": 1, "owner": "time",
                        "title": "留出没有候选通过，停止在当前快照调参",
                        "detail": "保留失败结果与原因；等待新快照或设计新的预注册假设，不要用同快照再 reveal。",
                    })
        return {
            "snapshotKey": status["snapshotKey"],
            "asOf": status.get("asOf"),
            "holdout": status,
            "batchCount": len(items),
            "currentSnapshotBatchCount": len(current),
            "latest": None if latest is None else {
                "batchId": latest["batchId"], "stage": latest["stage"], "counts": latest["counts"],
                "revealCounts": latest["revealCounts"],
            },
            "actions": sorted(actions, key=lambda item: (bool(item.get("blocked")), item["priority"])),
            "doNot": [
                "不要把 legacy 自动研究/自动闸门结果写成严格 G4。",
                "同一快照不要反复 reveal；需要新快照。",
                "不要把 research_candidate 当作 research_ready 或交易信号。",
            ],
            "methodNote": "确定性简报，由快照留出状态与 append-only batch 阶段生成；不调用 LLM、不改台账。",
        }

    def memory(self) -> dict[str, Any]:
        """Read-only failure memory derived from all strict batches (append-only)."""
        state = self._state()
        grouped: dict[str, dict[str, Any]] = {}
        for batch_id, slot in state.items():
            screen = slot.get("screen")
            manifest = slot.get("manifest") or {}
            if not screen:
                continue
            p = manifest.get("params") or {}
            reveal = slot.get("reveal") or {}
            revealed_by_id = {c["id"]: c for c in reveal.get("candidates", [])}
            for candidate in screen.get("candidates", []):
                members = candidate.get("members") or []
                member_key = "+".join(
                    f"{m.get('factor')}:{int(m.get('direction', 0)):+d}" for m in members
                )
                hypothesis_key = (
                    f"{candidate.get('kind')}|{member_key}|h{p.get('horizon')}"
                    f"|top{p.get('topPct')}|u{p.get('universeSize')}"
                )
                reveal_row = revealed_by_id.get(candidate["id"])
                final_status = (reveal_row or candidate).get("status", candidate.get("status"))
                stage = "revealed" if reveal_row else ("screened" if candidate.get("status") == "screened" else "screen_rejected")
                screen_failed = list((candidate.get("gate") or {}).get("failed") or [])
                holdout_failed = list((reveal_row or {}).get("gate", {}).get("failed") or [])
                attempt = {
                    "batchId": batch_id,
                    "asOf": manifest.get("asOf"),
                    "hypothesisId": p.get("hypothesisId"),
                    "window": p.get("window"),
                    "stage": stage,
                    "status": final_status,
                    "screenStatus": candidate.get("status"),
                    "screenFailed": screen_failed,
                    "holdoutFailed": holdout_failed,
                    "validationIc": (candidate.get("validation") or {}).get("icMean"),
                    "holdoutIc": ((reveal_row or {}).get("holdout") or {}).get("icMean"),
                }
                entry = grouped.setdefault(hypothesis_key, {
                    "hypothesisKey": hypothesis_key,
                    "kind": candidate.get("kind"),
                    "name": candidate.get("name"),
                    "displayName": candidate.get("displayName"),
                    "members": members,
                    "horizon": p.get("horizon"),
                    "topPct": p.get("topPct"),
                    "universeSize": p.get("universeSize"),
                    "attempts": [],
                })
                entry["attempts"].append(attempt)
        for entry in grouped.values():
            attempts = entry["attempts"]
            statuses = [attempt["status"] for attempt in attempts]
            entry["attemptCount"] = len(attempts)
            entry["latestStatus"] = statuses[-1]
            entry["everRejected"] = any(status == "rejected" for status in statuses)
            entry["holdoutRevealedCount"] = sum(1 for attempt in attempts if attempt["stage"] == "revealed")
            entry["statusCounts"] = {status: statuses.count(status) for status in sorted(set(statuses))}
            entry["latest"] = attempts[-1]
            warnings: list[str] = []
            snapshots = [str(attempt.get("asOf")) for attempt in attempts]
            if len(snapshots) > 1 and len(set(snapshots)) == 1:
                warnings.append(f"同一快照已有 {len(snapshots)} 次尝试，属于探索性，不能当独立确认。")
            if any(status == "screened" for status in statuses):
                warnings.append("screen 通过不是严格 G4；必须经冻结后的整批一次性 reveal。")
            if entry["everRejected"]:
                warnings.append("已有 rejected 记录，不要无理由重复；先读失败 check。")
            entry["warnings"] = warnings
        hypotheses = sorted(grouped.values(), key=lambda item: (not item["everRejected"], item["hypothesisKey"]))
        rejected = [item for item in hypotheses if item["everRejected"]]
        return {
            "count": len(hypotheses),
            "rejectedCount": len(rejected),
            "hypotheses": hypotheses,
            "doNotRepeat": [
                {
                    "hypothesisKey": item["hypothesisKey"],
                    "name": item["name"],
                    "latestStatus": item["latestStatus"],
                    "screenFailed": item["latest"].get("screenFailed"),
                    "holdoutFailed": item["latest"].get("holdoutFailed"),
                    "batchId": item["latest"].get("batchId"),
                }
                for item in rejected[:20]
            ],
            "methodNote": "只读失败记忆：从 append-only P2 batch 台账重建；分组键为 kind/成员方向/horizon/topPct/universeSize。不同 window 仍是同 hypothesisKey 的多次尝试；不会自动删除或自动解禁。",
        }

    def list_batches(self) -> dict[str, Any]:
        state = self._state()
        out: list[dict[str, Any]] = []
        for batch_id, slot in state.items():
            manifest = slot.get("manifest") or {}
            screen = slot.get("screen") or {}
            stage = "registered"
            if screen:
                stage = "screened"
            if slot.get("freeze"):
                stage = "frozen"
            if slot.get("reveal"):
                stage = "revealed"
            out.append({
                "batchId": batch_id,
                "createdAt": next((e["ts"] for e in self._events() if e.get("batchId") == batch_id and e["type"] == "batch_registered"), None),
                "asOf": manifest.get("asOf"),
                "stage": stage,
                "evaluated": (screen.get("counts") or {}).get("evaluated"),
                "screened": (screen.get("counts") or {}).get("screened"),
                "frozen": len((slot.get("freeze") or {}).get("candidateIds", [])),
                "researchCandidate": (slot.get("reveal", {}).get("counts") or {}).get("researchCandidate"),
            })
        return {"count": len(out), "batches": list(reversed(out))}

    def detail(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        info = params if isinstance(params, dict) else {}
        batch_id = str(info.get("batchId") or "")
        state = self._state()
        slot = state.get(batch_id)
        if slot is None:
            raise ResearchP2Error("BATCH_NOT_FOUND", f"未找到研究批次：{batch_id}")
        return {
            "batchId": batch_id,
            "manifest": slot.get("manifest"),
            "manifestHash": slot.get("manifestHash"),
            "screen": slot.get("screen"),
            "freeze": slot.get("freeze"),
            "reveal": slot.get("reveal"),
        }
