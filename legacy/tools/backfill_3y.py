#!/usr/bin/env python3
"""Bulk 3-year backfill through the local TDX socket service.

The local tdx_server must have been started with ``--forward-ephemeral`` (or
``--no-upstream`` for dry runs): the bulk protocol is:

    client socket -> local tdx_server :17777..17801 -> 25 public TDX hosts

We deliberately do not use the server's per-miss Parquet persistence here:
4 million HistoryOrders requests would produce 4 million fwd_*.parquet files
and load 4M frames into the service.  The client saves canonical rows into a
staging warehouse instead.  After validation the staging directories replace
md.intraday_minute / md.intraday_minute_meta / md.bar.

Stages:
    python tools/backfill_3y.py dates
    python tools/backfill_3y.py bar
    python tools/backfill_3y.py minute
    python tools/backfill_3y.py summary
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import socket
import struct
import sys
import time
import zlib
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor
from concurrent.futures import wait as cf_wait
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
ROOT = REPO / "data" / "warehouse" / "2026_12_parquet"
BUILD = REPO / "data" / "warehouse" / "_backfill_3y_build"
DATES_JSON = BUILD / "dates.json"
PROGRESS_MINUTE = BUILD / "progress_minute.jsonl"

START = date(2023, 12, 21)
END = date(2026, 12, 18)
START_INT = int(START.strftime("%Y%m%d"))
END_INT = int(END.strftime("%Y%m%d"))

MSG_KLINE = 1315   # 0x0523
MSG_HIST = 4020    # 0x0fb4
MSG_KLINE_L = 0x0523
MSG_HIST_L = 0x0FB4
MINUTE_TEMPLATE = "09:30-11:29,13:00-14:59; confirmed by MAC SymbolTickChart 240 explicit times"
BACKFILL_RUN = "run_backfill_3y_20261221"


def out(*args, **kw):
    print(*args, **kw, flush=True)


def parse_ports(spec: str) -> list[int]:
    out_ports: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out_ports.extend(range(int(a), int(b) + 1))
        else:
            out_ports.append(int(part))
    if not out_ports:
        raise ValueError("empty --ports")
    return out_ports


# ----------------------------------------------------------------- socket helpers
def make_kline_request(mkt: int, code: bytes, count: int = 800, start: int = 0) -> bytes:
    body = struct.pack("<H", MSG_KLINE_L) + struct.pack(
        "<H6sHHHHH8s", mkt, code, 4, 1, start, count, 0, b""
    )
    return struct.pack("<BIBHH", 0x0C, 1, 1, len(body), len(body)) + body


def make_hist_request(mkt: int, code: bytes, date_int: int) -> bytes:
    body = struct.pack("<H", MSG_HIST_L) + struct.pack("<IB6s", date_int, mkt, code)
    return struct.pack("<BIBHH", 0x0C, 1, 1, len(body), len(body)) + body


def recv_exact_sync(sock: socket.socket, n: int) -> bytes:
    buf = bytearray(n)
    got = 0
    while got < n:
        k = sock.recv_into(memoryview(buf)[got:], n - got)
        if k == 0:
            raise ConnectionError("peer closed")
        got += k
    return bytes(buf)


def request_sync(port: int, raw: bytes, msg_id: int, timeout: float = 30.0) -> bytes:
    s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    s.settimeout(timeout)
    try:
        s.sendall(raw)
        hdr = recv_exact_sync(s, 16)
        prefix, _zipped, _cust, _unk, mid, zsz, usz = struct.unpack("<IBIBHHH", hdr)
        if prefix != 0x0074CBB1 or mid != msg_id:
            raise RuntimeError(f"bad response header prefix={prefix:#x} msg={mid}")
        body = recv_exact_sync(s, zsz) if zsz else b""
        if zsz != usz:
            body = zlib.decompress(body)
        if not body:
            raise RuntimeError("empty response body")
        return body
    finally:
        s.close()


class Conn:
    __slots__ = ("port", "reader", "writer")

    def __init__(self, port: int, reader, writer):
        self.port = port
        self.reader = reader
        self.writer = writer


class Pool:
    """Persistent asyncio connections to the local tdx_server fleet."""

    def __init__(self, ports: list[int], nconns: int = 400):
        self.ports = ports
        self.nconns = min(nconns, len(ports) * 32)
        self.conns: list[Conn] = []
        self.reconnect_count = 0
        self.retry_count = 0

    async def _connect(self, port: int) -> Conn:
        delay = 0.2
        for attempt in range(8):
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection("127.0.0.1", port), timeout=8
                )
                writer.transport.set_write_buffer_limits(high=1 << 20)
                return Conn(port, reader, writer)
            except Exception as exc:
                if attempt == 7:
                    raise RuntimeError(f"cannot connect local port {port}: {exc!r}") from exc
                await asyncio.sleep(delay)
                delay = min(delay * 1.5, 3.0)
        raise AssertionError

    async def open(self):
        self.conns = []
        for i in range(self.nconns):
            self.conns.append(await self._connect(self.ports[i % len(self.ports)]))
        out(f"pool: {self.nconns} connections -> ports {self.ports[0]}..{self.ports[-1]}")

    async def close(self):
        for c in self.conns:
            try:
                c.writer.close()
            except Exception:
                pass
        self.conns = []

    async def _reconnect(self, ci: int):
        c = self.conns[ci]
        port = c.port
        try:
            c.writer.close()
        except Exception:
            pass
        self.reconnect_count += 1
        self.conns[ci] = await self._connect(port)

    async def _read_one(self, ci: int, raw: bytes, msg_id: int, timeout: float) -> bytes:
        c = self.conns[ci]
        c.writer.write(raw)
        await c.writer.drain()
        hdr = await asyncio.wait_for(c.reader.readexactly(16), timeout)
        prefix, _zipped, _cust, _unk, mid, zsz, usz = struct.unpack("<IBIBHHH", hdr)
        if prefix != 0x0074CBB1 or mid != msg_id:
            raise RuntimeError(f"bad header prefix={prefix:#x} mid={mid}")
        if zsz > 64_000_000:
            raise RuntimeError(f"response too large {zsz}")
        body = await asyncio.wait_for(c.reader.readexactly(zsz), timeout) if zsz else b""
        if zsz != usz:
            body = zlib.decompress(body)
        if not body:
            raise RuntimeError("empty response (upstream forward failed?)")
        return body

    async def _one(self, ci: int, raw: bytes, msg_id: int, timeout: float) -> bytes | None:
        for attempt in range(3):
            try:
                return await self._read_one(ci, raw, msg_id, timeout)
            except Exception:
                self.retry_count += 1
                try:
                    await self._reconnect(ci)
                except Exception:
                    await asyncio.sleep(0.5 * (attempt + 1))
                else:
                    await asyncio.sleep(0.05 * (attempt + 1))
        return None

    async def fetch(self, requests: list[bytes], msg_id: int, timeout: float = 30.0) -> list[bytes]:
        """Fetch all requests, return bodies in input order. Retries missing ones."""
        result: list[bytes | None] = [None] * len(requests)
        pending = list(range(len(requests)))
        for outer in range(4):
            if not pending:
                break
            n = len(self.conns)
            buckets = [pending[i::n] for i in range(n)]

            async def worker(ci: int):
                for k in buckets[ci]:
                    result[k] = await self._one(ci, requests[k], msg_id, timeout)

            await asyncio.gather(*[worker(i) for i in range(n)])
            before = len(pending)
            pending = [k for k in pending if result[k] is None]
            if pending:
                out(f"  retry pass {outer + 1}: missing {len(pending)}/{before}")
            if pending and outer == 3:
                raise RuntimeError(f"{len(pending)} requests failed after retries")
        return result  # type: ignore[return-value]


# ----------------------------------------------------------------- payload parsing
def _get_price(buf: bytes, pos: int) -> tuple[int, int]:
    """TDX varint (same as opentdx.utils.help.get_price)."""
    pb = 6
    b = buf[pos]
    iv = b & 0x3F
    sign = b & 0x40
    if b & 0x80:
        k = 0
        while k < 8:
            pos += 1
            b = buf[pos]
            iv += (b & 0x7F) << pb
            pb += 7
            k += 1
            if not (b & 0x80):
                break
    pos += 1
    return (-iv if sign else iv), pos


def _date_from_int(x: int) -> date:
    return date(x // 10000, (x % 10000) // 100, x % 100)


def parse_kline(body: bytes) -> tuple[list[int], list[int], list[int], list[int], list[int], list[float], list[float]]:
    """Parse a daily K_Line response.

    Returns (date_ints, open, high, low, close, volume, amount), raw price ints
    (divide by 1000 for CNY). Optional up/down-count words are skipped exactly
    as the old opentdx parser did.
    """
    n = struct.unpack_from("<H", body, 0)[0]
    pos = 2
    ds: list[int] = []
    os_: list[int] = []
    hs: list[int] = []
    ls: list[int] = []
    cs: list[int] = []
    vs: list[float] = []
    ams: list[float] = []
    for _ in range(n):
        dn = struct.unpack_from("<I", body, pos)[0]
        pos += 4
        d = _date_from_int(dn)
        o, pos = _get_price(body, pos)
        c, pos = _get_price(body, pos)
        h, pos = _get_price(body, pos)
        lo, pos = _get_price(body, pos)
        vol, amt = struct.unpack_from("<ff", body, pos)
        pos += 8
        if pos + 4 <= len(body):
            try:
                nd = _date_from_int(struct.unpack_from("<I", body, pos)[0])
            except Exception:
                nd = None
            # Match opentdx: a plausible next date must not be in the future
            # (small up/down-count words can otherwise look like year 4876).
            if nd is None or nd.year < d.year or nd.year > datetime.now().year:
                pos += 4
        ds.append(dn)
        os_.append(o)
        hs.append(h)
        ls.append(lo)
        cs.append(c)
        vs.append(vol)
        ams.append(amt)
    if pos != len(body):
        raise ValueError(f"K_Line parse ended at {pos}/{len(body)}")
    return ds, os_, hs, ls, cs, vs, ams


# ----------------------------------------------------------------- universe/dates
def load_universe() -> tuple[list[str], np.ndarray, list[str], list[int], list[bytes]]:
    con = duckdb.connect()
    rows = con.execute(
        f"""SELECT DISTINCT instrument_id
            FROM read_parquet('{(ROOT / 'md' / 'quote_snapshot' / '**' / '*.parquet').as_posix()}',
                              hive_partitioning=true, union_by_name=true)
            ORDER BY 1"""
    ).fetchall()
    ids = [r[0] for r in rows]
    markets: list[str] = []
    mkts: list[int] = []
    codes: list[bytes] = []
    mm = {"SH": 1, "SZ": 0, "BJ": 2}
    for iid in ids:
        p = iid.split(".")
        if p[0] != "CN" or len(p) != 3 or p[1] not in mm:
            raise ValueError(f"unexpected instrument_id {iid}")
        markets.append(p[0] + "." + p[1])
        mkts.append(mm[p[1]])
        codes.append(p[2].encode("gbk"))
    return ids, np.arange(len(ids), dtype=np.int32), markets, mkts, codes


def cmd_dates(args):
    ids, _, markets, mkts, codes = load_universe()
    i = ids.index("CN.SH.000001") if "CN.SH.000001" in ids else 0
    # SH 000001 is the index, independent of the stock universe.
    body = request_sync(args.ports[0], make_kline_request(1, b"000001"), MSG_KLINE)
    ds, *_ = parse_kline(body)
    dates = sorted(d for d in ds if START_INT <= d <= END_INT)
    BUILD.mkdir(parents=True, exist_ok=True)
    DATES_JSON.write_text(json.dumps(dates), encoding="utf-8")
    out(
        f"dates: {len(dates)} trading days  {dates[0]}..{dates[-1]}  "
        f"(window {min(START_INT, END_INT)}..{END_INT})"
    )
    out(f"universe: {len(ids)} instruments; date list -> {DATES_JSON}")


def load_dates() -> list[int]:
    if not DATES_JSON.exists():
        raise SystemExit("dates.json missing: run `python tools/backfill_3y.py dates` first")
    ds = json.loads(DATES_JSON.read_text(encoding="utf-8"))
    assert min(ds) == START_INT and max(ds) == END_INT and len(ds) == 725, (len(ds), min(ds), max(ds))
    return ds


# ----------------------------------------------------------------- daily bar
def cmd_bar(args):
    ids, idx, markets, mkts, codes = load_universe()
    dates = load_dates()
    reqs = [make_kline_request(mkts[i], codes[i], 800) for i in range(len(ids))]

    async def go():
        pool = Pool(args.ports, args.conns)
        await pool.open()
        t0 = time.time()
        try:
            bodies = await pool.fetch(reqs, MSG_KLINE, timeout=30)
        finally:
            await pool.close()
        out(f"bar: fetched {len(bodies)} responses in {time.time() - t0:.1f}s")
        return bodies, pool

    bodies, pool = asyncio.run(go())
    out(f"bar: retries={pool.retry_count} reconnects={pool.reconnect_count}")

    # Parse all responses; accumulate numpy arrays.
    date_parts = []
    open_parts = []
    high_parts = []
    low_parts = []
    close_parts = []
    volume_parts = []
    amount_parts = []
    idx_parts = []
    counts = []
    for i, body in enumerate(bodies):
        ds, os_, hs, ls, cs, vs, ams = parse_kline(body)
        counts.append(len(ds))
        if not ds:
            continue
        date_parts.append(np.asarray(ds, dtype=np.int32))
        open_parts.append(np.asarray(os_, dtype=np.int64))
        high_parts.append(np.asarray(hs, dtype=np.int64))
        low_parts.append(np.asarray(ls, dtype=np.int64))
        close_parts.append(np.asarray(cs, dtype=np.int64))
        volume_parts.append(np.asarray(vs, dtype=np.float64))
        amount_parts.append(np.asarray(ams, dtype=np.float64))
        idx_parts.append(np.full(len(ds), i, dtype=np.int32))
    all_dates = np.concatenate(date_parts)
    inwin = (all_dates >= START_INT) & (all_dates <= END_INT)
    out(
        f"bar: parsed {len(all_dates):,} bars; in-window {int(inwin.sum()):,}; "
        f"counts min/median/max = {min(counts)}/{int(np.median(counts))}/{max(counts)}"
    )
    arrs = {
        "date": all_dates[inwin],
        "inst": np.concatenate(idx_parts)[inwin],
        "open_i": np.concatenate(open_parts)[inwin],
        "high_i": np.concatenate(high_parts)[inwin],
        "low_i": np.concatenate(low_parts)[inwin],
        "close_i": np.concatenate(close_parts)[inwin],
        "volume": np.rint(np.concatenate(volume_parts)[inwin]).astype(np.int64),
        "amount": np.concatenate(amount_parts)[inwin],
    }
    del date_parts, open_parts, high_parts, low_parts, close_parts, volume_parts, amount_parts, idx_parts

    id_arr = np.array(ids, dtype=object)
    mk_arr = np.array(markets, dtype=object)
    inst = id_arr[arrs["inst"]]
    market = mk_arr[arrs["inst"]]
    # date object from unique day ints
    uniq, inv = np.unique(arrs["date"], return_inverse=True)
    day_objs = np.array([_date_from_int(int(d)) for d in uniq], dtype=object)
    trade_dates = day_objs[inv]
    out(f"bar: unique dates={len(uniq)} unique inst={len(np.unique(arrs['inst'])):,}")

    staging_bar = BUILD / "md" / "bar"
    staging_bar.mkdir(parents=True, exist_ok=True)

    # Write per-year files. Files contain 23 columns; year comes from hive path.
    for y in sorted({d.year for d in day_objs}):
        mask = np.array([d.year == y for d in trade_dates], dtype=bool)
        n = int(mask.sum())
        if not n:
            continue
        df = pd.DataFrame({
            "instrument_id": inst[mask],
            "market_key": market[mask],
            "trade_date": trade_dates[mask],
            "open_i": arrs["open_i"][mask],
            "high_i": arrs["high_i"][mask],
            "low_i": arrs["low_i"][mask],
            "close_i": arrs["close_i"][mask],
            "volume_v": arrs["volume"][mask],
            "amount_v": arrs["amount"][mask],
        })
        out(f"bar: writing year={y} rows={n:,} ...")
        (staging_bar / f"year={y}").mkdir(parents=True, exist_ok=True)
        con = duckdb.connect()
        con.execute("SET threads=4")
        con.register("df_bar", df)
        sql = f"""
        COPY (
          SELECT instrument_id, market_key,
                 CAST(CAST(trade_date AS DATE) AS TIMESTAMP) AS bar_time,
                 '1d' AS freq, 'none' AS adjust_type,
                 CAST(open_i / 1000.0 AS DECIMAL(20,6)) AS open,
                 CAST(high_i / 1000.0 AS DECIMAL(20,6)) AS high,
                 CAST(low_i / 1000.0 AS DECIMAL(20,6)) AS low,
                 CAST(close_i / 1000.0 AS DECIMAL(20,6)) AS close,
                 CAST(NULL AS DECIMAL(20,6)) AS pre_close,
                 CAST(volume_v AS BIGINT) AS volume,
                 CAST(amount_v AS DECIMAL(24,4)) AS amount,
                 CAST(NULL AS DOUBLE) AS turnover_pct,
                 CAST(NULL AS BIGINT) AS float_shares,
                 CAST(NULL AS INTEGER) AS up_count,
                 CAST(NULL AS INTEGER) AS down_count,
                 1 AS bar_count, TRUE AS is_complete, 'OHLC' AS ohlc_quality,
                 'quotation.K_Line' AS source_protocol, 'OK' AS quality,
                 CAST(json_object(
                   'price_divisor', 1000.0,
                   'raw_datetime', strftime(CAST(trade_date AS DATE), '%Y-%m-%d') || ' 15:00:00',
                   '_raw_id', 'bf3y_kline_' || replace(instrument_id, '.', '_') || '_' || replace(CAST(CAST(trade_date AS DATE) AS VARCHAR), '-', ''),
                   '_run_id', '{BACKFILL_RUN}',
                   '_batch_id', 'b_bf3y_kline_' || strftime(CAST(trade_date AS DATE), '%Y%m%d')
                 ) AS JSON) AS extra,
                 CAST(trade_date AS DATE) AS trade_date
          FROM df_bar
        ) TO '{((staging_bar / f'year={y}' / 'data_0.parquet').as_posix())}'
          (FORMAT PARQUET, COMPRESSION ZSTD, COMPRESSION_LEVEL 9)
        """
        t0 = time.time()
        con.execute(sql)
        con.unregister("df_bar")
        con.close()
        out(f"bar: wrote year={y} in {time.time() - t0:.1f}s")
        del df

    meta = {
        "phase": "bar",
        "start": str(START), "end": str(END),
        "responses": len(bodies), "counts_min": int(min(counts)), "counts_median": int(np.median(counts)),
        "counts_max": int(max(counts)), "in_window_rows": int(inwin.sum()),
        "dates": int(len(uniq)), "instruments": int(len(np.unique(arrs["inst"]))),
        "retries": int(pool.retry_count), "reconnects": int(pool.reconnect_count),
    }
    (BUILD / "bar_summary.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    out("bar: DONE ->", BUILD / "md" / "bar")


# ----------------------------------------------------------------- minute
def parse_history_orders(buf: bytes):
    """Return counts of (price delta, unknown, volume) for HistoryOrders.

    Data starts after '<H count, <f pre_close' at offset 6. Price is a running
    sum divided by 100; avg_price is built from the unknown column (see doc).
    """
    n = struct.unpack_from("<H", buf, 0)[0]
    pos = 6
    dp = [0] * n
    du = [0] * n
    dv = [0] * n
    for i in range(n):
        p, pos = _get_price(buf, pos)
        u, pos = _get_price(buf, pos)
        v, pos = _get_price(buf, pos)
        dp[i] = p
        du[i] = u
        dv[i] = v
    if pos != len(buf):
        raise ValueError(f"HistoryOrders parse ended at {pos}/{len(buf)}")
    return np.asarray(dp, dtype=np.int64), np.asarray(du, dtype=np.int64), np.asarray(dv, dtype=np.int64)


def _minute_time_template(day_int: int) -> np.ndarray:
    d = _date_from_int(day_int)
    base = np.datetime64(d.isoformat(), "m")
    arr = np.empty(240, dtype="datetime64[m]")
    arr[:120] = base + np.arange(120, dtype="timedelta64[m]") + np.timedelta64(9 * 60 + 30, "m")
    arr[120:] = base + np.arange(120, dtype="timedelta64[m]") + np.timedelta64(13 * 60, "m")
    return arr.astype("datetime64[s]")


def build_minute_day(date_int: int, ids: list[str], markets: list[str], bodies: list[bytes], observed: datetime):
    """Decode one date's 5,587 responses into minute and meta pandas DataFrames."""
    counts = np.empty(len(bodies), dtype=np.int32)
    firsts = np.zeros(len(bodies), dtype=np.int64)
    # The HistoryOrders body header is <H count, <f pre_close.  pre_close is
    # upstream data (it differs from the previous unadjusted close on
    # ex-rights/first-listing days), so keep it verbatim in the meta row.
    pre_closes = np.zeros(len(bodies), dtype=np.float64)
    dparts = []
    uparts = []
    vparts = []
    nonempty_idx = []
    for i, b in enumerate(bodies):
        n = struct.unpack_from("<H", b, 0)[0]
        counts[i] = n
        if len(b) >= 6:
            pre_closes[i] = struct.unpack_from("<f", b, 2)[0]
        if n == 0:
            continue
        dp, du, dv = parse_history_orders(b)
        nonempty_idx.append(i)
        firsts[i] = du[0]
        dparts.append(dp)
        uparts.append(du)
        vparts.append(dv)
    rows = int(counts.sum())
    if rows == 0:
        return None, None, counts
    nz = np.asarray(nonempty_idx, dtype=np.int64)
    cnt = counts[nz].astype(np.int64)
    starts = np.r_[0, np.cumsum(cnt)[:-1]].astype(np.int64)
    d = np.concatenate(dparts).astype(np.int64)
    u = np.concatenate(uparts).astype(np.int64)
    v = np.concatenate(vparts).astype(np.int64)
    total = len(d)
    if total != rows:
        raise AssertionError((total, rows))
    # within-group cumulative sums (via global cumsum minus base before group)
    gd = np.cumsum(d)
    gu = np.cumsum(u)
    base_d = np.r_[0, gd[starts[1:] - 1]] if len(starts) > 1 else np.array([0], dtype=np.int64)
    base_u = np.r_[0, gu[starts[1:] - 1]] if len(starts) > 1 else np.array([0], dtype=np.int64)
    last_cents = gd - np.repeat(base_d, cnt)
    first_d = d[starts]
    avg_scaled = np.repeat(first_d * 100, cnt) + (gu - np.repeat(base_u, cnt))

    local_idx = np.arange(total, dtype=np.int32) - np.repeat(starts.astype(np.int32), cnt)
    inst_idx = np.repeat(nz.astype(np.int32), cnt)
    # time template: fast path when all counts are 240
    tmpl = _minute_time_template(date_int)
    if np.all(cnt == 240):
        minute_at = np.tile(tmpl, len(nz))
    else:
        minute_at = np.concatenate([tmpl[:int(c)] for c in cnt])

    id_arr = np.array(ids, dtype=object)
    mk_arr = np.array(markets, dtype=object)
    minute = pd.DataFrame({
        "instrument_id": id_arr[inst_idx],
        "market_key": mk_arr[inst_idx],
        "point_index": local_idx,
        "minute_at": minute_at.astype("datetime64[us]"),
        "last_cents": last_cents,
        "avg_scaled": avg_scaled,
        "volume_v": v,
    })
    d = _date_from_int(date_int)
    batch_id = f"b_bf3y_{date_int}"
    meta = pd.DataFrame({
        "instrument_id": id_arr[nz],
        "market_key": mk_arr[nz],
        "trade_date": [d] * len(nz),
        "source_protocol": ["quotation.HistoryOrders"] * len(nz),
        "raw_id": ["bf3y_min_" + str(int(i)) for i in (date_int * 100000 + nz)],
        "run_id": [BACKFILL_RUN] * len(nz),
        "batch_id": [batch_id] * len(nz),
        "minute_template": [MINUTE_TEMPLATE] * len(nz),
        "volume_raw_unit": ["LOT"] * len(nz),
        "first_avg_increment_raw": firsts[nz],
        "pre_close": pre_closes[nz],
        "pre_close_source": ["UPSTREAM"] * len(nz),
    })
    out2 = {
        "date": date_int, "rows": total, "stocks_nonempty": len(nz),
        "stocks_empty": int((counts == 0).sum()),
        "count_hist": {str(k): int(v) for k, v in sorted(Counter(counts.tolist()).items())},
        "observed": observed.isoformat(), "batch_id": batch_id,
    }
    return minute, meta, out2


