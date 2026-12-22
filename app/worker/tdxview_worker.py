"""TDXView local worker — JSON Lines over stdin/stdout, no inbound listener.

Electron starts this process as a child and writes one JSON request per line.
stdout is reserved for protocol messages; diagnostics go to stderr so the
framing cannot be corrupted.  Historical requests stay on the local Parquet
warehouse.  The optional live_* methods make an outbound TDX TCP connection
through the vendored legacy client only after the user enables live quotes.
"""
from __future__ import annotations

import json
import math
import os
import sys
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
from live_service import LiveService, LiveUnavailable  # noqa: E402
from research_service import ResearchService  # noqa: E402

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
        self.factors = FactorService(self.data, cache_dir)
        research_dir = str(Path(cache_dir).resolve().parent / "factor-research") if cache_dir else None
        self.research = ResearchService(self.factors, research_dir)
        self.live = LiveService(self.data._name_for)
        self.warehouse_root = warehouse_root
        self.cache_dir = cache_dir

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
