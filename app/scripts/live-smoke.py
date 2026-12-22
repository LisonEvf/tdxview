"""Optional real-network smoke test for the opt-in TDX live channel.

This is NOT part of the offline worker unit suite and is not run by the
default E2E.  It starts the real worker, calls live_status / live_quote /
live_ohlcv over the same stdin JSONL transport Electron uses, and exits
non-zero when the upstream TDX TCP hosts are unreachable.

    python scripts/live-smoke.py
    python scripts/live-smoke.py --symbol CN.SZ.000001
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
REPO = APP.parent
WORKER = APP / "worker" / "tdxview_worker.py"
DEFAULT_WAREHOUSE = REPO / "data" / "warehouse" / "2026_12_parquet"


class WorkerSession:
    def __init__(self) -> None:
        env = os.environ.copy()
        env["TDXVIEW_WAREHOUSE_ROOT"] = str(DEFAULT_WAREHOUSE)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, str(WORKER)],
            cwd=str(APP),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.next_id = 0

    def request(self, method: str, params: dict | None = None) -> dict:
        if self.proc.stdin is None or self.proc.stdout is None:
            raise RuntimeError("worker pipes are unavailable")
        self.next_id += 1
        self.proc.stdin.write(
            json.dumps({"id": self.next_id, "method": method, "params": params or {}}, ensure_ascii=False) + "\n"
        )
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            stderr = self.proc.stderr.read() if self.proc.stderr else ""
            raise RuntimeError(f"worker exited while waiting for {method}: {stderr[-1500:]}")
        message = json.loads(line)
        if not message.get("ok"):
            error = message.get("error") or {}
            raise RuntimeError(f"{method} failed [{error.get('code')}]: {error.get('message')}")
        return message["result"]

    def close(self) -> int:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            return self.proc.wait(timeout=10)
        finally:
            if self.proc.poll() is None:
                self.proc.kill()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="CN.SH.600519")
    parser.add_argument("--json-out", default="")
    args = parser.parse_args()
    if not DEFAULT_WAREHOUSE.exists():
        print(f"warehouse not found: {DEFAULT_WAREHOUSE}", file=sys.stderr)
        return 2

    session = WorkerSession()
    try:
        status = session.request("live_status")
        if not status.get("available"):
            raise RuntimeError(f"live upstream unavailable: {status.get('error')}")
        quote = session.request("live_quote", {"symbol": args.symbol})
        daily = session.request("live_ohlcv", {"symbol": args.symbol, "interval": "1D"})
        intraday = session.request("live_ohlcv", {"symbol": args.symbol, "interval": "intraday"})
        hour = session.request("live_ohlcv", {"symbol": args.symbol, "interval": "1h", "limit": 4})
        if not (quote.get("live") and quote.get("price") and quote.get("source") == "tdx-upstream"):
            raise RuntimeError("live_quote did not return a live TDX quote")
        if not daily.get("bars") or daily.get("meta", {}).get("quality") != "LIVE":
            raise RuntimeError("live_ohlcv 1D did not return LIVE bars")
        if not intraday.get("bars") or intraday.get("meta", {}).get("quality") != "LIVE":
            raise RuntimeError("live_ohlcv intraday did not return LIVE bars")
        if not hour.get("bars") or hour.get("meta", {}).get("quality") != "LIVE":
            raise RuntimeError("live_ohlcv 1h did not return LIVE bars")
        summary = {
            "ok": True,
            "asOfLocal": status.get("checkedAt"),
            "host": status.get("host"),
            "port": status.get("port"),
            "transport": "tdx-tcp (outbound only)",
            "symbol": quote["symbol"],
            "name": quote.get("name"),
            "price": quote.get("price"),
            "changePct": quote.get("changePct"),
            "fetchedAt": quote.get("fetchedAt"),
            "dailyBars": len(daily["bars"]),
            "dailyLastDate": daily["bars"][-1].get("time"),
            "dailyLastClose": daily["bars"][-1].get("close"),
            "intradayBars": len(intraday["bars"]),
            "intradayLastTime": intraday["bars"][-1].get("wallTime"),
            "intradayPrevClose": intraday["meta"].get("prevClose"),
            "hourBars": len(hour["bars"]),
            "hourLastTime": hour["bars"][-1].get("wallTime"),
            "quality": intraday["meta"].get("quality"),
            "source": quote.get("source"),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if args.json_out:
            out = Path(args.json_out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0
    except Exception as exc:
        print(f"LIVE_SMOKE_FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            session.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
