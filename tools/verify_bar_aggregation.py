#!/usr/bin/env python3
"""Verify the base-only storage + read-time K-line aggregation contract.

Storage policy: only 分时 minute points (`md.intraday_minute`), second-precision
trades (`md.trade_tick`, MAC SymbolTransaction) and base K-lines `md.bar`
freq='5m' / '1d' are persisted.  `schema/warehouse_views.sql` derives
1m/3m (CLOSE_ONLY from minute points), 5s (from second ticks), 10m/15m/30m/60m
(from 5m, session anchored) and 1w/1mo/1q/1y (from 1d) at read time via
`md.bar_all`.

This tool:
  * loads the real warehouse views and checks the derived views against
    independently computed aggregates for a real symbol;
  * checks the actual intraday minute→1m and 1m→3m views on real rows;
  * creates an isolated synthetic 5m day (48 bars, lunch break included) and
    runs the *actual* derived view statement extracted from warehouse_views.sql
    to verify session-aware 10m/15m/30m/60m OHLCV aggregation;
  * runs the actual md.bar_5s statement over synthetic second ticks to verify
    auction folds/clamps, half-open 5s buckets and AFTER_HOURS exclusion.

The current warehouse has no 5m rows yet (md.bar holds only 1d).  The real 5m
branch is therefore reported as pending, while the synthetic test proves the
view logic is ready for when that base is backfilled.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
DEFAULT_ROOT = REPO / "data" / "warehouse" / "2026_12_parquet"
VIEWS_SQL = REPO / "schema" / "warehouse_views.sql"


def load_views(con, root: Path):
    sql = VIEWS_SQL.read_text(encoding="utf-8")
    sql = sql.replace("data/warehouse/2026_12_parquet", root.as_posix())
    con.execute(sql)


def view_statement(sql: str, name: str) -> str:
    marker = "CREATE OR REPLACE VIEW " + name
    start = sql.index(marker)
    end = sql.index(";", start) + 1
    return sql[start:end]


def d(v):
    return None if v is None else Decimal(str(v))


def check_real(con):
    base_freqs = [r[0] for r in con.execute(
        "SELECT DISTINCT freq FROM md.bar ORDER BY 1").fetchall()]
    assert set(base_freqs) <= {"5m", "1d"}, f"derived rows leaked into md.bar: {base_freqs}"

    latest = con.execute("SELECT max(trade_date) FROM md.bar WHERE freq='1d'").fetchone()[0]
    symbol = "CN.SH.600000"
    exists = con.execute(
        "SELECT count(*) FROM md.bar WHERE instrument_id=? AND freq='1d'", [symbol]).fetchone()[0]
    if not exists:
        symbol = con.execute(
            "SELECT instrument_id FROM md.bar WHERE freq='1d' LIMIT 1").fetchone()[0]
    print(f"real: base md.bar freqs={base_freqs}; sample symbol={symbol}; latest daily={latest}")

    # All aggregatable periods appear through the single read view.
    seen = {r[0] for r in con.execute(
        "SELECT DISTINCT freq FROM md.bar_all WHERE instrument_id=? "
        "AND trade_date BETWEEN ? AND ?",
        [symbol, latest - timedelta(days=8), latest + timedelta(days=8)]).fetchall()}
    want = {"1d", "1m", "3m", "5s", "1w", "1mo", "1q", "1y"}
    assert want <= seen, f"missing derived frequencies in md.bar_all: {want - seen}; got {seen}"
    print("  md.bar_all derived freqs present:", ",".join(sorted(want)))

    # ---- intraday minute -> 1m view (CLOSE_ONLY) ---------------------------
    n1 = con.execute(
        "SELECT count(*) FROM md.bar_1m WHERE instrument_id=? AND trade_date=?",
        [symbol, latest]).fetchone()[0]
    nsrc = con.execute(
        "SELECT count(*) FROM md.intraday_minute WHERE instrument_id=? AND trade_date=? "
        "AND minute_at IS NOT NULL", [symbol, latest]).fetchone()[0]
    assert n1 == nsrc and n1 > 0, (n1, nsrc)
    mismatch = con.execute(
        """SELECT count(*) FROM md.bar_1m b
           JOIN md.intraday_minute m
             ON m.instrument_id=b.instrument_id AND m.trade_date=b.trade_date
            AND m.minute_at + INTERVAL 1 MINUTE = b.bar_time
           WHERE b.instrument_id=? AND b.trade_date=?
             AND (b.close <> m.last_price OR b.volume <> m.volume_shares
                  OR b.open IS NOT NULL OR b.high IS NOT NULL OR b.low IS NOT NULL
                  OR b.ohlc_quality <> 'CLOSE_ONLY'
                  OR b.pre_close IS NOT NULL)""",
        [symbol, latest]).fetchone()[0]
    assert mismatch == 0, f"{mismatch} 1m rows disagree with md.intraday_minute"
    print(f"  1m from intraday: {n1} rows, close=last_price, open/high/low NULL, CLOSE_ONLY OK")

    # ---- 1m view -> 3m view (must stay CLOSE_ONLY, no fabricated OHLC) -----
    n3 = con.execute(
        "SELECT count(*) FROM md.bar_3m WHERE instrument_id=? AND trade_date=?",
        [symbol, latest]).fetchone()[0]
    assert n3 == (n1 + 2) // 3, (n3, n1)
    first3 = con.execute(
        "SELECT close, volume FROM md.bar_1m WHERE instrument_id=? AND trade_date=? "
        "ORDER BY bar_time LIMIT 3", [symbol, latest]).fetchall()
    first = con.execute(
        "SELECT close, volume, open, high, low, ohlc_quality FROM md.bar_3m "
        "WHERE instrument_id=? AND trade_date=? ORDER BY bar_time LIMIT 1",
        [symbol, latest]).fetchone()
    assert d(first[0]) == d(first3[-1][0])
    assert int(first[1]) == sum(int(r[1]) for r in first3)
    assert first[2] is None and first[3] is None and first[4] is None
    assert first[5] == "CLOSE_ONLY"
    print(f"  3m from 1m: {n3} rows, close-only OHLC preserved, volume summed OK")

    # ---- second-precision trade_tick -> 5s bars ---------------------------
    tick_date, tick_symbol = con.execute(
        "SELECT trade_date, instrument_id FROM md.trade_tick "
        "ORDER BY trade_date DESC, instrument_id LIMIT 1").fetchone()
    n5 = con.execute(
        "SELECT count(*) FROM md.bar_5s WHERE instrument_id=? AND trade_date=?",
        [tick_symbol, tick_date]).fetchone()[0]
    assert n5 > 0, "md.trade_tick has rows but md.bar_5s is empty"
    first = con.execute(
        "SELECT bar_time, open, high, low, close, volume, amount, bar_count, ohlc_quality "
        "FROM md.bar_5s WHERE instrument_id=? AND trade_date=? ORDER BY bar_time LIMIT 1",
        [tick_symbol, tick_date]).fetchone()
    assert first[0].strftime("%Y-%m-%dT%H:%M:%S") == f"{tick_date}T09:30:05"
    last = con.execute(
        "SELECT bar_time FROM md.bar_5s WHERE instrument_id=? AND trade_date=? "
        "ORDER BY bar_time DESC LIMIT 1", [tick_symbol, tick_date]).fetchone()[0]
    assert last.strftime("%Y-%m-%dT%H:%M:%S") == f"{tick_date}T15:00:00"
    if tick_symbol == "CN.SH.600000" and str(tick_date) == "2026-12-21":
        assert d(first[1]) == Decimal("10.380000") and d(first[4]) == Decimal("10.430000")
        assert int(first[5]) == 361300 and int(first[7]) == 2
        assert first[8] == "OHLC"
    lunch = con.execute(
        "SELECT count(*) FROM md.bar_5s WHERE instrument_id=? AND trade_date=? "
        "AND bar_time::TIME > TIME '11:30:00' AND bar_time::TIME < TIME '13:00:00'",
        [tick_symbol, tick_date]).fetchone()[0]
    assert lunch == 0, f"5s bars crossed lunch: {lunch}"
    print(f"  5s from trade_tick: {n5} bars on {tick_date} ({tick_symbol}), "
          f"first={first[0].strftime('%H:%M:%S')} first_volume={first[5]}, last={last.strftime('%H:%M:%S')}")

    # ---- 1d -> 1w/1mo/1q/1y: full independent comparison for one symbol ----
    rows = con.execute(
        "SELECT trade_date, open, high, low, close, volume, amount, bar_count, is_complete "
        "FROM md.bar WHERE instrument_id=? AND freq='1d' ORDER BY trade_date",
        [symbol]).fetchall()
    assert rows, "no daily rows for sample symbol"
    for freq, keyfn in [
        ("1w", lambda x: x - timedelta(days=x.weekday())),
        ("1mo", lambda x: (x.year, x.month)),
        ("1q", lambda x: (x.year, (x.month - 1) // 3 + 1)),
        ("1y", lambda x: x.year),
    ]:
        groups = defaultdict(list)
        for r in rows:
            groups[keyfn(r[0])].append(r)
        expected = []
        for g in groups.values():
            g.sort(key=lambda r: r[0])
            last = g[-1]
            expected.append((
                last[0],
                d(g[0][1]), d(max(r[2] for r in g)), d(min(r[3] for r in g)),
                d(last[4]), sum(int(r[5]) for r in g), d(sum(r[6] for r in g)),
                sum(int(r[7]) for r in g), all(bool(r[8]) for r in g),
            ))
        expected.sort(key=lambda r: r[0])
        actual = con.execute(
            "SELECT trade_date, open, high, low, close, volume, amount, bar_count, is_complete "
            "FROM md.bar_daily_derived WHERE instrument_id=? AND freq=? ORDER BY trade_date",
            [symbol, freq]).fetchall()
        actual = [(r[0], d(r[1]), d(r[2]), d(r[3]), d(r[4]), int(r[5]), d(r[6]),
                   int(r[7]), bool(r[8])) for r in actual]
        assert actual == expected, f"{freq} aggregation mismatch: {len(actual)} vs {len(expected)}"
        print(f"  {freq} from 1d: {len(actual)} buckets match independent OHLCV/bar_count/is_complete aggregation")

    n5 = con.execute("SELECT count(*) FROM md.bar WHERE freq='5m'").fetchone()[0]
    if n5:
        print(f"  md.bar freq=5m rows={n5}; 10m/15m/30m/60m view active")
    else:
        print("  md.bar freq=5m rows=0 -> 10m/15m/30m/60m real branch has no rows yet (base not backfilled)")


def check_synthetic_5m():
    """Run the real md.bar_intraday_derived statement over 48 synthetic 5m bars."""
    con = duckdb.connect()
    con.execute("CREATE SCHEMA md; CREATE SCHEMA ref;")
    cols = """instrument_id VARCHAR, market_key VARCHAR, bar_time TIMESTAMP, freq VARCHAR,
        adjust_type VARCHAR, open DECIMAL(20,6), high DECIMAL(20,6), low DECIMAL(20,6),
        close DECIMAL(20,6), pre_close DECIMAL(20,6), volume BIGINT, amount DECIMAL(24,4),
        turnover_pct DOUBLE, float_shares BIGINT, up_count INTEGER, down_count INTEGER,
        bar_count INTEGER, is_complete BOOLEAN, ohlc_quality VARCHAR, source_protocol VARCHAR,
        quality VARCHAR, extra JSON, trade_date DATE, year BIGINT"""
    con.execute(f"CREATE TABLE md.bar ({cols})")
    con.execute("""CREATE TABLE ref.trading_session (
        market_key VARCHAR, session_date DATE, start_time TIME, end_time TIME,
        is_tradable BOOLEAN, is_primary BOOLEAN)""")
    day = date(2026, 12, 18)
    con.execute("INSERT INTO ref.trading_session VALUES "
                "('CN.SH', ?, TIME '09:30:00', TIME '11:30:00', TRUE, TRUE), "
                "('CN.SH', ?, TIME '13:00:00', TIME '15:00:00', TRUE, TRUE)",
                [day, day])
    rows = []
    for i in range(48):
        mins = 9 * 60 + 30 + (i + 1) * 5 if i < 24 else 13 * 60 + (i - 24 + 1) * 5
        ts = datetime.combine(day, time(0, 0)) + timedelta(minutes=mins)
        o = Decimal("10.00") + Decimal(i) / 100
        c = o + Decimal("0.005")
        rows.append(("CN.SH.600000", "CN.SH", ts, "5m", "none", o, c + Decimal("0.02"),
                     o - Decimal("0.02"), c, Decimal("10.00"), 100 + i, Decimal(1000 + i),
                     None, None, None, None, 1, True, "OHLC", "synthetic", "OK",
                     None, day, 2026))
    con.executemany(
        "INSERT INTO md.bar VALUES (" + ",".join("?" * 24) + ")", rows)

    sql_text = VIEWS_SQL.read_text(encoding="utf-8")
    con.execute(view_statement(sql_text, "md.bar_intraday_derived"))
    counts = dict(con.execute(
        "SELECT freq, count(*) FROM md.bar_intraday_derived GROUP BY 1 ORDER BY 1").fetchall())
    assert counts == {"10m": 24, "15m": 16, "30m": 8, "60m": 4}, counts
    bars60 = con.execute(
        "SELECT bar_time, open, high, low, close, volume, bar_count, is_complete, "
        "json_extract_string(extra,'$.bucket_start') "
        "FROM md.bar_intraday_derived WHERE freq='60m' ORDER BY bar_time").fetchall()
    assert [b[0].strftime("%H:%M") for b in bars60] == ["10:30", "11:30", "14:00", "15:00"]
    assert all(int(b[6]) == 12 and b[7] for b in bars60)
    # First 60m bucket = child 5m bars 0..11.
    assert d(bars60[0][1]) == rows[0][5] and d(bars60[0][4]) == rows[11][8]
    assert d(bars60[0][2]) == max(r[6] for r in rows[:12])
    assert d(bars60[0][3]) == min(r[7] for r in rows[:12])
    assert int(bars60[0][5]) == sum(r[10] for r in rows[:12])
    assert bars60[2][8] == "2026-12-18T13:00:00", bars60[2][8]
    # Entire day volume is conserved and the lunch break was not crossed.
    assert sum(int(b[5]) for b in bars60) == sum(r[10] for r in rows)
    print("synthetic 5m -> session-anchored 10m/15m/30m/60m: OHLCV, bar_count, lunch break OK")


def check_synthetic_second_ticks():
    """Run the real md.bar_5s view over a small synthetic second-precision tick set."""
    con = duckdb.connect()
    con.execute("CREATE SCHEMA md")
    contract = REPO / "data" / "warehouse" / "2026_12_parquet" / "_schema" / "md.trade_tick.parquet"
    con.execute("CREATE TABLE md.trade_tick AS SELECT * FROM read_parquet(?) WHERE 1=0",
                [str(contract)])
    day = date(2026, 12, 21)
    events = [
        ("09:25:02", "10.38", 2127, "NEUTRAL"),
        ("09:30:02", "10.43", 1486, "BUY"),
        ("09:30:05", "10.39", 447, "SELL"),
        ("09:30:08", "10.41", 92, "NEUTRAL"),
        ("11:29:56", "10.48", 180, "BUY"),
        ("13:00:02", "10.49", 265, "BUY"),
        ("15:00:03", "10.50", 5385, "NEUTRAL"),
        ("15:05:00", "10.50", 21, "AFTER_HOURS"),
    ]
    prepared = []
    for hms, price, vol, side in events:
        h, m, s = map(int, hms.split(":"))
        prepared.append((
            "CN.SH.600000", "CN.SH", day, datetime.combine(day, time(h, m, s)),
            h * 3600 + m * 60 + s, "SECONDS_SINCE_MIDNIGHT", price,
            vol, "LOT", 100, vol * 100, side, 5 if side == "AFTER_HOURS" else 0,
            "mac.SymbolTransaction", "OK",
        ))
    con.executemany(
        "INSERT INTO md.trade_tick (instrument_id, market_key, trade_date, event_at, "
        "event_time_raw, time_basis, price, volume, volume_unit, volume_multiplier, "
        "volume_shares, side, side_raw, source_protocol, quality) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", prepared)
    con.execute(view_statement(VIEWS_SQL.read_text(encoding="utf-8"), "md.bar_5s"))
    got = con.execute(
        "SELECT bar_time, open, high, low, close, volume, amount, bar_count, is_complete, quality "
        "FROM md.bar_5s ORDER BY bar_time").fetchall()
    assert [r[0].strftime("%H:%M:%S") for r in got] == [
        "09:30:05", "09:30:10", "11:30:00", "13:00:05", "15:00:00"], got
    b0 = got[0]
    assert d(b0[1]) == Decimal("10.38") and d(b0[4]) == Decimal("10.43")
    assert int(b0[5]) == 361300 and int(b0[7]) == 2
    assert d(b0[6]) == (Decimal("212700") * Decimal("10.38") +
                        Decimal("148600") * Decimal("10.43"))
    b1 = got[1]
    assert d(b1[1]) == Decimal("10.39") and d(b1[4]) == Decimal("10.41")
    assert int(b1[5]) == 53900 and int(b1[7]) == 2
    assert int(got[2][5]) == 18000 and int(got[3][5]) == 26500
    assert int(got[4][5]) == 538500 and int(got[4][7]) == 1
    assert all(r[8] for r in got) and all(r[9] == "OK" for r in got)
    assert sum(int(r[5]) for r in got) == sum(e[2] for e in events[:-1]) * 100
    assert con.execute("SELECT count(*) FROM md.bar_5s WHERE bar_time::TIME > "
                       "TIME '11:30:00' AND bar_time::TIME < TIME '13:00:00'").fetchone()[0] == 0
    print("synthetic second ticks -> 5s: half-open buckets, auction fold/clamp, "
          "after-hours exclusion, OHLCV/amount OK")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT,
                    help="canonical Parquet root (default: data/warehouse/2026_12_parquet)")
    args = ap.parse_args()
    if not args.root.exists():
        print(f"missing parquet root: {args.root}", file=sys.stderr)
        return 2
    con = duckdb.connect()
    load_views(con, args.root.resolve())
    check_real(con)
    con.close()
    check_synthetic_5m()
    check_synthetic_second_ticks()
    print("bar aggregation verification OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
