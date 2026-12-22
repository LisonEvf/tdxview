#!/usr/bin/env python3
"""Check real TDX upstream freshness and the UI's 15-second polling cadence.

Runs the optional live client directly (same path as ``live_service`` in the
worker) and samples quote + intraday + 5m twice, 15 seconds apart.  During the
lunch break the last tick must stay at 11:29 (A-share morning close) while the
fetchedAt timestamps keep advancing; during an active session the last minute
should track the current Shanghai minute.

    python scripts/live-freshness.py
    python scripts/live-freshness.py --symbol CN.SH.603080 --json-out ../docs/test-artifacts/live-freshness.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
WORKER = APP / "worker"
if str(WORKER) not in sys.path:
    sys.path.insert(0, str(WORKER))

from live_service import LiveService  # noqa: E402


def one_sample(live: LiveService, symbol: str) -> dict:
    now = datetime.now()
    started = time.perf_counter()
    quote = live.quote(symbol)
    quote_ms = round((time.perf_counter() - started) * 1000, 1)
    started = time.perf_counter()
    intraday = live.ohlcv(symbol, "intraday")
    intraday_ms = round((time.perf_counter() - started) * 1000, 1)
    started = time.perf_counter()
    five = live.ohlcv(symbol, "5m", limit=2)
    five_ms = round((time.perf_counter() - started) * 1000, 1)
    one = live.ohlcv(symbol, "1m", limit=2)
    minute_blocks = (now.hour * 60 + now.minute)
    lunch = 11 * 60 + 30 <= minute_blocks < 13 * 60
    trading = (9 * 60 + 30 <= minute_blocks < 11 * 60 + 30) or (13 * 60 <= minute_blocks < 15 * 60)
    return {
        "sampledAtLocal": now.isoformat(timespec="seconds"),
        "marketPhase": "lunch_break" if lunch else ("trading" if trading else "closed_or_preopen"),
        "quote": {
            "price": quote.get("price"),
            "changePct": quote.get("changePct"),
            "fetchedAt": quote.get("fetchedAt"),
            "requestMs": quote_ms,
        },
        "intraday": {
            "bars": len(intraday["bars"]),
            "lastWallTime": intraday["bars"][-1].get("wallTime"),
            "lastClose": intraday["bars"][-1].get("close"),
            "requestMs": intraday_ms,
            "quality": intraday["meta"].get("quality"),
        },
        "m5": {
            "lastWallTime": five["bars"][-1].get("wallTime"),
            "lastClose": five["bars"][-1].get("close"),
            "requestMs": five_ms,
        },
        "m1": {
            "lastWallTime": one["bars"][-1].get("wallTime"),
            "lastClose": one["bars"][-1].get("close"),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--symbol", default="CN.SH.603080")
    ap.add_argument("--interval-seconds", type=float, default=15.0)
    ap.add_argument("--json-out", default="")
    args = ap.parse_args()
    if args.interval_seconds <= 0:
        ap.error("--interval-seconds must be positive")

    live = LiveService()
    try:
        started = time.perf_counter()
        status = live.status()
        connect_ms = round((time.perf_counter() - started) * 1000, 1)
        if not status.get("available"):
            raise RuntimeError(f"live upstream unavailable: {status.get('error')}")
        first = one_sample(live, args.symbol)
        time.sleep(args.interval_seconds)
        second = one_sample(live, args.symbol)
        result = {
            "ok": True,
            "transport": "tdx-tcp (outbound only)",
            "host": status.get("host"),
            "port": status.get("port"),
            "connectMs": connect_ms,
            "uiPollIntervalMs": 15000,
            "samplingIntervalSeconds": args.interval_seconds,
            "first": first,
            "second": second,
            "fetchedAtAdvanced": first["quote"]["fetchedAt"] != second["quote"]["fetchedAt"],
            "intradayAdvanced": first["intraday"]["lastWallTime"] != second["intraday"]["lastWallTime"],
            "note": (
                "During lunch break the last intraday minute must remain 11:29 "
                "(morning close) and no afternoon bar may appear; fetchedAt still "
                "advances because the poll itself is refreshed. During trading, "
                "lastWallTime should follow the current Shanghai minute."
            ),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.json_out:
            out = Path(args.json_out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0
    except Exception as exc:
        print(f"LIVE_FRESHNESS_FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        live.close()


if __name__ == "__main__":
    raise SystemExit(main())
