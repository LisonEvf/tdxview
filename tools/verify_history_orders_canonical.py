#!/usr/bin/env python3
"""Validate the canonical HistoryOrders representation against real captures.

Checks (all read-only):
  1. md.intraday_minute_meta.pre_close is present/non-NULL/finite for every row;
  2. every (instrument_id, trade_date, source_protocol) minute group has exactly
     240 contiguous points (point_index 0..239), so a truncated backfill can
     never be served as a full day;
  3. deterministic sample of ops.raw_payload 0x0fb4 captures: rebuild the delta
     fields from canonical last_price/avg_price/volume + first_avg_increment_raw
     and check pre_close against the upstream response header.

Use --sample N to change the sample size (0 = every capture; slow).
"""
from __future__ import annotations

import argparse
import math
import random
import struct
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
ROOT = REPO / "data" / "warehouse" / "2026_12_parquet"
MARKETS = {0: "CN.SZ", 1: "CN.SH", 2: "CN.BJ"}


def read_varint(data: bytes, pos: int):
    first = data[pos]
    pos += 1
    mag = first & 0x3F
    negative = bool(first & 0x40)
    if first & 0x80:
        shift = 6
        while True:
            x = data[pos]
            pos += 1
            mag |= (x & 0x7F) << shift
            shift += 7
            if not (x & 0x80):
                break
    return (-mag if negative else mag), pos