async def _minute_one_date(pool: Pool, date_int: int, ids: list[str], mkts: list[int], codes: list[bytes]):
    reqs = [make_hist_request(mkts[i], codes[i], date_int) for i in range(len(ids))]
    return await pool.fetch(reqs, MSG_HIST, timeout=30.0)


def _write_minute_day(con: duckdb.DuckDBPyConnection, date_int: int, minute: pd.DataFrame | None,
                      meta: pd.DataFrame | None, out2: dict):
    day_iso = _date_from_int(date_int).isoformat()
    base_min = BUILD / "md" / "intraday_minute" / f"trade_date={day_iso}"
    base_meta = BUILD / "md" / "intraday_minute_meta" / f"trade_date={day_iso}"
    base_min.mkdir(parents=True, exist_ok=True)
    base_meta.mkdir(parents=True, exist_ok=True)
    fm = base_min / "data_0.parquet"
    fmeta = base_meta / "data_0.parquet"
    tmp_min = Path(str(fm) + ".tmp")
    tmp_meta = Path(str(fmeta) + ".tmp")
    for tmp in (tmp_min, tmp_meta):
        if tmp.exists():
            tmp.unlink()
    observed = datetime.now(timezone.utc).replace(tzinfo=None)
    if minute is not None:
        con.register("df_min", minute)
        sql = f"""
        COPY (
          SELECT instrument_id, market_key, CAST(point_index AS INTEGER) AS point_index,
                 CAST(minute_at AS TIMESTAMP) AS minute_at,
                 CAST(TRUE AS BOOLEAN) AS time_inferred,
                 CAST(CAST(last_cents AS DECIMAL(20,0)) / 100 AS DECIMAL(20,6)) AS last_price,
                 CAST(CAST(avg_scaled AS DECIMAL(20,0)) / 10000 AS DECIMAL(20,6)) AS avg_price,
                 CAST(volume_v AS BIGINT) AS volume,
                 'LOT' AS volume_unit, CAST(100 AS SMALLINT) AS volume_multiplier,
                 CAST(NULL AS DECIMAL(24,4)) AS amount,
                 'quotation.HistoryOrders' AS source_protocol,
                 'b_bf3y_{date_int}' AS batch_id,
                 TIMESTAMP '{observed.isoformat(sep=' ')}' AS observed_at,
                 'PARTIAL' AS quality,
                 DATE '{day_iso}' AS trade_date
          FROM df_min
        ) TO '{tmp_min.as_posix()}'
          (FORMAT PARQUET, COMPRESSION ZSTD, COMPRESSION_LEVEL 9)
        """
        con.execute(sql)
        con.unregister("df_min")
        os.replace(tmp_min, fm)
    if meta is not None:
        con.register("df_meta", meta)
        sql = f"""
        COPY (
          SELECT instrument_id, market_key, CAST(trade_date AS DATE) AS trade_date,
                 source_protocol, raw_id, run_id, batch_id, minute_template,
                 volume_raw_unit, CAST(first_avg_increment_raw AS BIGINT) AS first_avg_increment_raw,
                 CAST(pre_close AS DOUBLE) AS pre_close, pre_close_source
          FROM df_meta
        ) TO '{tmp_meta.as_posix()}'
          (FORMAT PARQUET, COMPRESSION ZSTD, COMPRESSION_LEVEL 9)
        """
        con.execute(sql)
        con.unregister("df_meta")
        os.replace(tmp_meta, fmeta)
    out2["written"] = True
    return out2


