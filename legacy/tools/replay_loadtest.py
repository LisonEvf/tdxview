#!/usr/bin/env python3
"""Load/framing test for the semantic TDX server.

Requests are still sampled from captured requests in ops.raw_payload, but the
server no longer promises byte-identical old responses.  For the four core
time-series protocols it checks the returned body's structural header/count
and complete varint parse.  Other registered data protocols are rebuilt by
their own codecs; this load tool checks their framing, and control/stream
pass-through responses are framing-checked only.  Full per-codec roundtrip
checks live in cpp_server/tests.

Examples:
  python tools/replay_loadtest.py --server 127.0.0.1:17777 --concurrency 8
  python tools/replay_loadtest.py --msg-id 4020 --random-customize
"""
from __future__ import annotations

import argparse
import random
import socket
import struct
import threading
import time
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
DEFAULT_ROOT = REPO / "data" / "warehouse" / "2026_12_parquet"
SEMANTIC_MSGS = {0x0523, 0x0537, 0x0FEB, 0x0FB4}


def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray(n)
    view = memoryview(buf)
    got = 0
    while got < n:
        k = sock.recv_into(view[got:], n - got)
        if k == 0:
            raise ConnectionError(f"peer closed after {got}/{n} bytes")
        got += k
    return bytes(buf)


def load_requests(root: Path, msg_ids: list[int] | None) -> list[tuple[bytes, int]]:
    con = duckdb.connect()
    where = "parse_outcome = 'REPLAY_FRAME' AND msg_id IS NOT NULL"
    if msg_ids:
        where += " AND msg_id IN (" + ",".join(str(int(m)) for m in msg_ids) + ")"
    rows = con.execute(
        f"""
        SELECT request_body_hex, msg_id
        FROM read_parquet('{str(root / 'ops' / 'raw_payload' / '**' / '*.parquet').replace(chr(92), '/')}',
                          hive_partitioning=true, union_by_name=true)
        WHERE {where}
        """
    ).fetchall()
    out = []
    for hx, msg in rows:
        raw = bytes.fromhex(hx)
        if len(raw) < 12 or int.from_bytes(raw[10:12], "little") != int(msg):
            raise SystemExit(f"bad stored request: msg_id mismatch {msg}")
        out.append((raw, int(msg)))
    return out


def _varint(body: bytes, pos: int) -> tuple[int, int]:
    if pos >= len(body):
        raise ValueError("short varint")
    b = body[pos]
    pos += 1
    mag = b & 0x3F
    if b & 0x80:
        shift = 6
        for _ in range(8):
            if pos >= len(body):
                raise ValueError("short varint continuation")
            x = body[pos]
            pos += 1
            mag |= (x & 0x7F) << shift
            shift += 7
            if not (x & 0x80):
                break
        else:
            raise ValueError("varint too long")
    return (-mag if b & 0x40 else mag), pos


