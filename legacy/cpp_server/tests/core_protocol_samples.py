#!/usr/bin/env python3
"""Roundtrip the four numeric-series codecs over real captured responses.

Sources:
* cpp_server/tests/fixtures/live_capture_20261221.txt  (all four families;
  including TickChart and HistoryTickChart, which have no ops.raw_payload rows)
* ops.raw_payload rows for 0x0523 (5,590) and 0x0FB4 (78,123)

The C++ driver compares the rebuilt body's parsed structure with the original
structure, allowing the canonicalisation of negative-zero varints.  KLine also
asserts byte equality.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
EXE = REPO / "cpp_server" / "build" / "core_protocol_samples.exe"
ROOT = REPO / "data" / "warehouse" / "2026_12_parquet"
FIXTURE = HERE / "fixtures" / "live_capture_20261221.txt"

CORE_IDS = {0x0523, 0x0537, 0x0FEB, 0x0FB4}


def main() -> int:
    if not EXE.exists():
        print("missing core_protocol_samples.exe; run run_tests.ps1", file=sys.stderr)
        return 1
    all_fixture_lines = [
        line.strip() for line in FIXTURE.read_text(encoding="ascii").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    fixture_lines = [
        line for line in all_fixture_lines
        if int(line.split(" ", 1)[0]) in CORE_IDS
    ]
    fixture_ids = {int(line.split(" ", 1)[0]) for line in fixture_lines}
    missing = CORE_IDS - fixture_ids
    if missing:
        print("core families missing from live fixture:", sorted(missing), file=sys.stderr)
        return 1

    g = (ROOT / "ops" / "raw_payload" / "**" / "*.parquet").as_posix()
    con = duckdb.connect()
    cur = con.execute(
        f"""
        SELECT msg_id, request_body_hex, hex(payload_bytes)
        FROM read_parquet('{g}', hive_partitioning=true, union_by_name=true)
        WHERE parse_outcome='REPLAY_FRAME' AND msg_id IN (1315, 4020)
        """
    )

    proc = subprocess.Popen(
        [str(EXE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True,
    )
    assert proc.stdin is not None
    n_payload = 0
    for line in fixture_lines:
        proc.stdin.write(line + "\n")
    while True:
        rows = cur.fetchmany(2000)
        if not rows:
            break
        for msg, req, body in rows:
            proc.stdin.write(f"{msg} {req} {body}\n")
            n_payload += 1
    con.close()
    proc.stdin.close()
    stdout = proc.stdout.read() if proc.stdout is not None else ""
    stderr = proc.stderr.read() if proc.stderr is not None else ""
    rc = proc.wait()
    if stdout:
        print(stdout.strip())
    if stderr:
        print(stderr[-4000:], file=sys.stderr)
    print(f"core fixture lines={len(fixture_lines)} raw_payload rows={n_payload}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