_MIN_IDS = _MIN_MARKETS = _MIN_MKTS = _MIN_CODES = None


def _minute_worker_init():
    global _MIN_IDS, _MIN_MARKETS, _MIN_MKTS, _MIN_CODES
    _MIN_IDS, _, _MIN_MARKETS, _MIN_MKTS, _MIN_CODES = load_universe()


def _minute_worker(date_int: int, bodies: list[bytes]):
    """Process-pool function: parse and write one date without blocking the fetch loop."""
    t0 = time.time()
    minute, meta, summary = build_minute_day(
        date_int, _MIN_IDS, _MIN_MARKETS, bodies,
        datetime.now(timezone.utc).replace(tzinfo=None),
    )
    con = duckdb.connect()
    con.execute("SET threads=2")
    _write_minute_day(con, date_int, minute, meta, summary)
    con.close()
    summary["worker_s"] = round(time.time() - t0, 2)
    return summary


def cmd_minute(args):
    ids, _idx, markets, mkts, codes = load_universe()
    dates = load_dates()
    BUILD.mkdir(parents=True, exist_ok=True)
    done = 0
    for d in dates:
        if (BUILD / "md" / "intraday_minute" / f"trade_date={_date_from_int(d).isoformat()}" / "data_0.parquet").exists() and (
            BUILD / "md" / "intraday_minute_meta" / f"trade_date={_date_from_int(d).isoformat()}" / "data_0.parquet"
        ).exists():
            done += 1
    out(f"minute: {len(dates)} dates; already staged completed={done}")

    async def go():
        pool = Pool(args.ports, args.conns)
        await pool.open()
        loop = asyncio.get_running_loop()
        executor = ProcessPoolExecutor(max_workers=args.workers, initializer=_minute_worker_init)
        pending = {}

        def emit(fut):
            d, t0, t1, fpos = pending.pop(fut)
            summary = fut.result()  # raises if the parse/write process failed
            summary["fetch_s"] = round(t1 - t0, 2)
            summary["write_wall_s"] = round(time.time() - t1, 2)
            with open(PROGRESS_MINUTE, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(summary, ensure_ascii=False) + "\n")
            out(
                f"[{fpos + 1}/{len(dates)}] {_date_from_int(d).isoformat()} rows={summary['rows']:,} "
                f"stocks={summary['stocks_nonempty']} empty={summary['stocks_empty']} "
                f"fetch={summary['fetch_s']}s worker={summary['worker_s']}s"
            )

        try:
            started = 0
            for pos, d in enumerate(dates):
                day_iso = _date_from_int(d).isoformat()
                fm = BUILD / "md" / "intraday_minute" / f"trade_date={day_iso}" / "data_0.parquet"
                fmeta = BUILD / "md" / "intraday_minute_meta" / f"trade_date={day_iso}" / "data_0.parquet"
                if fm.exists() and fmeta.exists():
                    continue
                t0 = time.time()
                bodies = await _minute_one_date(pool, d, ids, mkts, codes)
                t1 = time.time()
                fut = loop.run_in_executor(executor, _minute_worker, d, bodies)
                pending[fut] = (d, t0, t1, pos)
                del bodies
                started += 1
                while len(pending) >= args.pipeline:
                    done, _ = await asyncio.wait(list(pending), return_when=FIRST_COMPLETED)
                    for f in done:
                        emit(f)
                if args.max_new and started >= args.max_new:
                    break
            while pending:
                done, _ = await asyncio.wait(list(pending), return_when=FIRST_COMPLETED)
                for f in done:
                    emit(f)
        finally:
            executor.shutdown(wait=True)
            await pool.close()
        out(f"minute: done; retries={pool.retry_count} reconnects={pool.reconnect_count}")

    asyncio.run(go())
    out("minute: DONE ->", BUILD / "md" / "intraday_minute")


def cmd_summary(args):
    rows = []
    if PROGRESS_MINUTE.exists():
        for line in PROGRESS_MINUTE.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    out(json.dumps({
        "staged_dates": len(rows),
        "rows": sum(r["rows"] for r in rows),
        "stocks_empty": sum(r["stocks_empty"] for r in rows),
        "nonstandard_counts": sum(1 for r in rows if any(int(k) not in (0, 240) for k in r["count_hist"])),
    }, ensure_ascii=False))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["dates", "bar", "minute", "summary"])
    ap.add_argument("--ports", default="17777-17801")
    ap.add_argument("--conns", type=int, default=400)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--pipeline", type=int, default=2)
    ap.add_argument("--max-new", type=int, default=0,
                    help="stop after N new dates (restart the Python process to release memory)")
    args = ap.parse_args()
    args.ports = parse_ports(args.ports)
    return {"dates": cmd_dates, "bar": cmd_bar, "minute": cmd_minute, "summary": cmd_summary}[args.stage](args) or 0


if __name__ == "__main__":
    raise SystemExit(main())
