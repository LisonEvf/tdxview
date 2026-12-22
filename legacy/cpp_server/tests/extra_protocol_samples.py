#!/usr/bin/env python3
"""Roundtrip captured upstream bodies through every migrated extra codec."""
from __future__ import annotations

import subprocess
import sys
import csv
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
EXE = REPO / "cpp_server" / "build" / "extra_codec_tests.exe"
ROOT = REPO / "data" / "warehouse" / "2026_12_parquet"
FIXTURE = HERE / "fixtures" / "live_capture_20261221.txt"


def main() -> int:
    coverage = list(csv.DictReader(open(REPO / "schema" / "protocol_coverage.csv",
                                         encoding="utf-8", newline="")))
    expected_docs = {int(r["msg_id"], 16) for r in coverage
                     if r["service_path"] == "semantic_document"}
    listed = subprocess.run([str(EXE), "--list"], text=True, capture_output=True)
    actual_docs = {int(line.split("\t")[0], 16) for line in listed.stdout.splitlines()
                   if "\t" in line}
    if actual_docs != expected_docs or len(actual_docs) != 54:
        print("registry / protocol_coverage mismatch", file=sys.stderr)
        print("missing:", sorted(expected_docs - actual_docs), file=sys.stderr)
        print("extra:", sorted(actual_docs - expected_docs), file=sys.stderr)
        return 1
    if sum(1 for r in coverage if r["service_path"].startswith("semantic_")) != 58:
        print("protocol_coverage semantic count is not 58", file=sys.stderr)
        return 1

    g = (ROOT / "ops" / "raw_payload" / "**" / "*.parquet").as_posix()
    con = duckdb.connect()
    # These captured response families are handled by the migrated general
    # codec path (not by the four time-series codecs in protocol.cpp).
    rows = con.execute(
        f"""
        SELECT msg_id, request_body_hex, hex(payload_bytes)
        FROM read_parquet('{g}', hive_partitioning=true, union_by_name=true)
        WHERE parse_outcome='REPLAY_FRAME' AND msg_id IN (15,16,1101,1355)
        ORDER BY msg_id, raw_id
        """
    ).fetchall()
    con.close()
    if not rows:
        print("no captured extra-protocol samples")
        return 1
    fixture_lines = [
        line.strip() for line in FIXTURE.read_text(encoding="ascii").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    # This driver only knows the generic document codecs; core numeric-series
    # lines in the shared fixture are exercised by core_protocol_samples.py.
    fixture_lines = [
        line for line in fixture_lines
        if int(line.split(" ", 1)[0]) in expected_docs
    ]
    if not fixture_lines:
        print("empty live capture fixture", file=sys.stderr)
        return 1
    sampled_ids = {int(line.split(" ", 1)[0]) for line in fixture_lines}
    sampled_ids |= {int(m) for m, _, _ in rows}
    missing_codecs = expected_docs - sampled_ids
    if missing_codecs:
        print("doc codecs without real captured samples:", sorted(missing_codecs), file=sys.stderr)
        return 1
    text = "".join(f"{m} {req} {body}\n" for m, req, body in rows)
    text += "".join(line + "\n" for line in fixture_lines)
    p = subprocess.run([str(EXE)], input=text, text=True, capture_output=True)
    print(f"document codecs covered: {len(expected_docs)}/54; live fixture lines={len(fixture_lines)}")
    if p.stdout:
        print(p.stdout.strip())
    if p.stderr:
        print(p.stderr[-8000:], file=sys.stderr)
    return p.returncode


if __name__ == "__main__":
    raise SystemExit(main())
