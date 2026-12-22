#!/usr/bin/env python3
"""Fetch second-precision trades on demand and store canonical md.trade_tick.

TDX standard/ex transaction docs only carry minute timestamps, while
`mac.SymbolTransaction` (0x122F) carries `time_sec` seconds.  TDXView has no
HTTP server, so this tool uses the same local `live_service.LiveService`
outbound TDX client the optional live chart uses:

    python tools/ingest_second_ticks.py CN.SH.600000 --date 2026-12-21

The tool writes ONE requested instrument-day partition of canonical
`md.trade_tick`; it deliberately does not bulk backfill the market.  The
`md.bar_5s` view in schema/warehouse_views.sql aggregates these seconds-level
rows into 5-second K-lines (volume * 100: MAC A-share vol is in lots).

Re-running the same symbol/date replaces only that instrument's
`mac.SymbolTransaction` rows in the date partition (idempotent at the
instrument-day level).  This is the on-demand ingest counterpart of the
optional live overlay; it writes a canonical base partition and never runs
automatically.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
WORKER_DIR = REPO / "app" / "worker"
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from live_service import LiveService  # noqa: E402

DEFAULT_ROOT = REPO / "data" / "warehouse" / "2026_12_parquet"
SOURCE_PROTOCOL = "mac.SymbolTransaction"

COLUMNS = [
    "instrument_id", "market_key", "trade_date", "event_at", "event_time_raw",
    "time_basis", "seq_in_day", "seq_basis", "row_ordinal", "price", "volume",
    "volume_unit", "volume_multiplier", "volume_shares", "side", "side_raw",
    "trade_count", "source_protocol", "batch_id", "observed_at", "quality", "extra",
]

SIDE = {0: "BUY", 1: "SELL", 2: "NEUTRAL", 5: "AFTER_HOURS"}


def split_symbol(symbol: str) -> tuple[str, str]:
    parts = symbol.strip().upper().split(".")
    if len(parts) == 3 and parts[0] == "CN" and parts[1] in ("SH", "SZ", "BJ"):
        return f"CN.{parts[1]}", parts[2]
    raise SystemExit(f"use CN.SH.600000 / CN.SZ.000001 form, got {symbol!r}")


def collect_day(symbol: str, trade_date: str, page_size: int = 1000,
                max_pages: int = 500):
    """Return (time-sorted (seq, time_sec, tx, flag), total, pages).

    The parser/client keeps raw page offsets as ``seq``.  The upstream pages
    arrive newest-first; ``to_canonical`` enumerates this time-sorted view
    for `row_ordinal`, matching the existing sample and 5s view contract.
    """
    live = LiveService()
    try:
        result = live.second_transactions(
            symbol, trade_date, page_size=page_size, max_pages=max_pages
        )
    finally:
        live.close()
    all_rows = []
    for item in result["items"]:
        all_rows.append(
            (item["seq"], item["time_sec"], item, int(item.get("flag", 0) or 0))
        )
    all_rows.sort(key=lambda x: (x[1], x[0]))
    if result["total"] > result["received"]:
        print(
            f"warning: pagination stopped at {result['received']}/{result['total']} rows",
            file=sys.stderr,
        )
    return all_rows, result["total"], result["pages"]


def to_canonical(symbol: str, trade_date: str, rows, observed_at: datetime,
                 batch_id: str):
    market_key, _ = split_symbol(symbol)
    dt_date = datetime.strptime(trade_date, "%Y-%m-%d").date()
    out = []
    for ordinal, (seq, time_sec, tx, flag) in enumerate(rows):
        if not (0 <= time_sec < 86400):
            raise ValueError(f"invalid time_sec={time_sec}")
        event_at = datetime.combine(dt_date, datetime.min.time()) + timedelta(seconds=time_sec)
        price = Decimal(str(tx["price"])).quantize(Decimal("0.000001"),
                                                    rounding=ROUND_HALF_UP)
        vol = int(tx["vol"])
        bs = int(tx.get("bs_flag", 0))
        extra = {"flag": flag}
        if "price_bits" in tx:
            extra["price_bits"] = tx["price_bits"]
        out.append((
            symbol, market_key, dt_date, event_at, time_sec,
            "SECONDS_SINCE_MIDNIGHT", seq, "PAGE_OFFSET", ordinal, price, vol,
            "LOT", 100, vol * 100, SIDE.get(bs, "UNKNOWN"), bs,
            int(tx.get("trade_count", 0) or 0), SOURCE_PROTOCOL, batch_id,
            observed_at, "OK", json.dumps(extra, separators=(",", ":")),
        ))
    return out


def empty_contract(con, root: Path):
    contract = root / "_schema" / "md.trade_tick.parquet"
    if not contract.exists():
        raise FileNotFoundError(contract)
    con.execute("CREATE TEMP TABLE new_rows AS "
                "SELECT * FROM read_parquet(?) LIMIT 0", [str(contract)])
    actual = [r[0] for r in con.execute("DESCRIBE new_rows").fetchall()]
    if actual != COLUMNS:
        raise RuntimeError(f"md.trade_tick contract columns changed: {actual}")


def merge_and_write(root: Path, symbol: str, trade_date: str, new_rows) -> tuple[int, Path]:
    con = duckdb.connect()
    empty_contract(con, root)
    con.executemany(
        "INSERT INTO new_rows VALUES (" +
        ",".join(["?"] * 21) + ", CAST(? AS JSON))",
        [tuple(r) for r in new_rows])
    y, m, d = trade_date.split("-")
    target = (root / "md" / "trade_tick" / f"year={y}" / f"month={m}" /
              f"trade_date={trade_date}" / "data_0.parquet")
    con.execute("CREATE TEMP TABLE merged AS SELECT * FROM read_parquet(?) "
                "WHERE 1=0", [str(root / "_schema" / "md.trade_tick.parquet")])
    if target.exists():
        # DuckDB auto-detects year=/month=/trade_date= in the path; read the
        # file without hive expansion (the file itself has the 22 columns).
        con.execute("INSERT INTO merged SELECT * FROM read_parquet(?, hive_partitioning=false)",
                    [str(target)])
        con.execute("DELETE FROM merged WHERE instrument_id=? AND source_protocol=?",
                    [symbol, SOURCE_PROTOCOL])
    con.execute("INSERT INTO merged BY NAME SELECT * FROM new_rows")
    total = con.execute("SELECT count(*) FROM merged").fetchone()[0]
    target.parent.mkdir(parents=True, exist_ok=True)
    staging_name = (f"trade_tick_{trade_date}_{symbol.replace('.', '_')}_" +
                    datetime.now().strftime("%Y%m%d_%H%M%S") + ".parquet")
    staging = root / "_staging" / staging_name
    staging.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY (SELECT * FROM merged ORDER BY instrument_id, trade_date, "
                f"event_time_raw, row_ordinal, seq_in_day) TO '{staging.as_posix()}' "
                "(FORMAT PARQUET, COMPRESSION ZSTD)")
    # Fail loudly if we wrote an unexpected shape before replacing the published file.
    got = [r[0] for r in con.execute("DESCRIBE SELECT * FROM read_parquet(?)",
                                     [str(staging)]).fetchall()]
    if got != COLUMNS:
        raise RuntimeError(f"staged trade_tick schema mismatch: {got}")
    os.replace(staging, target)
    con.close()
    return total, target


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("symbol", help="CN.SH.600000 / CN.SZ.000001 / CN.BJ.xxxxxx")
    ap.add_argument("--date", required=True, help="trade date YYYY-MM-DD")
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT,
                    help="canonical Parquet root (default data/warehouse/2026_12_parquet)")
    ap.add_argument("--page-size", type=int, default=1000,
                    help="MAC SymbolTransaction page size (default 1000)")
    ap.add_argument("--max-pages", type=int, default=500,
                    help="safety page cap (default 500)")
    ap.add_argument("--dry-run", action="store_true",
                    help="fetch + count only; do not write md/trade_tick")
    args = ap.parse_args(argv)
    if not (1 <= args.page_size <= 1000):
        ap.error("--page-size must be 1..1000")
    symbol = args.symbol.upper()
    split_symbol(symbol)  # validate early
    datetime.strptime(args.date, "%Y-%m-%d")  # validate early

    rows, total, pages = collect_day(symbol, args.date, args.page_size, args.max_pages)
    if not rows:
        print(f"no second-precision transactions for {symbol} {args.date}")
        return 1
    print(f"{symbol} {args.date}: pages={pages} total={total} fetched={len(rows)}")
    if args.dry_run:
        return 0 if rows else 1
    observed = datetime.now(timezone.utc).replace(tzinfo=None)
    batch = f"{SOURCE_PROTOCOL}:{symbol}:{args.date}:{observed.strftime('%Y%m%dT%H%M%S.%fZ')}"
    new_rows = to_canonical(symbol, args.date, rows, observed, batch)
    out_total, target = merge_and_write(args.root, symbol, args.date, new_rows)
    print(f"date_partition_rows={out_total}")
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
