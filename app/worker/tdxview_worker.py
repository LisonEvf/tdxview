"""TDXView local worker — JSON Lines over stdin/stdout, no inbound listener.

Electron starts this process as a child and writes one JSON request per line.
stdout is reserved for protocol messages; diagnostics go to stderr so the
framing cannot be corrupted.  Historical requests stay on the local Parquet
warehouse.  The optional live_* methods make an outbound TDX TCP connection
through the vendored legacy client only after the user enables live quotes.
"""
from __future__ import annotations

import json
import csv
import math
import os
import sys
import threading
import time
import traceback
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# When launched as a PyInstaller onefile executable the worker directory is in
# sys._MEIPASS; normal script execution puts this file's directory on sys.path.
_here = Path(__file__).resolve().parent
if str(_here) not in sys.path:
    sys.path.insert(0, str(_here))

from data_service import DataService  # noqa: E402
from factor_service import FactorService  # noqa: E402
from custom_factor_service import CustomFactorService  # noqa: E402
from live_service import LiveService, LiveUnavailable  # noqa: E402
from research_service import ResearchService  # noqa: E402
from research_p2 import ResearchP2Error, StrictResearchService  # noqa: E402
from hypothesis_service import HypothesisError, HypothesisService  # noqa: E402
from research_data_audit import build_g0b_audit  # noqa: E402
from ingest_service import IngestError, IngestService  # noqa: E402
from backfill_service import BackfillError, BackfillService  # noqa: E402

PROTOCOL_VERSION = 1


def _json_safe(obj: Any) -> Any:
    """Recursively convert numpy/pandas values and non-finite numbers."""
    if obj is None or isinstance(obj, (str, bool, int)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (pd.Timestamp, datetime)):
        return obj.strftime("%Y-%m-%d")
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, (np.ndarray,)):
        return _json_safe(obj.tolist())
    if obj is pd.NA or obj is pd.NaT:
        return None
    try:
        if pd.isna(obj):
            return None
    except (TypeError, ValueError):
        pass
    # Decimal and other numeric-like objects
    if hasattr(obj, "__float__"):
        try:
            v = float(obj)
            return v if math.isfinite(v) else None
        except (TypeError, ValueError, OverflowError):
            pass
    return str(obj)


