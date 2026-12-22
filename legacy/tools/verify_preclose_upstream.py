#!/usr/bin/env python3
"""Online spot-check: compare canonical meta.pre_close with the real upstream.

Most meta rows are pre_close_source='PREV_CLOSE' (derived from the previous
daily close; validated against all 78,123 0x0fb4 captures).  This opt-in tool
draws a random sample from those derived rows, sends one real HistoryOrders
query per row to the configured upstream and checks the response header's
float32 pre_close is exactly the same value (float32 roundtrip).

Usage:
  python tools/verify_preclose_upstream.py --sample 2000
  python tools/verify_preclose_upstream.py --sample 500 --upstream 110.41.147.114:7709
"""
from __future__ import annotations

import argparse
import random
import socket
import struct
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
ROOT = REPO / "data" / "warehouse" / "2026_12_parquet"
META_GLOB = (ROOT / "md" / "intraday_minute_meta" / "*" / "*.parquet").as_posix()
MARKET = {"CN.SZ": 0, "CN.SH": 1, "CN.BJ": 2}
LOGIN = bytes.fromhex("0c0000000001030003000d0001")
DEFAULT_UPSTREAM = "110.41.147.114:7709"


def recv_exact(sock: socket.socket, n: int) -> bytes:
    data = bytearray()
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("upstream closed")
        data += chunk
    return bytes(data)


def read_frame(sock: socket.socket):
    head = recv_exact(sock, 16)
    prefix, flag, cust, unk, msg, zlen, ulen = struct.unpack("<IBIBHHH", head)
    raw = recv_exact(sock, zlen) if zlen else b""
    body = zlib.decompress(raw) if zlen != ulen else raw
    return msg, body


def upstream_pre_close(iid: str, date_int: int, host: str, port: int) -> float:
    parts = iid.split(".")
    market = MARKET[".".join(parts[:2])]
    code = parts[2]
    body = struct.pack("<HIB6s", 0x0FB4, date_int, market, code.encode("ascii"))
    raw = struct.pack("<BIBHH", 0x0C, 0, 1, len(body), len(body)) + body
    with socket.create_connection((host, port), timeout=10) as sock:
        sock.settimeout(10)
        sock.sendall(LOGIN)
        read_frame(sock)
        sock.sendall(raw)
        msg, reply = read_frame(sock)
    if msg != 0x0FB4:
        raise ValueError(f"msg_id mismatch: 0x{msg:04x}")
    if len(reply) < 6:
        raise ValueError(f"short HistoryOrders body: {len(reply)}")
    return struct.unpack_from("<f", reply, 2)[0]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sample", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20261221)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--upstream", default=DEFAULT_UPSTREAM)
    args = ap.parse_args()
    host, _, port_s = args.upstream.rpartition(":")
    port = int(port_s)

    con = duckdb.connect()
    rows = con.execute(
        f"""
        SELECT instrument_id, cast(strftime(trade_date, '%Y%m%d') AS INTEGER), pre_close
        FROM read_parquet('{META_GLOB}', hive_partitioning=true, union_by_name=true)
        WHERE pre_close_source='PREV_CLOSE'
        USING SAMPLE {args.sample} ROWS (reservoir, {args.seed})
        """
    ).fetchall()
    con.close()
    if not rows:
        print("no PREV_CLOSE rows sampled", file=sys.stderr)
        return 1

    started = time.time()

    def check(row):
        iid, d, expected = row
        last_exc = None
        for attempt in range(3):
            try:
                got = upstream_pre_close(iid, d, host, port)
                ok = struct.pack("<f", got) == struct.pack("<f", expected)
                return ok, iid, d, expected, got, None
            except Exception as exc:  # network errors are retried, not data mismatch
                last_exc = exc
                time.sleep(0.1 * (attempt + 1))
        return False, iid, d, expected, None, repr(last_exc)

    bad = errs = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for ok, iid, d, expected, got, err in ex.map(check, rows):
            if err is not None:
                errs += 1
                if errs <= 10:
                    print(f"[ERR] {iid} {d}: {err}", file=sys.stderr)
            elif not ok:
                bad += 1
                if bad <= 20:
                    print(f"[MISMATCH] {iid} {d}: canonical={expected!r} upstream={got!r}")
    print(
        f"pre_close upstream spot-check: sampled={len(rows)} ok={len(rows)-bad-errs} "
        f"mismatch={bad} errors={errs} seconds={time.time()-started:.1f}"
    )
    return 0 if bad == 0 and errs == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
