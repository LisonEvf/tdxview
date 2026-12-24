"""Qlib Alpha158 + registered custom factor research and cross-sectional backtests.

The service is read-only and runs inside the local stdio worker.  Factor
research uses the historical PIT daily-amount universe and HFQ prices produced
by ``DataService.load_research_panel``.  It still lacks delisted-history
coverage and trading-constraint/style controls; every response documents those
remaining caveats next to the numbers.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
from collections import OrderedDict
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from data_service import DataService, RESEARCH_DATA_VERSION, _f, _i, calendar_forward_label
from custom_factor_service import CustomFactorService
from qlib_alpha158 import (
    FACTOR_COUNT,
    QLIB_VERSION,
    compute_factor,
    get_catalog,
    get_factor_meta,
)
from qlib_expression import evaluate_expression as evaluate_qlib_expression

DEFAULT_SNAPSHOT_FACTORS = [
    "ROC20",
    "MA20",
    "BETA20",
    "RSQR20",
    "STD20",
    "CORR20",
    "SUMP20",
    "VMA20",
]

_FACTOR_COLUMNS = ["instrument_id", "trade_date", "open", "high", "low", "close", "volume", "amount"]
_CACHE_SCHEMA_VERSION = 2
_VALID_HORIZONS = {1, 5, 10, 20, 40}
_VALID_TOP_PCT = {0.1, 0.2, 0.3, 0.5}
DEFAULT_ROTATION_FACTORS = [
    "ROC20",
    "RSQR20",
    "BETA20",
    "STD20",
    "CORR20",
    "VSUMP20",
    "VSUMD20",
    "CNTP20",
    "QTLU20",
    "RSV20",
    "RANK20",
    "MA20",
    "WVMA20",
    "VSTD20",
    "KMID",
    "KLEN",
]


def _clean_num(x: Any) -> float | None:
    """Return a finite built-in float or None."""
    return _f(x)


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (pd.Timestamp,)):
        return obj.strftime("%Y-%m-%d")
    if isinstance(obj, (date,)):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


class FactorService:
    def __init__(
        self,
        data: DataService,
        cache_dir: str | Path | None = None,
        custom_factors: CustomFactorService | None = None,
    ):
        self.data = data
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.custom_factors = custom_factors
        if self.cache_dir:
            try:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                self.cache_dir = None
        self._samples: dict[int, dict[str, Any]] = {}
        self._factor_vectors: OrderedDict[tuple[int, str], pd.Series] = OrderedDict()
        self._label_vectors: OrderedDict[tuple[int, int], pd.Series] = OrderedDict()
        self._expr_cache: OrderedDict[tuple[str, str, str], dict[str, Any]] = OrderedDict()
        self._rotation_cache: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()
        self._catalog = get_catalog()
        self._as_of: str | None = None

    # ------------------------------------------------------------------
    # Cache helpers
    # ------------------------------------------------------------------
    def _cache_path(self, kind: str, key: dict[str, Any]) -> Path | None:
        if not self.cache_dir:
            return None
        raw = json.dumps(
            {"v": _CACHE_SCHEMA_VERSION, "kind": kind, "qlib": QLIB_VERSION,
             "researchDataVersion": RESEARCH_DATA_VERSION, **key},
            sort_keys=True, ensure_ascii=False,
        )
        digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]
        return self.cache_dir / f"{kind}-{digest}.json"

    def _cache_get(self, kind: str, key: dict[str, Any]) -> dict[str, Any] | None:
        path = self._cache_path(kind, key)
        if not path or not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as fh:
                obj = json.load(fh)
            return obj if isinstance(obj, dict) else None
        except (OSError, ValueError):
            return None

    def _cache_set(self, kind: str, key: dict[str, Any], value: dict[str, Any]) -> None:
        path = self._cache_path(kind, key)
        if not path:
            return
        try:
            tmp = path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as fh:
                json.dump(value, fh, ensure_ascii=False, allow_nan=False, default=_json_default)
            tmp.replace(path)
        except (OSError, ValueError, TypeError):
            pass

    # ------------------------------------------------------------------
    # Catalogue
    # ------------------------------------------------------------------
    def catalog(self) -> dict[str, Any]:
        return self._catalog

    def available_factor_ids(self) -> set[str]:
        ids = {str(item["id"]) for item in self._catalog.get("factors", [])}
        if self.custom_factors is not None:
            ids.update(
                str(record["factorKey"]) for record in self.custom_factors.list_factors().get("factors", [])
            )
        return ids

    def factor_meta(self, factor: str) -> dict[str, Any]:
        return self._check_factor(factor)

    # ------------------------------------------------------------------
    # Sample universe and factors
    # ------------------------------------------------------------------
    def _sample(self, universe_size: int) -> dict[str, Any]:
        universe_size = int(universe_size)
        cached = self._samples.get(universe_size)
        if cached is not None:
            return cached
        panel = self.data.load_research_panel(universe_size)
        sample = {
            "symbols": panel["symbols"],
            "asOf": panel["asOf"].isoformat(),
            "frame": panel["frame"],
            "full_frame": panel["full_frame"],
            "names": panel["names"],
            "quotes": panel["quotes"],
            "size": panel["size"],
            "universeRule": panel["universeRule"],
            "adjustment": panel["adjustment"],
            "dataVersion": panel["dataVersion"],
            "calendar": panel["calendar"],
            "universeLabel": f"每日成交额前 {panel['size']} 只 A 股（历史 PIT 动态样本池）",
            "membershipDates": panel["membershipDates"],
            "membershipPerDateMin": panel["membershipPerDateMin"],
            "membershipPerDateMax": panel["membershipPerDateMax"],
            "unionSymbols": panel["unionSymbols"],
        }
        # A single PIT panel can hold millions of union-history rows.  Keeping
        # several sizes alive (300/500/1000) can exceed the worker memory
        # budget, so switching universe drops the old panel and its vectors.
        if self._samples:
            self._samples.clear()
            self._factor_vectors.clear()
            self._label_vectors.clear()
            self._rotation_cache.clear()
        self._samples[universe_size] = sample
        return sample

    def _factor_vector(self, universe_size: int, factor: str) -> tuple[pd.Series, dict[str, Any]]:
        meta = self._check_factor(factor)
        key = (universe_size, factor, self._factor_cache_token(meta))
        cached = self._factor_vectors.get(key)
        if cached is not None:
            self._factor_vectors.move_to_end(key)
            return cached, meta
        sample = self._sample(universe_size)
        if meta.get("source") == "custom":
            computed = self.custom_factors.evaluate_panel(sample["full_frame"], factor)
        else:
            full = sample["full_frame"][_FACTOR_COLUMNS]
            computed = compute_factor(full, factor)
            computed = pd.to_numeric(computed, errors="coerce").replace([np.inf, -np.inf], np.nan)
        series = computed.iloc[sample["frame"]["_row_id"].to_numpy()].reset_index(drop=True)
        series = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
        self._factor_vectors[key] = series
        while len(self._factor_vectors) > 10:
            self._factor_vectors.popitem(last=False)
        return series, meta

    def _hold_label(self, universe_size: int, horizon: int) -> pd.Series:
        key = (universe_size, horizon)
        cached = self._label_vectors.get(key)
        if cached is not None:
            self._label_vectors.move_to_end(key)
            return cached
        sample = self._sample(universe_size)
        full = sample["full_frame"]
        if horizon <= 0:
            raise ValueError("horizon 必须为正整数")
        full_label = calendar_forward_label(full, sample["calendar"], horizon)
        label = full_label.iloc[sample["frame"]["_row_id"].to_numpy()].reset_index(drop=True)
        self._label_vectors[key] = label
        while len(self._label_vectors) > 8:
            self._label_vectors.popitem(last=False)
        return label

    def _check_factor(self, factor: str) -> dict[str, Any]:
        try:
            return get_factor_meta(factor)
        except KeyError:
            if self.custom_factors is not None:
                try:
                    return self.custom_factors.meta(factor)
                except KeyError:
                    pass
            raise ValueError(f"未知因子：{factor}（Alpha158 传裸 ID；自研因子传完整的 OF_...@version）")

    @staticmethod
    def _factor_cache_token(meta: dict[str, Any]) -> str:
        if meta.get("source") == "custom":
            return f"custom:{meta.get('factorKey')}:{meta.get('formulaHash')}:{meta.get('warmup')}"
        return f"alpha:{meta.get('id')}:{QLIB_VERSION}"

    def custom_catalog(self) -> dict[str, Any]:
        if self.custom_factors is None:
            return {"count": 0, "factors": []}
        return self.custom_factors.list_factors()

    def invalidate_data_caches(self) -> None:
        """Drop in-memory derived caches after the warehouse ``asOf`` moves.

        Disk cache keys already include ``asOf``/``dailyBars``, but these
        OrderedDicts/dicts are process-local and would otherwise keep serving
        the pre-ingest panel, factor vectors, labels, expressions and rotation
        results after ``DataService.refresh()``.
        """
        self._samples.clear()
        self._factor_vectors.clear()
        self._label_vectors.clear()
        self._expr_cache.clear()
        self._rotation_cache.clear()

    def register_custom_factor(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.custom_factors is None:
            raise ValueError("本实例未配置自研因子目录")
        return self.custom_factors.register(payload)

    # ------------------------------------------------------------------
    # Single-symbol factor series and snapshot
    # ------------------------------------------------------------------
    def factor_series(self, symbol: str, factor: str, limit: int = 250) -> dict[str, Any]:
        meta = self._check_factor(factor)
        self.data._validate_symbol(symbol)
        bars = self.data.ohlcv(symbol, "1D", adjust="hfq")
        # Build with simple comprehensions (clearer and faster than row loops).
        frame = pd.DataFrame(
            {
                "instrument_id": symbol,
                "trade_date": [b["time"] for b in bars["bars"]],
                "open": [b["open"] for b in bars["bars"]],
                "high": [b["high"] for b in bars["bars"]],
                "low": [b["low"] for b in bars["bars"]],
                "close": [b["close"] for b in bars["bars"]],
                "volume": [b["volume"] for b in bars["bars"]],
                "amount": [b["amount"] for b in bars["bars"]],
            }
        )
        frame["trade_date"] = pd.to_datetime(frame["trade_date"])
        if meta.get("source") == "custom":
            values = self.custom_factors.evaluate_series(frame, factor).to_numpy(dtype="float64")
        else:
            values = compute_factor(frame, factor).to_numpy(dtype="float64")
        dates = frame["trade_date"].dt.strftime("%Y-%m-%d").to_numpy()
        closes = frame["close"].to_numpy(dtype="float64")
        valid = np.isfinite(values)
        points = [
            {"date": str(dates[i]), "value": _f(values[i]), "close": _f(closes[i])}
            for i in np.flatnonzero(valid)
        ]
        limit = max(10, min(int(limit or 250), 725))
        if len(points) > limit:
            points = points[-limit:]
        vals = np.asarray([p["value"] for p in points], dtype="float64")
        stats = {
            "count": len(points),
            "min": _f(vals.min()) if len(vals) else None,
            "max": _f(vals.max()) if len(vals) else None,
            "mean": _f(vals.mean()) if len(vals) else None,
            "std": _f(vals.std(ddof=1)) if len(vals) > 1 else None,
            "last": _f(vals[-1]) if len(vals) else None,
            "latestDate": points[-1]["date"] if points else None,
        }
        return {
            "symbol": symbol,
            "name": bars.get("name"),
            "factor": meta,
            "dataVersion": RESEARCH_DATA_VERSION,
            "adjustment": bars.get("meta", {}).get("adjustType", "hfq"),
            "points": points,
            "stats": stats,
            "coverage": _f(valid.mean()),
        }

    def factor_snapshot(self, symbol: str, factor_ids: list[str] | None = None) -> dict[str, Any]:
        self.data._validate_symbol(symbol)
        ids = []
        for fid in factor_ids or DEFAULT_SNAPSHOT_FACTORS:
            try:
                self._check_factor(fid)
                ids.append(fid)
            except ValueError:
                continue
        if not ids:
            ids = list(DEFAULT_SNAPSHOT_FACTORS)
        bars = self.data.ohlcv(symbol, "1D", adjust="hfq")
        frame = pd.DataFrame(
            {
                "instrument_id": symbol,
                "trade_date": [b["time"] for b in bars["bars"]],
                "open": [b["open"] for b in bars["bars"]],
                "high": [b["high"] for b in bars["bars"]],
                "low": [b["low"] for b in bars["bars"]],
                "close": [b["close"] for b in bars["bars"]],
                "volume": [b["volume"] for b in bars["bars"]],
                "amount": [b["amount"] for b in bars["bars"]],
            }
        )
        frame["trade_date"] = pd.to_datetime(frame["trade_date"])
        dates = frame["trade_date"].dt.strftime("%Y-%m-%d").to_numpy()
        items = []
        for fid in ids:
            meta = self._check_factor(fid)
            if meta.get("source") == "custom":
                series = self.custom_factors.evaluate_series(frame, fid)
            else:
                series = compute_factor(frame, fid)
            series = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
            valid = series.dropna()
            value = _f(valid.iloc[-1]) if len(valid) else None
            previous = _f(valid.iloc[-2]) if len(valid) > 1 else None
            window = valid.tail(250)
            mean = float(window.mean()) if len(window) else float("nan")
            std = float(window.std(ddof=1)) if len(window) > 1 else float("nan")
            z = (value - mean) / std if value is not None and math.isfinite(std) and std > 1e-15 else None
            percentile = float(window.rank(pct=True).iloc[-1] * 100.0) if len(window) and value is not None else None
            tail = valid.tail(30)
            spark = []
            for dt, v in tail.items():
                try:
                    spark.append({"date": str(dates[int(dt)]), "value": _f(v)})
                except (IndexError, TypeError, ValueError):
                    continue
            items.append(
                {
                    **meta,
                    "value": value,
                    "previous": previous,
                    "change": _f(value - previous) if value is not None and previous is not None else None,
                    "zscore": _f(z),
                    "percentile": _f(percentile),
                    "latestDate": str(dates[int(valid.index[-1])]) if len(valid) else None,
                    "spark": spark,
                    "coverage": _f(valid.notna().mean()),
                }
            )
        return {
            "symbol": symbol,
            "name": bars.get("name"),
            "asOf": dates[-1] if len(dates) else None,
            "dataVersion": RESEARCH_DATA_VERSION,
            "adjustment": bars.get("meta", {}).get("adjustType", "hfq"),
            "items": items,
            "method": {
                "zscoreWindow": "最近 250 个有效交易日（单标的自身历史）",
                "percentileWindow": "最近 250 个有效交易日（单标的自身历史）",
                "note": "因子快照只描述历史分布，不构成未来收益预测。",
            },
        }

    # ------------------------------------------------------------------
    # Cross-sectional factor evaluation
    # ------------------------------------------------------------------
    @staticmethod
    def _rank_corr_by_date(frame: pd.DataFrame) -> pd.Series:
        """Spearman IC by date, requiring at least 20 valid pairs per date."""
        cols = ["trade_date", "_factor", "_label"]
        ev = frame[cols].replace([np.inf, -np.inf], np.nan).dropna().copy()
        if ev.empty:
            return pd.Series(dtype="float64")
        counts = ev.groupby("trade_date")["_factor"].transform("size")
        ev = ev[counts >= 20].copy()
        if ev.empty:
            return pd.Series(dtype="float64")
        ev["_fr"] = ev.groupby("trade_date")["_factor"].rank(method="average")
        ev["_lr"] = ev.groupby("trade_date")["_label"].rank(method="average")
        result: dict[pd.Timestamp, float] = {}
        for dt, group in ev.groupby("trade_date", sort=True):
            if group["_factor"].nunique() < 2 or group["_label"].nunique() < 2:
                continue
            value = group["_fr"].corr(group["_lr"])
            if value is not None and math.isfinite(float(value)):
                result[dt] = float(value)
        return pd.Series(result, dtype="float64").sort_index()

    def factor_detail(
        self,
        factor: str,
        universe_size: int = 300,
        window: int = 120,
        limit: int = 30,
    ) -> dict[str, Any]:
        meta = self._check_factor(factor)
        factor_token = self._factor_cache_token(meta)
        universe_size = max(30, min(int(universe_size or 300), 1000))
        window = max(20, min(int(window or 120), 300))
        limit = max(5, min(int(limit or 30), 100))
        as_of = self.data.health().get("asOf")
        cache_key = {
            "factor": factor,
            "factorDefinition": factor_token,
            "universe": universe_size,
            "window": window,
            "asOf": as_of,
        }
        cached = self._cache_get("detail", cache_key)
        if cached is not None:
            result = dict(cached)
            result["ranking"] = result.get("ranking", [])[:limit]
            return result

        started = time.time()
        sample = self._sample(universe_size)
        frame = sample["frame"]
        factor_vec, _ = self._factor_vector(universe_size, factor)
        work = frame[["instrument_id", "trade_date", "close"]].copy()
        work["_factor"] = factor_vec.to_numpy(dtype="float64")
        work["_label"] = frame["_label0"].to_numpy(dtype="float64")
        work["_label"] = pd.to_numeric(work["_label"], errors="coerce").replace([np.inf, -np.inf], np.nan)

        valid_dates = (
            work.loc[work["_label"].notna() & np.isfinite(work["_factor"]), "trade_date"].drop_duplicates().sort_values()
        )
        eval_dates = set(valid_dates.tail(window).tolist())
        ev = work[work["trade_date"].isin(eval_dates)].copy()
        ic = self._rank_corr_by_date(ev)
        if ic.empty:
            raise ValueError("该因子在当前样本上没有足够的有效截面，无法评价")

        ic_values = ic.to_numpy(dtype="float64")
        ic_mean = float(np.mean(ic_values))
        ic_std = float(np.std(ic_values, ddof=1)) if len(ic_values) > 1 else float("nan")
        icir = ic_mean / ic_std if ic_std and math.isfinite(ic_std) and ic_std > 1e-15 else None
        positive_rate = float(np.mean(ic_values > 0))
        cumulative = np.cumsum(ic_values)
        ic_series = [
            {"date": dt.strftime("%Y-%m-%d"), "ic": _f(v), "cum": _f(c)}
            for dt, v, c in zip(ic.index, ic_values, cumulative)
        ]

        # ---- five-quantile forward-return spread -----------------------
        q = ev.replace([np.inf, -np.inf], np.nan).dropna(subset=["_factor", "_label"]).copy()
        if q.empty:
            quantiles: list[dict[str, Any]] = []
            long_short = None
        else:
            counts = q.groupby("trade_date")["_factor"].transform("size")
            q = q[counts >= 20].copy()
            q["_r"] = q.groupby("trade_date")["_factor"].rank(method="first")
            q["_q"] = q.groupby("trade_date")["_r"].transform(
                lambda s: pd.qcut(s, 5, labels=False) + 1
            )
            qmean = q.groupby("_q")["_label"].mean()
            quantiles = [
                {
                    "q": int(k),
                    "label": f"Q{int(k)}",
                    "avgReturn": _f(qmean.get(k, np.nan)),
                    "count": _i(q.loc[q["_q"] == k, "instrument_id"].nunique()),
                }
                for k in range(1, 6)
            ]
            long_short = _f(qmean.get(5, np.nan) - qmean.get(1, np.nan))

        # ---- latest cross-sectional ranking ----------------------------
        latest_rows = work[work["trade_date"] == frame["trade_date"].max()].dropna(subset=["_factor"]).copy()
        latest_rows = latest_rows[np.isfinite(latest_rows["_factor"])]
        if latest_rows.empty:
            latest_date = work.loc[np.isfinite(work["_factor"]), "trade_date"].max()
            latest_rows = work[work["trade_date"] == latest_date].dropna(subset=["_factor"]).copy()
        else:
            latest_date = frame["trade_date"].max()
        latest_rows = latest_rows.sort_values("_factor", ascending=False).reset_index(drop=True)
        n = len(latest_rows)
        mean_value = float(latest_rows["_factor"].mean()) if n else float("nan")
        std_value = float(latest_rows["_factor"].std(ddof=1)) if n > 1 else float("nan")
        ranking_all: list[dict[str, Any]] = []
        for idx, row in latest_rows.iterrows():
            symbol = str(row["instrument_id"])
            quote = sample["quotes"].get(symbol, {})
            fv = float(row["_factor"])
            z = (fv - mean_value) / std_value if math.isfinite(std_value) and std_value > 1e-15 else None
            ranking_all.append(
                {
                    "rank": int(idx) + 1,
                    "symbol": symbol,
                    "code": quote.get("code") or symbol.rsplit(".", 1)[-1],
                    "name": sample["names"].get(symbol) or quote.get("name"),
                    "price": quote.get("price"),
                    "changePct": quote.get("changePct"),
                    "factorValue": _f(fv),
                    "zscore": _f(z),
                    "percentile": float((n - int(idx)) / n * 100.0) if n else None,
                }
            )
        coverage_latest = float(n / max(1, sample["size"]))

        result = {
            "factor": meta,
            "asOf": as_of,
            "dataVersion": sample["dataVersion"],
            "sample": {
                "size": sample["size"],
                "universeLabel": sample["universeLabel"],
                "universeRule": sample["universeRule"],
                "adjustment": sample["adjustment"],
                "unionSymbols": sample["unionSymbols"],
                "membershipDates": sample["membershipDates"],
                "membershipPerDateMin": sample["membershipPerDateMin"],
                "membershipPerDateMax": sample["membershipPerDateMax"],
                "window": window,
                "evalDays": len(ic),
                "firstEvalDate": ic.index[0].strftime("%Y-%m-%d"),
                "lastEvalDate": ic.index[-1].strftime("%Y-%m-%d"),
                "latestDate": latest_date.strftime("%Y-%m-%d"),
                "latestCrossSectionCount": n,
            },
            "metrics": {
                "rankIc": _f(ic_mean),
                "icStd": _f(ic_std),
                "icir": _f(icir),
                "positiveRate": _f(positive_rate),
                "evalDays": len(ic),
                "coverage": _f(coverage_latest),
                "longShortDaily": long_short,
            },
            "icSeries": ic_series,
            "quantiles": quantiles,
            "ranking": ranking_all[:limit],
            "method": {
                "source": "自研公式 · full-window warmup" if meta.get("source") == "custom" else "Microsoft Qlib Alpha158 · raw feature",
                "label": "Ref($close, -2) / Ref($close, -1) - 1（Qlib Alpha158 日频标签）",
                "ic": "每个交易日截面上的 Spearman RankIC；ICIR = IC 均值 / IC 标准差（未年化）",
                "quantiles": "每个交易日按因子值等频分 5 组，统计下一日 Qlib 标签的均值；多空 = Q5 − Q1",
                "universe": "每个交易日按当日成交额取前 N 只 A 股（历史 PIT）；仓库仅含当前上市标的，退市股缺失，幸存者偏差未完全消除",
                "adjustment": "后复权价格（HFQ，成交量反向调整、成交额不变）；未剔除停牌、涨跌停、ST",
                "warning": "因子统计仅用于本地研究，不预测未来收益，也不构成任何投资建议；未完成行业/市值中性化。",
            },
        }
        self._cache_set("detail", cache_key, result)
        result["ranking"] = ranking_all[:limit]
        return result

    # ------------------------------------------------------------------
    # Cross-sectional factor rotation backtest
    # ------------------------------------------------------------------
    def backtest(
        self,
        factor: str,
        horizon: int = 5,
        top_pct: float = 0.2,
        cost_bps: float = 20.0,
        universe_size: int = 300,
        window: int = 120,
    ) -> dict[str, Any]:
        meta = self._check_factor(factor)
        factor_token = self._factor_cache_token(meta)
        horizon = int(horizon)
        if horizon not in _VALID_HORIZONS:
            raise ValueError("horizon 仅支持 1/5/10/20/40 个交易日")
        top_pct = float(top_pct)
        if top_pct not in _VALID_TOP_PCT:
            raise ValueError("top_pct 仅支持 0.1/0.2/0.3/0.5")
        cost_bps = float(cost_bps)
        if not (0 <= cost_bps <= 200):
            raise ValueError("cost_bps 必须在 0 到 200 之间")
        universe_size = max(30, min(int(universe_size or 300), 1000))
        window = max(40, min(int(window or 120), 300))
        as_of = self.data.health().get("asOf")
        cache_key = {
            "factor": factor,
            "factorDefinition": factor_token,
            "horizon": horizon,
            "topPct": top_pct,
            "costBps": cost_bps,
            "universe": universe_size,
            "window": window,
            "asOf": as_of,
        }
        cached = self._cache_get("backtest", cache_key)
        if cached is not None:
            return cached

        sample = self._sample(universe_size)
        frame = sample["frame"]
        factor_vec, _ = self._factor_vector(universe_size, factor)
        label_vec = self._hold_label(universe_size, horizon)
        work = pd.DataFrame(
            {
                "instrument_id": frame["instrument_id"].to_numpy(),
                "trade_date": frame["trade_date"].to_numpy(),
                "_factor": factor_vec.to_numpy(dtype="float64"),
                "_label": pd.to_numeric(label_vec, errors="coerce").replace([np.inf, -np.inf], np.nan).to_numpy(dtype="float64"),
            }
        )
        valid_dates = (
            work.loc[work["_label"].notna() & np.isfinite(work["_factor"]), "trade_date"].drop_duplicates().sort_values().tolist()
        )
        window_dates = valid_dates[-window:]
        if not window_dates:
            raise ValueError("回测区间内没有有效的因子与持有期收益")
        rebal_dates = window_dates[::horizon]

        equity = 1.0
        benchmark_equity = 1.0
        peak = 1.0
        max_drawdown = 0.0
        period_returns: list[float] = []
        benchmark_returns: list[float] = []
        curve: list[dict[str, Any]] = [
            {"date": pd.Timestamp(window_dates[0]).strftime("%Y-%m-%d"), "equity": 1.0, "benchmark": 1.0}
        ]
        periods: list[dict[str, Any]] = []
        last_holdings: list[dict[str, Any]] = []
        cost = cost_bps / 10000.0

        for dt in rebal_dates:
            cross = work[work["trade_date"] == dt].replace([np.inf, -np.inf], np.nan).dropna(subset=["_factor", "_label"])
            if len(cross) < 20:
                continue
            cross = cross.sort_values("_factor", ascending=False).reset_index(drop=True)
            k = max(1, int(math.ceil(len(cross) * top_pct)))
            selected = cross.iloc[:k]
            gross = float(selected["_label"].mean())
            bench = float(cross["_label"].mean())
            net = gross - cost
            period_returns.append(net)
            benchmark_returns.append(bench)
            equity *= 1.0 + net
            benchmark_equity *= 1.0 + bench
            peak = max(peak, equity)
            max_drawdown = min(max_drawdown, equity / peak - 1.0)
            d_str = pd.Timestamp(dt).strftime("%Y-%m-%d")
            curve.append({"date": d_str, "equity": _f(equity), "benchmark": _f(benchmark_equity)})
            periods.append(
                {
                    "date": d_str,
                    "selectedCount": k,
                    "grossReturn": _f(gross),
                    "benchmarkReturn": _f(bench),
                    "netReturn": _f(net),
                    "equity": _f(equity),
                }
            )
            rows = []
            for _, sel in selected.iterrows():
                quote = sample["quotes"].get(str(sel["instrument_id"]), {})
                rows.append(
                    {
                        "symbol": str(sel["instrument_id"]),
                        "name": sample["names"].get(str(sel["instrument_id"])) or quote.get("name"),
                        "factorValue": _f(sel["_factor"]),
                        "price": quote.get("price"),
                    }
                )
            last_holdings = rows

        if not period_returns:
            raise ValueError("没有足够的横截面，无法完成回测")
        rets = np.asarray(period_returns, dtype="float64")
        bench_rets = np.asarray(benchmark_returns, dtype="float64")
        periods_per_year = 252.0 / horizon
        span = max(1, len(period_returns) * horizon)
        total_return = equity - 1.0
        bench_total = benchmark_equity - 1.0
        annualized = (equity ** (252.0 / span) - 1.0) if equity > 0 else -1.0
        bench_annualized = (benchmark_equity ** (252.0 / span) - 1.0) if benchmark_equity > 0 else -1.0
        vol = float(np.std(rets, ddof=1)) if len(rets) > 1 else float("nan")
        ann_vol = vol * math.sqrt(periods_per_year) if math.isfinite(vol) else float("nan")
        sharpe = (
            float(np.mean(rets) * periods_per_year / ann_vol)
            if math.isfinite(ann_vol) and ann_vol > 1e-15
            else None
        )
        bench_vol = float(np.std(bench_rets, ddof=1)) if len(bench_rets) > 1 else float("nan")
        info_ratio = None
        diff = rets - bench_rets
        diff_std = float(np.std(diff, ddof=1)) if len(diff) > 1 else float("nan")
        if math.isfinite(diff_std) and diff_std > 1e-15:
            info_ratio = float(np.mean(diff) * periods_per_year / (diff_std * math.sqrt(periods_per_year)))

        result = {
            "factor": meta,
            "dataVersion": sample["dataVersion"],
            "params": {
                "horizon": horizon,
                "topPct": top_pct,
                "costBps": cost_bps,
                "universeSize": universe_size,
                "window": window,
                "rebalanceCount": len(period_returns),
            },
            "metrics": {
                "totalReturn": _f(total_return),
                "benchmarkTotalReturn": _f(bench_total),
                "excessTotalReturn": _f(total_return - bench_total),
                "annualizedReturn": _f(annualized),
                "benchmarkAnnualizedReturn": _f(bench_annualized),
                "maxDrawdown": _f(max_drawdown),
                "annualizedVolatility": _f(ann_vol),
                "sharpe": _f(sharpe),
                "winRate": _f(float(np.mean(rets > 0))),
                "beatBenchmarkRate": _f(float(np.mean(rets > bench_rets))),
                "informationRatio": _f(info_ratio),
                "turnoverCostPerRebalanceBps": _f(cost_bps),
            },
            "equityCurve": curve,
            "periods": periods,
            "latestHoldings": last_holdings,
            "method": {
                "signal": "调仓日按因子值从高到低排序（Alpha158 与自研因子均使用后复权、PIT 样本池）",
                "portfolio": f"做多因子值最高的 {int(top_pct * 100)}%（等权），每 {horizon} 个交易日调仓",
                "execution": "按信号日下一收盘价建仓，持有 horizon 个交易日后收盘退出；收益来自 close[t+1+h]/close[t+1]-1",
                "cost": f"每次调仓按组合扣减 {cost_bps:g}bp 双边成本假设（不单独建模冲击成本/滑点）",
                "benchmark": "同一 PIT 日度样本池、同一持有期的等权组合（不计交易成本）",
                "universe": f"每个交易日按当日成交额取前 {universe_size} 只 A 股（历史 PIT）；仓库仅含当前上市标的，退市股缺失，幸存者偏差未完全消除",
                "adjustment": "后复权价格（HFQ，成交量反向调整、成交额不变）；未剔除停牌、涨跌停、ST 等交易约束",
                "warning": "回测结果仅用于本地研究，不代表未来收益，也不构成投资建议。",
            },
        }
        self._cache_set("backtest", cache_key, result)
        return result

    # ------------------------------------------------------------------
    # Walk-forward factor rotation ("错位回测")
    # ------------------------------------------------------------------
    def factor_rotation(
        self,
        factors: list[str] | None = None,
        horizon: int = 5,
        top_pct: float = 0.2,
        cost_bps: float = 20.0,
        universe_size: int = 300,
        rolling_window: int = 40,
        top_k_factors: int = 3,
        signal_lag: int = 2,
        window: int = 240,
    ) -> dict[str, Any]:
        """Walk-forward factor selection with an explicit information lag.

        At each rebalance date ``dt`` the selector only sees daily RankIC
        observations dated at or before ``dt - signal_lag`` trading days.  It
        ranks candidate factors by their trailing rolling ICIR (positive rolling
        IC only), equal-weight averages their cross-sectional percentile ranks
        on ``dt``, and holds the top ``top_pct`` stocks for ``horizon`` days.
        ``signal_lag >= 2`` is enforced because the next-day label used for IC
        is close[t+2]/close[t+1]-1 and is only knowable at t+2.

        The response also carries aligned rolling IC / rolling ICIR series for
        every candidate so the UI can draw how each factor's usefulness changes
        through time.
        """
        raw_factors = factors if isinstance(factors, (list, tuple)) else []
        ids: list[str] = []
        for value in raw_factors:
            if not isinstance(value, str) or not value.strip():
                continue
            fid = value.strip().upper()
            if fid not in ids:
                ids.append(fid)
        if not ids:
            ids = list(DEFAULT_ROTATION_FACTORS)
        if len(ids) > 24:
            raise ValueError("因子轮动的候选因子最多 24 个")
        for fid in ids:
            self._check_factor(fid)
        ids = sorted(ids)
        factor_definitions = tuple(
            self._factor_cache_token(self._check_factor(fid)) for fid in ids
        )

        horizon = int(horizon)
        if horizon not in _VALID_HORIZONS:
            raise ValueError("horizon 仅支持 1/5/10/20/40 个交易日")
        top_pct = float(top_pct)
        if top_pct not in _VALID_TOP_PCT:
            raise ValueError("top_pct 仅支持 0.1/0.2/0.3/0.5")
        cost_bps = float(cost_bps)
        if not (0 <= cost_bps <= 200):
            raise ValueError("cost_bps 必须在 0 到 200 之间")
        universe_size = max(30, min(int(universe_size or 300), 1000))
        rolling_window = max(10, min(int(rolling_window or 40), 120))
        top_k_factors = max(1, min(int(top_k_factors or 3), 5, len(ids)))
        signal_lag = max(2, min(int(signal_lag or 2), 20))
        window = max(60, min(int(window or 240), 500))
        if window <= signal_lag + horizon:
            raise ValueError("window 太短，无法在错位 cutoff 后执行调仓")

        as_of = self.data.health().get("asOf")
        cache_key = {
            "factors": ids,
            "factorDefinitions": list(factor_definitions),
            "horizon": horizon,
            "topPct": top_pct,
            "costBps": cost_bps,
            "universe": universe_size,
            "rollingWindow": rolling_window,
            "topKFactors": top_k_factors,
            "signalLag": signal_lag,
            "window": window,
            "asOf": as_of,
        }
        cache_memory_key = (
            tuple(ids), factor_definitions, horizon, top_pct, cost_bps, universe_size,
            rolling_window, top_k_factors, signal_lag, window, as_of,
        )
        if cache_memory_key in self._rotation_cache:
            self._rotation_cache.move_to_end(cache_memory_key)
            return self._rotation_cache[cache_memory_key]
        cached = self._cache_get("rotation", cache_key)
        if cached is not None:
            self._rotation_cache[cache_memory_key] = cached
            return cached

        started = time.time()
        sample = self._sample(universe_size)
        frame = sample["frame"]
        label_vec = self._hold_label(universe_size, horizon)
        base = pd.DataFrame(
            {
                "instrument_id": frame["instrument_id"].to_numpy(),
                "trade_date": frame["trade_date"].to_numpy(),
                "_label": pd.to_numeric(label_vec, errors="coerce")
                .replace([np.inf, -np.inf], np.nan)
                .to_numpy(dtype="float64"),
            }
        )
        valid_dates = (
            base.loc[base["_label"].notna(), "trade_date"].drop_duplicates().sort_values().tolist()
        )
        if len(valid_dates) < window + signal_lag:
            raise ValueError("有效交易日不足，无法进行错位轮动回测")

        # Enough prior IC observations for the trailing rolling window before
        # the first backtest date, plus the explicit signal lag.
        ic_compute_days = min(len(valid_dates), window + rolling_window + signal_lag + 5)
        tail_dates = set(pd.Timestamp(d) for d in valid_dates[-ic_compute_days:])
        tail_dates_list = [pd.Timestamp(d) for d in valid_dates[-ic_compute_days:]]

        factor_meta: dict[str, dict[str, Any]] = {}
        factor_vectors: dict[str, pd.Series] = {}
        rolling_ic: dict[str, pd.Series] = {}
        rolling_icir: dict[str, pd.Series] = {}
        daily_ic: dict[str, pd.Series] = {}
        for fid in ids:
            meta = self._check_factor(fid)
            factor_meta[fid] = meta
            vec, _ = self._factor_vector(universe_size, fid)
            vec = pd.to_numeric(vec, errors="coerce").replace([np.inf, -np.inf], np.nan)
            factor_vectors[fid] = vec
            work = pd.DataFrame(
                {
                    "trade_date": frame["trade_date"].to_numpy(),
                    "_factor": vec.to_numpy(dtype="float64"),
                    "_label": base["_label"].to_numpy(dtype="float64"),
                }
            )
            work = work[work["trade_date"].isin(tail_dates)]
            ic_values = self._rank_corr_by_date(work)
            if ic_values.empty:
                rolling_ic[fid] = pd.Series(dtype="float64")
                rolling_icir[fid] = pd.Series(dtype="float64")
                daily_ic[fid] = ic_values
                continue
            roll_mean = ic_values.rolling(rolling_window, min_periods=rolling_window).mean()
            roll_std = ic_values.rolling(rolling_window, min_periods=rolling_window).std(ddof=1)
            with np.errstate(divide="ignore", invalid="ignore"):
                roll_ir = roll_mean / roll_std.replace(0, np.nan)
            roll_mean = roll_mean.replace([np.inf, -np.inf], np.nan)
            roll_ir = roll_ir.replace([np.inf, -np.inf], np.nan)
            rolling_ic[fid] = roll_mean
            rolling_icir[fid] = roll_ir
            daily_ic[fid] = ic_values

        backtest_dates = [pd.Timestamp(d) for d in valid_dates[-window:]]
        rebal_dates = backtest_dates[::horizon]
        date_index = {pd.Timestamp(d): i for i, d in enumerate(valid_dates)}
        cost = cost_bps / 10000.0

        equity = 1.0
        benchmark_equity = 1.0
        peak = 1.0
        max_drawdown = 0.0
        period_returns: list[float] = []
        benchmark_returns: list[float] = []
        periods: list[dict[str, Any]] = []
        curve: list[dict[str, Any]] = [
            {
                "date": pd.Timestamp(backtest_dates[0]).strftime("%Y-%m-%d"),
                "equity": 1.0,
                "benchmark": 1.0,
            }
        ]
        last_selected_ids: tuple[str, ...] | None = None
        factor_switch_count = 0
        active_rebalance_count = 0
        factor_usage = {fid: 0 for fid in ids}

        for dt in rebal_dates:
            dt_index = date_index.get(pd.Timestamp(dt))
            if dt_index is None or dt_index < signal_lag:
                continue
            cutoff = pd.Timestamp(valid_dates[dt_index - signal_lag])
            candidates: list[dict[str, Any]] = []
            for fid in ids:
                ric_series = rolling_ic.get(fid)
                rir_series = rolling_icir.get(fid)
                ric = None
                rir = None
                if ric_series is not None and not ric_series.empty:
                    ric = _f(ric_series.asof(cutoff))
                if rir_series is not None and not rir_series.empty:
                    rir = _f(rir_series.asof(cutoff))
                if ric is not None and ric > 0 and rir is not None and math.isfinite(rir):
                    candidates.append({"factor": fid, "rollingIc": ric, "rollingIcir": rir})
            candidates.sort(key=lambda item: (-(item["rollingIcir"] or 0.0), item["factor"]))
            selected_meta = candidates[:top_k_factors]
            selected_ids = tuple(item["factor"] for item in selected_meta)

            if last_selected_ids is not None and selected_ids != last_selected_ids:
                factor_switch_count += 1
            last_selected_ids = selected_ids

            mask = base["trade_date"] == dt
            day_all = base.loc[mask].copy().reset_index(drop=True)
            active = bool(selected_meta)
            if active:
                score_parts: list[pd.Series] = []
                for item in selected_meta:
                    values = factor_vectors[item["factor"]][mask].reset_index(drop=True)
                    score_parts.append(values.rank(pct=True))
                score_frame = pd.concat(score_parts, axis=1)
                composite = score_frame.mean(axis=1, skipna=True)
                day_all["_score"] = composite.to_numpy(dtype="float64")

            day_base = day_all[day_all["_label"].notna()].copy()
            if len(day_base) < 20:
                continue
            bench = float(day_base["_label"].mean())

            gross = 0.0
            net = 0.0
            selected_count = 0
            if active:
                selected_cross = (
                    day_base.replace([np.inf, -np.inf], np.nan)
                    .dropna(subset=["_score", "_label"])
                    .sort_values("_score", ascending=False)
                )
                if selected_cross.empty:
                    active = False
                else:
                    k = max(1, int(math.ceil(len(selected_cross) * top_pct)))
                    selected_count = int(min(k, len(selected_cross)))
                    gross = float(selected_cross.iloc[:selected_count]["_label"].mean())
                    net = gross - cost
                    active_rebalance_count += 1
                    for item in selected_meta:
                        factor_usage[item["factor"]] = factor_usage.get(item["factor"], 0) + 1

            period_returns.append(float(net))
            benchmark_returns.append(float(bench))
            equity *= 1.0 + net
            benchmark_equity *= 1.0 + bench
            peak = max(peak, equity)
            max_drawdown = min(max_drawdown, equity / peak - 1.0)
            d_str = pd.Timestamp(dt).strftime("%Y-%m-%d")
            periods.append(
                {
                    "date": d_str,
                    "cutoffDate": pd.Timestamp(cutoff).strftime("%Y-%m-%d"),
                    "selectedFactors": selected_meta,
                    "active": active,
                    "selectedCount": selected_count,
                    "grossReturn": _f(gross) if active else 0.0,
                    "benchmarkReturn": _f(bench),
                    "netReturn": _f(net),
                    "equity": _f(equity),
                    "benchmark": _f(benchmark_equity),
                }
            )
            curve.append(
                {
                    "date": d_str,
                    "equity": _f(equity),
                    "benchmark": _f(benchmark_equity),
                }
            )

        if not periods:
            raise ValueError("没有足够的有效调仓日，无法完成错位轮动回测")
        rets = np.asarray(period_returns, dtype="float64")
        bench_rets = np.asarray(benchmark_returns, dtype="float64")
        periods_per_year = 252.0 / horizon
        span = max(1, len(periods) * horizon)
        total_return = equity - 1.0
        bench_total = benchmark_equity - 1.0
        annualized = (equity ** (252.0 / span) - 1.0) if equity > 0 else -1.0
        bench_annualized = (benchmark_equity ** (252.0 / span) - 1.0) if benchmark_equity > 0 else -1.0
        vol = float(np.std(rets, ddof=1)) if len(rets) > 1 else float("nan")
        ann_vol = vol * math.sqrt(periods_per_year) if math.isfinite(vol) else float("nan")
        sharpe = (
            float(np.mean(rets) * periods_per_year / ann_vol)
            if math.isfinite(ann_vol) and ann_vol > 1e-15
            else None
        )
        info_ratio = None
        diff = rets - bench_rets
        diff_std = float(np.std(diff, ddof=1)) if len(diff) > 1 else float("nan")
        if math.isfinite(diff_std) and diff_std > 1e-15:
            info_ratio = float(np.mean(diff) * periods_per_year / (diff_std * math.sqrt(periods_per_year)))

        # ---- aligned rolling series for the trend chart -----------------
        # Use the last ``window`` calendar/IC dates so the chart spans the
        # backtest window and every factor has the same x-axis.
        rolling_dates_index: set[pd.Timestamp] = set()
        chart_start = pd.Timestamp(backtest_dates[0])
        for fid in ids:
            series = rolling_ic.get(fid)
            if series is not None and not series.empty:
                rolling_dates_index.update(pd.Timestamp(d) for d in series.index if pd.Timestamp(d) >= chart_start)
        rolling_dates = sorted(rolling_dates_index)
        rolling_rows: list[dict[str, Any]] = []
        for fid in ids:
            ric_series = rolling_ic.get(fid, pd.Series(dtype="float64")).reindex(rolling_dates)
            rir_series = rolling_icir.get(fid, pd.Series(dtype="float64")).reindex(rolling_dates)
            ric_list = [_f(v) for v in ric_series.to_numpy(dtype="float64")]
            rir_list = [_f(v) for v in rir_series.to_numpy(dtype="float64")]
            finite_ric = [v for v in ric_list if v is not None]
            finite_rir = [v for v in rir_list if v is not None]
            meta = factor_meta[fid]
            rolling_rows.append(
                {
                    "id": fid,
                    "title": meta.get("title"),
                    "category": meta.get("category"),
                    "expression": meta.get("expression"),
                    "ic": ric_list,
                    "icir": rir_list,
                    "latestIc": finite_ric[-1] if finite_ric else None,
                    "latestIcir": finite_rir[-1] if finite_rir else None,
                    "meanIc": _f(float(np.mean(finite_ric))) if finite_ric else None,
                    "meanIcir": _f(float(np.mean(finite_rir))) if finite_rir else None,
                    "timesSelected": int(factor_usage.get(fid, 0)),
                }
            )

        result = {
            "asOf": as_of,
            "dataVersion": sample["dataVersion"],
            "params": {
                "factors": ids,
                "horizon": horizon,
                "topPct": top_pct,
                "costBps": cost_bps,
                "universeSize": universe_size,
                "rollingWindow": rolling_window,
                "topKFactors": top_k_factors,
                "signalLag": signal_lag,
                "window": window,
                "rebalanceCount": len(periods),
                "activeRebalanceCount": active_rebalance_count,
                "cashRebalanceCount": len(periods) - active_rebalance_count,
                "factorSwitchCount": factor_switch_count,
                "startDate": periods[0]["date"],
                "endDate": periods[-1]["date"],
            },
            "metrics": {
                "totalReturn": _f(total_return),
                "benchmarkTotalReturn": _f(bench_total),
                "excessTotalReturn": _f(total_return - bench_total),
                "annualizedReturn": _f(annualized),
                "benchmarkAnnualizedReturn": _f(bench_annualized),
                "maxDrawdown": _f(max_drawdown),
                "annualizedVolatility": _f(ann_vol),
                "sharpe": _f(sharpe),
                "winRate": _f(float(np.mean(rets > 0))),
                "beatBenchmarkRate": _f(float(np.mean(rets > bench_rets))),
                "informationRatio": _f(info_ratio),
                "averageSelectedFactors": _f(float(np.mean([len(p["selectedFactors"]) for p in periods]))),
            },
            "equityCurve": curve,
            "periods": periods,
            "rolling": {
                "window": rolling_window,
                "dates": [pd.Timestamp(d).strftime("%Y-%m-%d") for d in rolling_dates],
                "factors": rolling_rows,
                "metric": "滚动 IC = 日度 RankIC 的窗口均值；滚动 ICIR = 窗口均值 / 窗口样本标准差（ddof=1，未年化）",
            },
            "factorUsage": factor_usage,
            "durationMs": int((time.time() - started) * 1000),
            "method": {
                "selection": (
                    f"每个调仓日 dt 仅使用截至 cutoff = dt 前 {signal_lag} 个交易日（或更早）的日度 RankIC，"
                    f"取最近 {rolling_window} 个 IC 观测的滚动均值与 ICIR；只保留滚动 IC > 0 的候选，按滚动 ICIR 从高到低取前 {top_k_factors} 个。"
                ),
                "whyCutoff": "IC 使用 Qlib 次日标签 close[t+2]/close[t+1]-1，该标签到 t+2 才可知；因此信号至少错位 2 个交易日，默认 signalLag=2，禁止设为 0/1。",
                "portfolio": (
                    f"将所选因子的当日截面百分位排名等权平均，做多综合分最高的 {int(top_pct * 100)}% 股票（等权）；"
                    f"若没有滚动 IC > 0 的候选因子则当期为现金（0 收益）；每 {horizon} 个交易日调仓。"
                ),
                "execution": "沿用现有回测：信号日下一收盘价建仓，持有 horizon 个交易日后收盘退出；收益为 close[t+h+1]/close[t+1]-1。",
                "cost": f"每个有效调仓期从多头组合毛收益中扣 {cost_bps:g}bp 双边成本；现金期不收费。",
                "benchmark": "同一 PIT 日度样本池、同一持有期的等权组合（不计成本）。",
                "universe": f"每个交易日按当日成交额取前 {universe_size} 只 A 股（历史 PIT）；仓库仅含当前上市标的，退市股缺失，幸存者偏差未完全消除。",
                "adjustment": "后复权价格（HFQ，成交量反向调整、成交额不变）；未剔除停牌、涨跌停、ST 等交易约束。",
                "warning": "错位只规避了 IC 选择窗口的直接前视；PIT 动态样本池仍缺退市/交易约束/行业风格控制，参数与候选集仍可能带来选择偏差。结果仅供本地研究，不构成投资建议。",
            },
        }
        self._rotation_cache[cache_memory_key] = result
        while len(self._rotation_cache) > 4:
            self._rotation_cache.popitem(last=False)
        self._cache_set("rotation", cache_key, result)
        return result

    # ------------------------------------------------------------------
    # Qlib expression layers on the current chart interval
    # ------------------------------------------------------------------
    def evaluate_expression(
        self,
        symbol: str,
        interval: str,
        expression: str,
        adjust: str = "none",
    ) -> dict[str, Any]:
        """Evaluate a Qlib-style expression on the current chart's bars.

        ``triggers`` are indices into ``bars_resp['bars']`` where the result is
        finite and strictly greater than zero (booleans become 0/1).  ``ranges``
        merges contiguous trigger indices and is rendered as background bands.
        """
        if not isinstance(expression, str):
            raise ValueError("expression 必须是字符串")
        expr = expression.strip()
        if not expr:
            raise ValueError("请输入 Qlib 表达式")
        key = (symbol, interval, expr, str(adjust or "none"))
        cached = self._expr_cache.get(key)
        if cached is not None:
            self._expr_cache.move_to_end(key)
            return cached

        bars_resp = self.data.ohlcv(symbol, interval, adjust=str(adjust or "none"))
        bars = bars_resp["bars"]
        n = len(bars)
        if n == 0:
            raise ValueError("当前周期没有可用于表达式计算的 K 线")
        frame = pd.DataFrame(
            {
                "open": [b.get("open") for b in bars],
                "high": [b.get("high") for b in bars],
                "low": [b.get("low") for b in bars],
                "close": [b.get("close") for b in bars],
                "volume": [b.get("volume") for b in bars],
                "amount": [b.get("amount") for b in bars],
            }
        )
        evaluated = evaluate_qlib_expression(frame, expr)
        numeric = pd.to_numeric(evaluated.values, errors="coerce").to_numpy(dtype="float64")
        finite = np.isfinite(numeric)
        triggered = finite & (numeric > 0.0)
        triggers = [int(i) for i in np.flatnonzero(triggered)]
        ranges: list[dict[str, int]] = []
        if triggers:
            start = prev = triggers[0]
            for idx in triggers[1:]:
                if idx == prev + 1:
                    prev = idx
                else:
                    ranges.append({"from": start, "to": prev})
                    start = prev = idx
            ranges.append({"from": start, "to": prev})
        times = [b.get("time") for b in bars]
        warnings = list(evaluated.warnings)
        if interval != "1D" and evaluated.used_factors:
            warnings.append(
                "内置 Alpha158 因子 ID 在当前非日线周期上按相同窗口公式逐根计算；Qlib 原始定义为日频。"
            )
        if interval != "1D" and "VWAP0" in evaluated.used_factors and not np.isfinite(numeric).any():
            warnings.append("当前分钟周期原始 amount 为空，VWAP0 的结果为 NaN。")
        meta = bars_resp.get("meta", {})
        result = {
            "symbol": symbol,
            "name": bars_resp.get("name"),
            "interval": interval,
            "intervalLabel": meta.get("intervalLabel"),
            "expression": expr,
            "values": [_f(v) for v in numeric],
            "isBoolean": bool(evaluated.is_boolean),
            "triggers": triggers,
            "ranges": ranges,
            "count": len(triggers),
            "rangeCount": len(ranges),
            "lastValue": _f(numeric[-1]),
            "lastTruthy": bool(triggered[-1]),
            "latestTriggerIndex": triggers[-1] if triggers else None,
            "latestTriggerTime": times[triggers[-1]] if triggers else None,
            "lookahead": bool(evaluated.lookahead),
            "usedFields": evaluated.used_fields,
            "usedFactors": evaluated.used_factors,
            "usedOperators": evaluated.used_operators,
            "warnings": warnings,
            "barCount": n,
            "firstTime": times[0] if times else None,
            "lastTime": times[-1] if times else None,
            "source": meta.get("sourceTable"),
            "adjustLabel": meta.get("adjustLabel"),
            "note": "表达式基于当前图表周期的 K 线计算；触发定义为结果有限且 > 0（布尔 True = 1）。",
            "method": {
                "fields": "支持 $open / $high / $low / $close / $volume / $amount / $vwap",
                "factors": "额外支持直接引用内置 Alpha158 因子 ID（例如 ROC20、RSQR60）",
                "operators": "支持 Qlib 风格的字段、算术、比较与滚动算子；当前周期计算",
                "warning": "表达式由用户输入，仅用于本地研究；Ref/Delta 负数属于未来引用，回测/交易前请检查。",
            },
        }
        self._expr_cache[key] = result
        while len(self._expr_cache) > 32:
            self._expr_cache.popitem(last=False)
        return result


__all__ = ["FactorService", "DEFAULT_SNAPSHOT_FACTORS"]