class RpcError(Exception):
    def __init__(self, code: str, message: str, detail: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


class Worker:
    def __init__(self, warehouse_root: str, cache_dir: str | None):
        self.started = time.time()
        self.data = DataService(warehouse_root)
        custom_dir = str(Path(cache_dir).resolve().parent / "custom-factors") if cache_dir else None
        self.custom_factors = CustomFactorService(custom_dir)
        self.factors = FactorService(self.data, cache_dir, self.custom_factors)
        research_dir = str(Path(cache_dir).resolve().parent / "factor-research") if cache_dir else None
        self.research = ResearchService(self.factors, research_dir)
        research_root = Path(research_dir) if research_dir else None
        self.research_p2 = StrictResearchService(
            self.factors,
            (research_root / "v2") if research_root else None,
            (research_root / "ledger.json") if research_root else None,
        )
        self.hypotheses = HypothesisService(
            (research_root / "v2" / "hypotheses.jsonl") if research_root else None
        )
        self.live = LiveService(self.data._name_for)
        # Post-close collector.  Disabled by default (the persisted setting is
        # explicit opt-in); when disabled the scheduler thread only sleeps.
        self._writer_lock = threading.Lock()
        self.ingest = IngestService(
            self.data,
            cache_dir=cache_dir,
            on_refresh=self._invalidate_data_caches,
            writer_lock=self._writer_lock,
        )
        self.ingest.start()
        self.backfill = BackfillService(
            self.data,
            cache_dir=cache_dir,
            writer_lock=self._writer_lock,
            on_refresh=self._invalidate_data_caches,
        )
        self.warehouse_root = warehouse_root
        self.cache_dir = cache_dir

    def _invalidate_data_caches(self) -> None:
        """Called by IngestService after the warehouse asOf advances."""
        try:
            self.factors.invalidate_data_caches()
        except Exception as exc:  # pragma: no cover - defensive boundary
            sys.stderr.write(f"[tdxview-worker] cache invalidation failed: {exc}\n")

    def dispatch(self, method: str, params: dict[str, Any]) -> Any:
        if not isinstance(params, dict):
            raise RpcError("BAD_PARAMS", "params 必须是对象")
        if method == "ping":
            return {"pong": True, "pid": os.getpid(), "protocolVersion": PROTOCOL_VERSION}
        if method == "health":
            return self.data.health()
        if method == "search":
            return self.data.search(params.get("query", ""), params.get("limit", 20))
        if method == "universe":
            return self.data.universe(
                query=params.get("query", ""),
                market=params.get("market"),
                sort=params.get("sort", "amount"),
                limit=params.get("limit", 80),
                offset=params.get("offset", 0),
            )
        if method == "quote":
            return self.data.quote(params.get("symbol", ""))
        if method == "quotes":
            return self.data.quotes(params.get("symbols", []))
        if method == "ohlcv":
            return self.data.ohlcv(
                params.get("symbol", ""),
                params.get("interval", "1D"),
                params.get("limit"),
                params.get("adjust", "none"),
            )
        if method == "factor_catalog":
            return self.factors.catalog()
        if method == "custom_factor_list":
            return self.factors.custom_catalog()
        if method == "custom_factor_register":
            return self.factors.register_custom_factor(params)
        if method == "factor_series":
            return self.factors.factor_series(
                params.get("symbol", ""),
                params.get("factor", ""),
                params.get("limit", 250),
            )
        if method == "factor_snapshot":
            return self.factors.factor_snapshot(
                params.get("symbol", ""),
                params.get("factors"),
            )
        if method == "factor_detail":
            return self.factors.factor_detail(
                params.get("factor", ""),
                params.get("universeSize", 300),
                params.get("window", 120),
                params.get("limit", 30),
            )
        if method == "backtest":
            return self.factors.backtest(
                params.get("factor", "ROC20"),
                params.get("horizon", 5),
                params.get("topPct", 0.2),
                params.get("costBps", 20),
                params.get("universeSize", 300),
                params.get("window", 120),
            )
        if method == "evaluate_expression":
            return self.factors.evaluate_expression(
                params.get("symbol", ""),
                params.get("interval", "1D"),
                params.get("expression", ""),
                params.get("adjust", "none"),
            )
        if method == "factor_rotation":
            return self.factors.factor_rotation(
                params.get("factors"),
                params.get("horizon", 5),
                params.get("topPct", 0.2),
                params.get("costBps", 20),
                params.get("universeSize", 300),
                params.get("rollingWindow", 40),
                params.get("topKFactors", 3),
                params.get("signalLag", 2),
                params.get("window", 240),
            )
        if method == "factor_research_state":
            return self.research.state(params.get("limit", 8))
        if method == "factor_research_round":
            return self.research.run_round(params)
        if method == "factor_research_round_detail":
            return self.research.round_detail(params.get("roundId") or params.get("id") or "")
        if method.startswith("factor_research_p2_"):
            try:
                if method == "factor_research_p2_screen":
                    return self.research_p2.screen(params)
                if method == "factor_research_p2_freeze":
                    return self.research_p2.freeze(params)
                if method == "factor_research_p2_reveal":
                    return self.research_p2.reveal(params)
                if method == "factor_research_p2_detail":
                    return self.research_p2.detail(params)
                if method == "factor_research_p2_list":
                    return self.research_p2.list_batches()
                if method == "factor_research_p2_holdout_status":
                    return self.research_p2.holdout_status()
                if method == "factor_research_p2_brief":
                    brief = self.research_p2.brief()
                    try:
                        listed = self.hypotheses.list_hypotheses(as_of=str(self.data.health().get("asOf")))
                        brief["dueHypotheses"] = [item for item in listed["hypotheses"] if item.get("due")]
                        brief["dueHypothesisCount"] = listed.get("dueCount", 0)
                        if brief["dueHypothesisCount"]:
                            brief["actions"] = [{
                                "code": "REVIEW_DUE_HYPOTHESES",
                                "priority": 0,
                                "owner": "human",
                                "title": f"{brief['dueHypothesisCount']} 张假设卡到期，先复核",
                                "detail": "打开严格研究面板的「记录人工复核结论」，结合新证据填写 outcome 与理由；到期不等于证伪，也不等于可交易。",
                            }, *brief["actions"]]
                            memory = self.research_p2.memory()
                            workup = []
                            for card in brief["dueHypotheses"]:
                                factors = {str(item).upper() for item in (card.get("factorIds") or [])}
                                matches = []
                                for candidate in memory.get("hypotheses", []):
                                    member_factors = {
                                        str(member.get("factor") or "").upper()
                                        for member in (candidate.get("members") or [])
                                    }
                                    if not (factors & member_factors):
                                        continue
                                    matches.append({
                                        "hypothesisKey": candidate.get("hypothesisKey"),
                                        "latestStatus": candidate.get("latestStatus"),
                                        "attemptCount": candidate.get("attemptCount"),
                                        "screenFailed": candidate.get("latest", {}).get("screenFailed") or [],
                                        "holdoutFailed": candidate.get("latest", {}).get("holdoutFailed") or [],
                                    })
                                if any(item["latestStatus"] == "rejected" for item in matches):
                                    suggested = "已有 rejected 记录；先读失败 check，不要无理由重复试验。"
                                elif matches:
                                    suggested = "已有 P2 记录；核对最新阶段与失败 check，再决定是否换新快照重做。"
                                else:
                                    suggested = "无历史 P2 记录；新快照可先严格预筛。"
                                workup.append({
                                    "hypothesisId": card.get("hypothesisId"),
                                    "factorIds": sorted(factors),
                                    "matches": matches[:8],
                                    "suggestedAction": suggested,
                                })
                            brief["dueWorkup"] = workup
                    except HypothesisError as exc:
                        brief["dueHypotheses"] = []
                        brief["dueHypothesisCount"] = 0
                        brief["hypothesisError"] = str(exc)
                    return brief
                if method == "factor_research_p2_memory":
                    return self.research_p2.memory()
            except ResearchP2Error as exc:
                raise RpcError(exc.code, str(exc)) from exc
        if method == "factor_research_g0b_audit":
            tables_path = self.data.warehouse_root.parent.parent.parent / "schema" / "warehouse_tables.csv"
            rows: list[dict[str, str]] = []
            if tables_path.exists():
                with tables_path.open(encoding="utf-8-sig", newline="") as handle:
                    rows = list(csv.DictReader(handle))
            return build_g0b_audit(self.data.health(), rows)
        if method == "factor_research_tradability_diagnostics":
            return self.data.tradability_diagnostics()
        if method.startswith("factor_research_hypothesis_"):
            try:
                if method == "factor_research_hypothesis_register":
                    payload = dict(params)
                    payload.setdefault("createdAsOf", self.data.health().get("asOf"))
                    return self.hypotheses.register(payload)
                if method == "factor_research_hypothesis_list":
                    return self.hypotheses.list_hypotheses(as_of=str(self.data.health().get("asOf")))
                if method == "factor_research_hypothesis_retire":
                    return self.hypotheses.retire(params)
                if method == "factor_research_hypothesis_review":
                    payload = dict(params)
                    payload.setdefault("asOf", self.data.health().get("asOf"))
                    return self.hypotheses.review(payload)
            except HypothesisError as exc:
                raise RpcError(exc.code, str(exc)) from exc
        if method == "live_status":
            return self.live.status()
        if method == "live_quote":
            try:
                return self.live.quote(params.get("symbol", ""))
            except LiveUnavailable as exc:
                raise RpcError("LIVE_UNAVAILABLE", str(exc)) from exc
        if method == "live_quotes":
            try:
                return self.live.quotes(params.get("symbols", []))
            except LiveUnavailable as exc:
                raise RpcError("LIVE_UNAVAILABLE", str(exc)) from exc
        if method == "live_ohlcv":
            try:
                return self.live.ohlcv(
                    params.get("symbol", ""),
                    params.get("interval", "1D"),
                    params.get("limit"),
                )
            except LiveUnavailable as exc:
                raise RpcError("LIVE_UNAVAILABLE", str(exc)) from exc
        if method == "ingest_status":
            return self.ingest.status()
        if method == "ingest_configure":
            return self.ingest.configure(params.get("enabled"))
        if method == "ingest_run":
            try:
                return self.ingest.run_now(params.get("date"))
            except IngestError as exc:
                raise RpcError("INGEST_BUSY", str(exc)) from exc
        if method == "backfill_status":
            return self.backfill.status()
        if method == "backfill_start":
            try:
                return self.backfill.start(params)
            except BackfillError as exc:
                raise RpcError("BACKFILL_BUSY", str(exc)) from exc
        if method == "backfill_cancel":
            return self.backfill.cancel()
        raise RpcError("UNKNOWN_METHOD", f"未知方法: {method}")

    def run(self) -> int:
        # Force UTF-8 regardless of the Windows console code page.
        try:
            sys.stdin.reconfigure(encoding="utf-8", errors="strict")
            sys.stdout.reconfigure(encoding="utf-8", errors="strict", newline="\n")
        except Exception:
            pass
        out = sys.stdout
        sys.stderr.write(
            f"[tdxview-worker] ready pid={os.getpid()} warehouse={self.warehouse_root}\n"
        )
        sys.stderr.flush()
        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            started = time.time()
            request_id: Any = None
            method = ""
            try:
                req = json.loads(line)
                if not isinstance(req, dict):
                    raise RpcError("BAD_REQUEST", "请求必须是 JSON 对象")
                request_id = req.get("id")
                method = str(req.get("method") or "")
                params = req.get("params") or {}
                result = self.dispatch(method, params)
                payload = {
                    "id": request_id,
                    "ok": True,
                    "result": _json_safe(result),
                    "elapsedMs": round((time.time() - started) * 1000, 1),
                }
            except RpcError as exc:
                payload = {
                    "id": request_id,
                    "ok": False,
                    "error": {"code": exc.code, "message": exc.message},
                    "elapsedMs": round((time.time() - started) * 1000, 1),
                }
            except (ValueError, KeyError, LookupError) as exc:
                payload = {
                    "id": request_id,
                    "ok": False,
                    "error": {"code": "INVALID_ARGUMENT", "message": str(exc)},
                    "elapsedMs": round((time.time() - started) * 1000, 1),
                }
            except Exception as exc:  # pragma: no cover - defensive boundary
                sys.stderr.write(f"[tdxview-worker] {method} failed:\n{traceback.format_exc()}\n")
                sys.stderr.flush()
                payload = {
                    "id": request_id,
                    "ok": False,
                    "error": {"code": "INTERNAL_ERROR", "message": f"{type(exc).__name__}: {exc}"},
                    "elapsedMs": round((time.time() - started) * 1000, 1),
                }
            try:
                out.write(json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
                out.flush()
            except BrokenPipeError:
                return 0
        try:
            self.data.close()
        except Exception:
            pass
        try:
            self.live.close()
        except Exception:
            pass
        try:
            self.ingest.close()
        except Exception:
            pass
        try:
            self.backfill.close()
        except Exception:
            pass
        return 0


def main() -> int:
    warehouse = os.environ.get("TDXVIEW_WAREHOUSE_ROOT") or ""
    if not warehouse:
        # Development fallback: app/worker/tdxview_worker.py -> repo/data/warehouse/...
        candidate = _here.parent.parent / "data" / "warehouse" / "2026_12_parquet"
        warehouse = str(candidate)
    cache_dir = os.environ.get("TDXVIEW_CACHE_DIR") or None
    try:
        worker = Worker(warehouse, cache_dir)
    except Exception:
        sys.stderr.write("[tdxview-worker] failed to start:\n" + traceback.format_exc() + "\n")
        sys.stderr.flush()
        return 2
    return worker.run()


if __name__ == "__main__":
    raise SystemExit(main())
