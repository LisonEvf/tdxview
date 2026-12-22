#!/usr/bin/env python3
"""Inspect or prune the semantic serving state DuckDB.

This is only an operations helper. The C++ service owns the schema and serves
numeric time series from serve.snapshots/serve.points and named-field protocol
documents from serve.documents. Raw wire bytes are never a serving cache.

Examples:
  python tools/semantic_state_admin.py list
  python tools/semantic_state_admin.py verify
  python tools/semantic_state_admin.py prune-expired
  python tools/semantic_state_admin.py prune-expired --apply
  python tools/semantic_state_admin.py clear-live --apply
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
DEFAULT_STATE = REPO / "data" / "warehouse" / "2026_12_semantic.duckdb"


def snapshot_rows(con):
    return con.execute(
        "SELECT kind,market_key,code,trade_date,series_key,window_start,window_count,"
        "row_count,observed_ms,expires_ms,finalized FROM serve.snapshots "
        "ORDER BY kind,market_key,code,trade_date,series_key"
    ).fetchall()


def document_rows(con):
    return con.execute(
        "SELECT kind,identity,msg_id,length(document_json),observed_ms,expires_ms,finalized "
        "FROM serve.documents ORDER BY kind,identity"
    ).fetchall()


def state_label(expires, final, now):
    if final:
        return "FINALIZED"
    if expires > now:
        return f"FRESH+{max(0, expires - now) / 1000:.1f}s"
    return "EXPIRED"


def cmd_list(args):
    con = duckdb.connect(str(Path(args.state_db).resolve()), read_only=True)
    rows = snapshot_rows(con)
    docs = document_rows(con)
    now = int(time.time() * 1000)
    if not rows and not docs:
        print("no semantic snapshots or documents")
    for kind, market, code, date, series, start, count, n, observed, expires, final in rows:
        print(f"{kind:12s} {market}.{code} {date} {series:30s} rows={n:5d} "
              f"{state_label(expires, final, now)}")
    for kind, identity, msg, nchars, observed, expires, final in docs:
        print(f"{kind:32s} msg=0x{msg:04x} chars={nchars:6d} "
              f"{state_label(expires, final, now)} id={identity[:24]}…")
    con.close()
    return 0


def cmd_verify(args):
    con = duckdb.connect(str(Path(args.state_db).resolve()), read_only=True)
    bad = 0
    for snap in snapshot_rows(con):
        kind, market, code, date, series, start, count, n, observed, expires, final = snap
        actual = con.execute(
            "SELECT count(*) FROM serve.points WHERE kind=? AND market_key=? AND code=? "
            "AND trade_date=? AND series_key=? AND window_start=? AND window_count=?",
            [kind, market, code, date, series, start, count],
        ).fetchone()[0]
        if actual != n or (final and expires != 0):
            bad += 1
            print(f"[FAIL] {kind} {market}.{code} {date} {series}: metadata={n} points={actual} "
                  f"final={final} expires={expires}")
    # Orphan rows would mean a crash/migration bug.
    orphan = con.execute(
        "SELECT count(*) FROM serve.points p WHERE NOT EXISTS ("
        "SELECT 1 FROM serve.snapshots s WHERE s.kind=p.kind AND s.market_key=p.market_key "
        "AND s.code=p.code AND s.trade_date=p.trade_date AND s.series_key=p.series_key "
        "AND s.window_start=p.window_start AND s.window_count=p.window_count)"
    ).fetchone()[0]
    if orphan:
        bad += 1
        print(f"[FAIL] orphan points: {orphan}")
    for kind, identity, msg, nchars, observed, expires, final in document_rows(con):
        doc = con.execute(
            "SELECT document_json FROM serve.documents WHERE kind=? AND identity=?",
            [kind, identity],
        ).fetchone()[0]
        try:
            json.loads(doc)
        except Exception as exc:  # noqa: BLE001
            bad += 1
            print(f"[FAIL] {kind} {identity[:24]} invalid document JSON: {exc}")
        if final and expires != 0:
            bad += 1
            print(f"[FAIL] {kind} {identity[:24]} finalized with expires={expires}")
    print("VERIFY OK" if not bad else f"VERIFY FAILED: {bad} issue(s)")
    con.close()
    return 0 if not bad else 1


def _delete_snapshots(con, rows):
    for kind, market, code, date, series, start, count, *_ in rows:
        key = [kind, market, code, date, series, start, count]
        con.execute(
            "DELETE FROM serve.points WHERE kind=? AND market_key=? AND code=? AND trade_date=? "
            "AND series_key=? AND window_start=? AND window_count=?", key)
        con.execute(
            "DELETE FROM serve.snapshots WHERE kind=? AND market_key=? AND code=? AND trade_date=? "
            "AND series_key=? AND window_start=? AND window_count=?", key)


def _delete_documents(con, rows):
    for kind, identity, *_ in rows:
        con.execute("DELETE FROM serve.documents WHERE kind=? AND identity=?", [kind, identity])


def _mutate(args, snapshots_sql, documents_sql, label):
    con = duckdb.connect(str(Path(args.state_db).resolve()), read_only=not args.apply)
    rows = con.execute(snapshots_sql).fetchall()
    docs = con.execute(documents_sql).fetchall()
    print(f"{label}: {len(rows)} point snapshot(s), {len(docs)} protocol document(s)"
          + ("" if args.apply else " (dry-run; pass --apply)"))
    if args.apply and (rows or docs):
        con.execute("BEGIN")
        if rows:
            _delete_snapshots(con, rows)
        if docs:
            _delete_documents(con, docs)
        con.execute("COMMIT")
    con.close()
    return 0


SNAPSHOT_EXPIRED = (
    "SELECT kind,market_key,code,trade_date,series_key,window_start,window_count,row_count,"
    "observed_ms,expires_ms,finalized FROM serve.snapshots "
    f"WHERE finalized=false AND expires_ms<={int(time.time() * 1000)}"
)
DOCUMENT_EXPIRED = (
    "SELECT kind,identity,msg_id,length(document_json),observed_ms,expires_ms,finalized "
    f"FROM serve.documents WHERE finalized=false AND expires_ms<={int(time.time() * 1000)}"
)
SNAPSHOT_LIVE = (
    "SELECT kind,market_key,code,trade_date,series_key,window_start,window_count,row_count,"
    "observed_ms,expires_ms,finalized FROM serve.snapshots WHERE finalized=false"
)
DOCUMENT_LIVE = (
    "SELECT kind,identity,msg_id,length(document_json),observed_ms,expires_ms,finalized "
    "FROM serve.documents WHERE finalized=false"
)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state-db", default=str(DEFAULT_STATE))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(func=cmd_list)
    sub.add_parser("verify").set_defaults(func=cmd_verify)
    p = sub.add_parser("prune-expired", help="delete expired non-finalized TTL snapshots/documents")
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=lambda a: _mutate(a, SNAPSHOT_EXPIRED, DOCUMENT_EXPIRED,
                                          "expired live snapshots/documents"))
    p = sub.add_parser("clear-live", help="delete all non-finalized TTL snapshots/documents")
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=lambda a: _mutate(a, SNAPSHOT_LIVE, DOCUMENT_LIVE,
                                          "live snapshots/documents"))
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