def semantic_shape_ok(msg: int, body: bytes) -> bool:
    """Structural sanity, not a check that the old captured bytes were reproduced."""
    if msg not in SEMANTIC_MSGS:
        return True
    try:
        if msg == 0x0FB4:          # HistoryOrders: count, pre_close, 3 varints each
            if len(body) < 6:
                return False
            count = struct.unpack_from("<H", body)[0]
            pos = 6
            for _ in range(count):
                for _ in range(3):
                    _, pos = _varint(body, pos)
            return pos == len(body)
        if msg == 0x0537:          # live TickChart: count, header2, 3 varints each
            if len(body) < 4:
                return False
            count = struct.unpack_from("<H", body)[0]
            pos = 4
            for _ in range(count):
                for _ in range(3):
                    _, pos = _varint(body, pos)
            return pos == len(body)
        if msg == 0x0FEB:          # HistoryTickChart: count, m, n, 3 varints each
            if len(body) < 10:
                return False
            count = struct.unpack_from("<H", body)[0]
            pos = 10
            for _ in range(count):
                for _ in range(3):
                    _, pos = _varint(body, pos)
            return pos == len(body)
        if msg == 0x0523:          # K-line: count, date, 4 varints, float pair
            if len(body) < 2:
                return False
            count = struct.unpack_from("<H", body)[0]
            pos = 2
            for i in range(count):
                if pos + 4 > len(body):
                    return False
                date_num = struct.unpack_from("<I", body, pos)[0]
                pos += 4
                for _ in range(4):
                    _, pos = _varint(body, pos)
                if pos + 8 > len(body):
                    return False
                pos += 8
                # optional up/down words: only last record can consume a tail
                # without a following date; accept a valid body through count.
                if i + 1 < count:
                    nxt = struct.unpack_from("<I", body, pos)[0] if pos + 4 <= len(body) else 0
                    if not (20040101 <= nxt <= 20991231):
                        pos += 4
                elif pos < len(body):
                    pos += 4
            return pos == len(body)
    except Exception:
        return False
    return True


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--server", default="127.0.0.1:17777")
    p.add_argument("--root", default=str(DEFAULT_ROOT))
    p.add_argument("--concurrency", type=int, default=8)
    p.add_argument("--requests", type=int, default=0, help="0 = every distinct replay request once")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--timeout", type=float, default=15.0)
    p.add_argument("--random-customize", action="store_true",
                   help="overwrite header customize (bytes 1..4) on every request to test normalization/echo")
    p.add_argument("--msg-id", type=int, action="append",
                   help="restrict to msg_id (decimal, repeatable), e.g. 4020 or 1315")
    p.add_argument("--skip-verify", action="store_true", help="throughput only (still checks framing)")
    args = p.parse_args()

    host, port = args.server.rsplit(":", 1)
    port = int(port)
    root = Path(args.root).resolve()
    t0 = time.perf_counter()
    frames = load_requests(root, args.msg_id)
    if not frames:
        print("no requests loaded")
        return 1
    print(f"loaded requests={len(frames)} in {time.perf_counter() - t0:.2f}s")

    total = args.requests if args.requests > 0 else len(frames)
    rng = random.Random(args.seed)
    indices = list(range(len(frames))) if total == len(frames) else [rng.randrange(len(frames)) for _ in range(total)]
    rng.shuffle(indices)
    chunks = [indices[i::args.concurrency] for i in range(args.concurrency)]
    results = [None] * args.concurrency

    def worker(tid: int, chunk: list[int]) -> None:
        sock = socket.create_connection((host, port), timeout=args.timeout)
        sock.settimeout(args.timeout)
        n_ok = n_err = n_bytes = 0
        first_err = ""
        try:
            for idx in chunk:
                raw, msg = frames[idx]
                if args.random_customize:
                    raw = bytearray(raw)
                    cust = rng.getrandbits(32)
                    raw[1:5] = cust.to_bytes(4, "little")
                    raw = bytes(raw)
                sock.sendall(raw)
                hdr = recv_exact(sock, 16)
                prefix, flag, custom_out, unknown, mid, zlen, ulen = struct.unpack("<IBIBHHH", hdr)
                body = recv_exact(sock, zlen) if zlen else b""
                ok = prefix == 0x0074CBB1 and mid == msg and zlen == ulen == len(body)
                if args.random_customize:
                    ok = ok and custom_out == int.from_bytes(raw[1:5], "little")
                if ok and not args.skip_verify:
                    ok = semantic_shape_ok(msg, body)
                if ok:
                    n_ok += 1
                    n_bytes += 16 + len(body)
                else:
                    n_err += 1
                    if not first_err:
                        first_err = f"msg={msg} prefix={prefix:#x} mid={mid} len={ulen}/{zlen} body={len(body)}"
        except Exception as exc:  # noqa: BLE001 - report the first error
            n_err += 1
            first_err = first_err or f"{type(exc).__name__}: {exc}"
        finally:
            sock.close()
        results[tid] = (n_ok, n_err, n_bytes, first_err)

    started = time.perf_counter()
    threads = [threading.Thread(target=worker, args=(i, chunks[i]), daemon=True) for i in range(args.concurrency)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - started
    ok = sum(r[0] for r in results if r)
    err = sum(r[1] for r in results if r)
    nbytes = sum(r[2] for r in results if r)
    first_err = next((r[3] for r in results if r and r[3]), "")
    print(f"concurrency={args.concurrency} requests={total} ok={ok} errors={err} "
          f"elapsed={elapsed:.2f}s qps={total / elapsed:.0f} bytes_out={nbytes}")
    if err:
        print("first error:", first_err)
        return 1
    print("OK: semantic framing verified" if not args.skip_verify else "OK: framing verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