def parse_history_orders(body: bytes):
    count, pre_close = struct.unpack_from("<Hf", body, 0)
    pos = 6
    points = []
    for _ in range(count):
        p, pos = read_varint(body, pos)
        a, pos = read_varint(body, pos)
        v, pos = read_varint(body, pos)
        points.append((p, a, v))
    if pos != len(body):
        raise ValueError(f"HistoryOrders trailing bytes: {pos}/{len(body)}")
    return pre_close, points


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sample", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=20261221)
    args = ap.parse_args()

    con = duckdb.connect()
    meta_glob = (ROOT / "md" / "intraday_minute_meta" / "*" / "*.parquet").as_posix()
    minute_glob = (ROOT / "md" / "intraday_minute" / "*" / "*.parquet").as_posix()

    bad = 0
    null_pre = con.execute(
        f"SELECT count(*) FROM read_parquet('{meta_glob}', hive_partitioning=true, union_by_name=true) "
        "WHERE pre_close IS NULL OR isnan(pre_close) OR isinf(pre_close)"
    ).fetchone()[0]
    if null_pre:
        bad += 1
        print(f"[FAIL] metadata rows with missing/invalid pre_close: {null_pre}")
    sources = con.execute(
        f"SELECT pre_close_source, count(*) FROM read_parquet('{meta_glob}', "
        "hive_partitioning=true, union_by_name=true) GROUP BY 1 ORDER BY 2 DESC"
    ).fetchall()
    print("pre_close_source:", sources)

    # 0..239 的和/平方和让查询避免 count(DISTINCT) 的巨大哈希表：n=240、
    # min/max 正确且两阶矩正确时，240 个点只能是 0..239 的排列。
    # 逐日查询（而不是一次 group by 全库 936M 行）可把 DuckDB 峰值内存压住。
    sum_expected = 239 * 240 // 2
    sumsq_expected = 239 * 240 * 479 // 6
    con.execute("SET threads=4")
    con.execute("SET preserve_insertion_order=false")
    incomplete = 0
    for minute_file in sorted((ROOT / "md" / "intraday_minute").glob("*/data_0.parquet")):
        incomplete += con.execute(
            f"""
            SELECT count(*) FROM (
              SELECT instrument_id, source_protocol,
                     count(*) AS n, min(point_index) AS mn, max(point_index) AS mx,
                     sum(point_index) AS sp, sum(point_index * point_index) AS sq
              FROM read_parquet('{minute_file.as_posix()}')
              GROUP BY 1, 2
              HAVING n <> 240 OR mn <> 0 OR mx <> 239
                  OR sp <> {sum_expected} OR sq <> {sumsq_expected}
            )
            """
        ).fetchone()[0]
        if incomplete:
            break
    if incomplete:
        bad += 1
        print(f"[FAIL] canonical minute groups not complete/contiguous: {incomplete}")

    cap_glob = (ROOT / "ops" / "raw_payload" / "**" / "*.parquet").as_posix()
    captures = con.execute(
        f"SELECT request_body_hex, hex(payload_bytes) FROM read_parquet('{cap_glob}', "
        "hive_partitioning=true, union_by_name=true) "
        "WHERE msg_id=4020 AND parse_outcome='REPLAY_FRAME'"
    ).fetchall()
    if not captures:
        print("[FAIL] no 0x0fb4 captures available")
        return 1
    if args.sample and args.sample < len(captures):
        picks = random.Random(args.seed).sample(range(len(captures)), args.sample)
    else:
        picks = list(range(len(captures)))
    checked = 0
    for idx in picks:
        rh, bh = captures[idx]
        raw = bytes.fromhex(rh)
        d, m = struct.unpack_from("<IB", raw, 12)
        market = MARKETS[m]
        code = raw[17:23].decode()
        iid = f"{market}.{code}"
        date_iso = f"{d // 10000:04d}-{d % 10000 // 100:02d}-{d % 100:02d}"
        pre_expected, expected = parse_history_orders(bytes.fromhex(bh))
        minute_file = ROOT / "md" / "intraday_minute" / f"trade_date={date_iso}" / "data_0.parquet"
        meta_file = ROOT / "md" / "intraday_minute_meta" / f"trade_date={date_iso}" / "data_0.parquet"
        rows = con.execute(
            f"""
            SELECT CAST(s.point_index AS INTEGER), CAST(s.last_price AS DOUBLE),
                   CAST(s.avg_price AS DOUBLE), CAST(s.volume AS BIGINT),
                   CAST(m.first_avg_increment_raw AS BIGINT), CAST(m.pre_close AS DOUBLE)
            FROM read_parquet('{minute_file.as_posix()}') s
            JOIN read_parquet('{meta_file.as_posix()}') m
              ON s.instrument_id=m.instrument_id AND s.trade_date=m.trade_date
             AND s.source_protocol=m.source_protocol
            WHERE s.instrument_id=? AND s.source_protocol='quotation.HistoryOrders'
            ORDER BY s.point_index
            """,
            [iid],
        ).fetchall()
        if len(rows) != 240:
            print(f"[FAIL] {iid} {date_iso}: canonical points={len(rows)}, expected 240")
            bad += 1
            continue
        got = []
        prev_last = 0
        prev_avg = 0
        for i, (point_index, last, avg, vol, seed, pre) in enumerate(rows):
            if point_index != i:
                print(f"[FAIL] {iid} {date_iso}: non-contiguous point_index at {i}")
                bad += 1
                break
            last_c = round(last * 100)
            avg_s = round(avg * 10000)
            got.append((last_c if i == 0 else last_c - prev_last,
                        int(seed) if i == 0 else avg_s - prev_avg,
                        int(vol)))
            prev_last, prev_avg = last_c, avg_s
        else:
            if got != expected:
                print(f"[FAIL] {iid} {date_iso}: rebuilt deltas differ from capture")
                bad += 1
                continue
            # float32 upstream header must round-trip through DOUBLE storage
            if struct.pack("<f", pre_expected) != struct.pack("<f", rows[0][5]):
                print(f"[FAIL] {iid} {date_iso}: pre_close {rows[0][5]} != {pre_expected}")
                bad += 1
                continue
            checked += 1
    print(f"canonical HistoryOrders verify: sampled={len(picks)} checked={checked} "
          f"meta_sources={len(sources)} bad={bad}")
    con.close()
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
