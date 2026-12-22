#!/usr/bin/env python3
"""End-to-end semantic-service test.

Starts a mock TDX upstream and a real tdx_server process.  Verifies the core
contract: upstream bodies are parsed, persisted as structured rows, and the
wire body sent downstream is rebuilt from those rows.  Also verifies the
live-vs-history split: a live query refreshes after its TTL (so a later query
sees new points), while an explicit past-date query is finalized and never
refetched.
"""
from __future__ import annotations

import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
EXE = REPO / "cpp_server" / "build" / "tdx_server.exe"
FIXTURE = HERE / "fixtures" / "live_capture_20261221.txt"


def fixture_sample(msg_id):
    for line in FIXTURE.read_text(encoding="ascii").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split(" ", 2)
        if int(parts[0]) == msg_id:
            return bytes.fromhex(parts[1]), bytes.fromhex(parts[2])
    raise KeyError(f"no fixture sample for 0x{msg_id:04x}")


def varint(value: int) -> bytes:
    neg = value < 0
    mag = abs(value)
    first = mag & 0x3F
    if neg:
        first |= 0x40
    mag >>= 6
    if mag:
        first |= 0x80
    out = bytearray([first])
    while mag:
        b = mag & 0x7F
        mag >>= 7
        out.append(b | (0x80 if mag else 0))
    return bytes(out)


def read_varint(data: bytes, pos: int):
    b = data[pos]
    pos += 1
    mag = b & 0x3F
    if b & 0x80:
        shift = 6
        while True:
            x = data[pos]
            pos += 1
            mag |= (x & 0x7F) << shift
            shift += 7
            if not (x & 0x80):
                break
    return (-mag if b & 0x40 else mag), pos


def frame(msg: int, body: bytes, customize: int = 0) -> bytes:
    assert len(body) <= 0xFFFF
    return struct.pack("<IBIBHHH", 0x0074CBB1, 0x0C, customize, 0, msg,
                       len(body), len(body)) + body


def request(msg: int, payload_after_msg: bytes, customize: int) -> bytes:
    body = struct.pack("<H", msg) + payload_after_msg
    return struct.pack("<BIBHH", 0x0C, customize, 1, len(body), len(body)) + body


def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError(f"closed after {len(buf)}/{n}")
        buf += chunk
    return bytes(buf)


def read_request(sock: socket.socket):
    h = recv_exact(sock, 10)
    _, _, _, b1, b2 = struct.unpack("<BIBHH", h)
    body = recv_exact(sock, b1 or b2)
    return struct.unpack_from("<H", body)[0], h + body


def parse_history_orders(body: bytes):
    count, pre = struct.unpack_from("<Hf", body, 0)
    pos = 6
    pts = []
    for _ in range(count):
        p, pos = read_varint(body, pos)
        a, pos = read_varint(body, pos)
        v, pos = read_varint(body, pos)
        pts.append((p, a, v))
    assert pos == len(body)
    return pre, pts


def parse_tick(body: bytes, history: bool):
    if history:
        count, h2, h3 = struct.unpack_from("<HII", body, 0)
        pos = 10
    else:
        count, h2 = struct.unpack_from("<HH", body, 0)
        h3 = 0
        pos = 4
    pts = []
    for _ in range(count):
        p, pos = read_varint(body, pos)
        a, pos = read_varint(body, pos)
        v, pos = read_varint(body, pos)
        pts.append((p, a, v))
    assert pos == len(body)
    return h2, h3, pts


def parse_kline(body: bytes):
    count = struct.unpack_from("<H", body, 0)[0]
    pos = 2
    bars = []
    for _ in range(count):
        date_num = struct.unpack_from("<I", body, pos)[0]
        pos += 4
        vals = []
        for _ in range(4):
            v, pos = read_varint(body, pos)
            vals.append(v)
        vol, amt = struct.unpack_from("<ff", body, pos)
        pos += 8
        bars.append((date_num, vals, vol, amt))
    assert pos == len(body)
    return bars


class MockUpstream:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        self.lock = threading.Lock()
        self.counts: dict[int, int] = {}
        self.handlers = {}
        self.running = True
        self.thread = threading.Thread(target=self._accept, daemon=True)
        self.thread.start()

    def count(self, msg):
        with self.lock:
            return self.counts.get(msg, 0)

    def _accept(self):
        self.sock.settimeout(0.2)
        while self.running:
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._conn, args=(conn,), daemon=True).start()

    def _conn(self, conn):
        try:
            conn.settimeout(2)
            while True:
                msg, _ = read_request(conn)
                if msg == 0x000D:
                    conn.sendall(frame(0x000D, b"\x01\x00"))
                    continue
                with self.lock:
                    self.counts[msg] = self.counts.get(msg, 0) + 1
                    n = self.counts[msg]
                    handler = self.handlers[msg]
                body = handler(n)
                conn.sendall(frame(msg, body))
        except (ConnectionError, OSError, TimeoutError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self):
        self.running = False
        try:
            self.sock.close()
        except OSError:
            pass


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def start_server(root, state, upstream_port, port, ttl="0.4", extra=None,
                 reference_ttl=None, reference_long_ttl=None,
                 extra_args=None):
    if reference_ttl is None:
        reference_ttl = ttl
    if reference_long_ttl is None:
        reference_long_ttl = ttl
    args = [
        str(EXE), "--parquet-root", root, "--state-db", state,
        "--host", "127.0.0.1", "--port", str(port),
        "--realtime-ttl-sec", ttl,
        "--reference-ttl-sec", reference_ttl,
        "--reference-long-ttl-sec", reference_long_ttl,
        "--upstream-timeout-ms", "2000",
        "--upstream-pool-size", "2",
        "--upstream-min-interval-ms", "0", "--quiet",
    ]
    if upstream_port is None:
        args.append("--no-upstream")
    else:
        # Redirect all three protocol families to the mock.  In particular
        # 0x1218/0x122a.. and 0x124a are MAC-family msg_ids and must never
        # silently hit a real upstream during tests.
        args += ["--upstream-std", f"127.0.0.1:{upstream_port}",
                 "--upstream-mac", f"127.0.0.1:{upstream_port}",
                 "--upstream-ex", f"127.0.0.1:{upstream_port}"]
    if extra:
        args += extra
    if extra_args:
        args += extra_args
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deadline = time.time() + 8
    while time.time() < deadline:
        if p.poll() is not None:
            out, err = p.communicate()
            raise RuntimeError(f"server died: {out.decode(errors='replace')}\n{err.decode(errors='replace')}")
        try:
            c = socket.create_connection(("127.0.0.1", port), timeout=0.1)
            c.close()
            return p
        except OSError:
            time.sleep(0.05)
    p.kill()
    raise RuntimeError("server did not listen")


def stop_server(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=3)


def call(port, raw):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(raw)
        h = recv_exact(s, 16)
        prefix, flag, custom, unknown, msg, zlen, ulen = struct.unpack("<IBIBHHH", h)
        body = recv_exact(s, zlen) if zlen else b""
        assert prefix == 0x0074CBB1 and len(body) == zlen
        return msg, custom, body


def make_canonical(root):
    """Complete v3-shaped 240-point minute partition for CN.SH.600000."""
    minute_dir = Path(root) / "md" / "intraday_minute" / "trade_date=2026-12-18"
    meta_dir = Path(root) / "md" / "intraday_minute_meta" / "trade_date=2026-12-18"
    minute_dir.mkdir(parents=True, exist_ok=True)
    meta_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("""
        CREATE TEMP TABLE m AS
        SELECT i::INTEGER AS point_index,
          CASE i WHEN 0 THEN 10.00 WHEN 1 THEN 10.10 WHEN 2 THEN 10.05 ELSE 10.05 END AS last_price,
          CASE i WHEN 0 THEN 10.00 WHEN 1 THEN 10.05 WHEN 2 THEN 10.06 ELSE 10.06 END AS avg_price,
          CASE i WHEN 0 THEN 100 WHEN 1 THEN 120 WHEN 2 THEN 80 ELSE 80 END AS volume
        FROM range(240) t(i)
    """)
    con.execute(f"""
      COPY (SELECT 'CN.SH.600000'::VARCHAR instrument_id, 'CN.SH'::VARCHAR market_key,
        point_index::INTEGER point_index,
        TIMESTAMP '2026-12-18 09:30:00' + point_index * INTERVAL 1 MINUTE AS minute_at,
        TRUE time_inferred, last_price::DECIMAL(20,6) last_price,
        avg_price::DECIMAL(20,6) avg_price, volume::BIGINT volume,
        'LOT' volume_unit, 100::SMALLINT volume_multiplier,
        NULL::DECIMAL(24,4) amount, 'quotation.HistoryOrders' source_protocol,
        'b_test' batch_id, TIMESTAMP '2026-12-18 16:00:00' observed_at,
        'PARTIAL' quality, DATE '2026-12-18' trade_date
        FROM m ORDER BY point_index)
      TO '{minute_dir.as_posix()}/data_0.parquet' (FORMAT PARQUET)
    """)
    con.execute(f"""
      COPY (SELECT 'CN.SH.600000'::VARCHAR instrument_id, 'CN.SH'::VARCHAR market_key,
        DATE '2026-12-18' trade_date, 'quotation.HistoryOrders' source_protocol,
        'raw' raw_id, 'run' run_id, 'b_test' batch_id,
        'template' minute_template, 'LOT' volume_raw_unit,
        0::BIGINT first_avg_increment_raw,
        9.25::DOUBLE pre_close, 'UPSTREAM' pre_close_source)
      TO '{meta_dir.as_posix()}/data_0.parquet' (FORMAT PARQUET)
    """)
    con.close()


def make_incomplete_canonical(root):
    """A contiguous but truncated 3-point canonical day; the server must reject it."""
    day = "2026-12-17"
    minute_dir = Path(root) / "md" / "intraday_minute" / f"trade_date={day}"
    meta_dir = Path(root) / "md" / "intraday_minute_meta" / f"trade_date={day}"
    minute_dir.mkdir(parents=True, exist_ok=True)
    meta_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"""
      COPY (SELECT 'CN.SH.600000'::VARCHAR instrument_id, 'CN.SH'::VARCHAR market_key,
        i::INTEGER point_index,
        TIMESTAMP '{day} 09:30:00' + i * INTERVAL 1 MINUTE AS minute_at,
        TRUE time_inferred, CAST(10.00 AS DECIMAL(20,6)) last_price,
        CAST(10.00 AS DECIMAL(20,6)) avg_price, 100::BIGINT volume,
        'LOT' volume_unit, 100::SMALLINT volume_multiplier,
        NULL::DECIMAL(24,4) amount, 'quotation.HistoryOrders' source_protocol,
        'b_test' batch_id, TIMESTAMP '{day} 16:00:00' observed_at,
        'PARTIAL' quality, DATE '{day}' trade_date
        FROM range(3) t(i) ORDER BY point_index)
      TO '{minute_dir.as_posix()}/data_0.parquet' (FORMAT PARQUET)
    """)
    con.execute(f"""
      COPY (SELECT 'CN.SH.600000'::VARCHAR instrument_id, 'CN.SH'::VARCHAR market_key,
        DATE '{day}' trade_date, 'quotation.HistoryOrders' source_protocol,
        'raw' raw_id, 'run' run_id, 'b_test' batch_id,
        'template' minute_template, 'LOT' volume_raw_unit,
        0::BIGINT first_avg_increment_raw,
        9.25::DOUBLE pre_close, 'UPSTREAM' pre_close_source)
      TO '{meta_dir.as_posix()}/data_0.parquet' (FORMAT PARQUET)
    """)
    con.close()


def main():
    assert EXE.exists(), EXE
    tmp = Path(tempfile.mkdtemp(prefix="tdx_semantic_test_"))
    root = tmp / "parquet"
    root.mkdir()
    state = tmp / "state.duckdb"
    make_canonical(root)
    make_incomplete_canonical(root)

    up = MockUpstream()
    port = free_port()
    proc = None
    try:
        # live tick: first call returns 2 points, after TTL returns 3.
        def tick_body(n):
            pts = [(1000, 10000, 10), (10, 20, 20)]
            if n >= 2:
                pts.append((5, 30, 30))
            return struct.pack("<HH", len(pts), 7) + b"".join(
                varint(p) + varint(a) + varint(v) for p, a, v in pts)

        up.handlers[0x0537] = tick_body
        up.handlers[0x0FB4] = lambda n: (
            struct.pack("<Hf", 3, 9.5) +
            b"".join(varint(p) + varint(a) + varint(v)
                     for p, a, v in [(100, 5, 100), (20, 10, 110), (-30, -2, 90)]))
        up.handlers[0x0FEB] = lambda n: (
            struct.pack("<HII", 2, 11, 22) +
            b"".join(varint(p) + varint(a) + varint(v)
                     for p, a, v in [(200, 2000, 20), (10, 10, 30)]))
        up.handlers[0x0523] = lambda n: (
            struct.pack("<H", 2 if n == 1 else 3) +
            b"".join(struct.pack("<I", d) + b"".join(varint(x) for x in [5000, 5010, 5020, 4990]) +
                     struct.pack("<ff", 100.0, 200.0)
                     for d in ([20261217, 20261218] if n == 1 else [20261216, 20261217, 20261218])))
        up.handlers[0x044E] = lambda n: struct.pack("<H", 5000 + n)
        up.handlers[0x0FB5] = lambda n: struct.pack("<Hf", 0, 0.0)
        up.handlers[0x0004] = lambda n: struct.pack("<H", 100 + n)

        proc = start_server(str(root), str(state), up.port, port)
        custom = 0xA1B2C3D4

        # 1. live TickChart: structured store hit within TTL.
        tk = request(0x0537, struct.pack("<H6sHH", 0, b"000001", 0, 0xBA00), custom)
        m, c, b1 = call(port, tk)
        assert m == 0x0537 and c == custom
        assert len(parse_tick(b1, False)[2]) == 2
        assert up.count(0x0537) == 1
        m, c, b2 = call(port, tk)
        assert b2 == b1 and up.count(0x0537) == 1 and c == custom

        # 2. after TTL the old snapshot is stale and must fetch/parse/store anew.
        time.sleep(0.6)
        m, c, b3 = call(port, tk)
        assert len(parse_tick(b3, False)[2]) == 3, parse_tick(b3, False)
        assert up.count(0x0537) == 2

        # 3. explicit historical date: persisted finalized, no TTL and no refetch.
        payload = struct.pack("<i", -20240102) + bytes([1]) + b"000001"
        ht = request(0x0FEB, payload, 0x01020304)
        _, _, hb1 = call(port, ht)
        h2, h3, pts = parse_tick(hb1, True)
        assert (h2, h3) == (11, 22) and len(pts) == 2
        assert up.count(0x0FEB) == 1
        time.sleep(0.6)
        _, _, hb2 = call(port, ht)
        assert hb2 == hb1 and up.count(0x0FEB) == 1

        # 4. HistoryOrders fallback through upstream, then final without TTL.
        payload = struct.pack("<IB6s", 20200102, 0, b"000002")
        ho = request(0x0FB4, payload, 0x11223344)
        _, _, ob1 = call(port, ho)
        pre, pts = parse_history_orders(ob1)
        assert abs(pre - 9.5) < 1e-6 and len(pts) == 3
        assert up.count(0x0FB4) == 1
        time.sleep(0.6)
        _, _, ob2 = call(port, ho)
        assert ob2 == ob1 and up.count(0x0FB4) == 1

        # 5. canonical warehouse: no upstream request at all for this old date.
        payload = struct.pack("<IB6s", 20261218, 1, b"600000")
        ch = request(0x0FB4, payload, 0x55667788)
        _, _, cb = call(port, ch)
        pre2, cpts = parse_history_orders(cb)
        assert len(cpts) == 240, len(cpts)
        assert cpts[0][0] == 1000 and cpts[1][0] == 10 and cpts[2][0] == -5, cpts
        assert cpts[0][1] == 0 and cpts[1][1] == 500 and cpts[2][1] == 100, cpts
        assert abs(pre2 - 9.25) < 1e-6, pre2  # upstream pre_close, not previous close
        assert up.count(0x0FB4) == 1  # still only the fallback call for 000002

        # 5b. a contiguous but truncated (3-point) canonical day must not be
        #     served as a complete 240-point day; fall back to upstream.
        inc = request(0x0FB4, struct.pack("<IB6s", 20261217, 1, b"600000"), 0x12345678)
        _, _, incb = call(port, inc)
        prei, ipts = parse_history_orders(incb)
        assert abs(prei - 9.5) < 1e-6 and len(ipts) == 3, (prei, len(ipts))
        assert up.count(0x0FB4) == 2, up.count(0x0FB4)

        # 6. K-line TTL refresh.
        kp = struct.pack("<H6sHHHHH8s", 0, b"000001", 4, 1, 0, 3, 0, b"")
        kr = request(0x0523, kp, 0x77777777)
        _, _, kb1 = call(port, kr)
        assert len(parse_kline(kb1)) == 2 and up.count(0x0523) == 1
        time.sleep(0.6)
        _, _, kb2 = call(port, kr)
        assert len(parse_kline(kb2)) == 3 and up.count(0x0523) == 2

        # 6b. migrated generic protocol document path: Count (0x044e).
        #     JSON/snapshot storage and TTL refresh must work outside the four
        #     hand-written time-series codecs too.
        cr = request(0x044E, struct.pack("<HI", 0, 20261221), 0x33334444)
        _, _, count1 = call(port, cr)
        assert count1 == struct.pack("<H", 5001) and up.count(0x044E) == 1
        _, _, count2 = call(port, cr)
        assert count2 == count1 and up.count(0x044E) == 1
        time.sleep(0.6)
        _, _, count3 = call(port, cr)
        assert count3 == struct.pack("<H", 5002) and up.count(0x044E) == 2

        # 6c. A date-bearing generic protocol uses date_policy to become
        #     finalized history (no TTL refetch), unlike Count above.
        htr = request(0x0FB5, struct.pack("<IH6sHH", 20200102, 0, b"000002", 0, 10),
                      0x55556666)
        _, _, htb = call(port, htr)
        assert htb == struct.pack("<Hf", 0, 0.0) and up.count(0x0FB5) == 1
        time.sleep(0.6)
        _, _, htb2 = call(port, htr)
        assert htb2 == htb and up.count(0x0FB5) == 1

        # 7. control/unsupported messages pass through fresh and are never cached.
        upq = request(0x0004, b"\x00" * 8, 0x88888888)
        _, _, ub1 = call(port, upq)
        _, _, ub2 = call(port, upq)
        assert ub1 == struct.pack("<H", 101) and ub2 == struct.pack("<H", 102)
        assert up.count(0x0004) == 2

        # 8. persistence across restart; stale live must fail closed offline.
        stop_server(proc)
        con = duckdb.connect(str(state), read_only=True)
        rows = con.execute(
            "SELECT kind, trade_date, finalized, observed_ms, expires_ms "
            "FROM serve.snapshots ORDER BY kind, trade_date"
        ).fetchall()
        docs = con.execute("SELECT count(*) FROM serve.documents WHERE kind='quotation.Count'").fetchone()[0]
        con.close()
        assert docs == 1
        flags = {r[0]: (r[2], r[4] > r[3]) for r in rows}
        assert flags["tick_hist"][0] is True and flags["tick_hist"][1] is False, flags
        assert flags["hist_orders"][0] is True and flags["hist_orders"][1] is False, flags
        assert flags["tick_live"][0] is False and flags["tick_live"][1] is True, flags
        assert flags["kline"][0] is False and flags["kline"][1] is True, flags
        assert flags.get("quotation.Count") is None  # documents live in their own table
        admin = REPO / "tools" / "semantic_state_admin.py"
        subprocess.run([sys.executable, str(admin), "--state-db", str(state), "verify"],
                       check=True, capture_output=True, text=True)
        proc = start_server(str(root), str(state), None, port)
        _, _, hb3 = call(port, ht)
        assert hb3 == hb1
        _, _, cb2 = call(port, ch)
        assert cb2 == cb
        _, _, empty_live = call(port, tk)
        assert empty_live == b"", "expired live snapshot must never be served offline"

        # 9. bulk backfill compatibility: fresh proxy only, no serving state.
        state2 = tmp / "bulk.duckdb"
        port2 = free_port()
        proc2 = start_server(str(root), str(state2), up.port, port2,
                             extra=["--forward-ephemeral"])
        try:
            _, _, bulk = call(port2, tk)
            assert len(parse_tick(bulk, False)[2]) == 3
            time.sleep(0.05)
        finally:
            stop_server(proc2)
        con = duckdb.connect(str(state2), read_only=True)
        assert con.execute("SELECT count(*) FROM serve.snapshots").fetchone()[0] == 0
        con.close()

        # 10. content-based TTL tiers: live 0.2s < reference 1.0s < reference_long 2.0s.
        #     Count (0x044e) is a reference-tier document; Finance (0x0010) is reference_long.
        finance_raw, finance_body = fixture_sample(0x0010)
        up.handlers[0x0010] = lambda n: finance_body
        state3 = tmp / "ttl_tiers.duckdb"
        port3 = free_port()
        proc3 = start_server(str(root), str(state3), up.port, port3, ttl="0.2",
                             reference_ttl="1.0", reference_long_ttl="2.0")
        try:
            _, _, ref1 = call(port3, cr)
            n_ref = up.count(0x044e)
            time.sleep(0.45)
            _, _, ref2 = call(port3, cr)
            assert ref2 == ref1 and up.count(0x044e) == n_ref, \
                "reference-tier TTL must outlive the 0.2s live TTL"
            time.sleep(0.65)
            _, _, ref3 = call(port3, cr)
            assert ref3 != ref1 and up.count(0x044e) == n_ref + 1, \
                "reference-tier TTL must expire after its own 1.0s TTL"

            _, _, fin1 = call(port3, finance_raw)
            n_long = up.count(0x0010)
            time.sleep(0.5)
            _, _, fin2 = call(port3, finance_raw)
            assert fin2 == fin1 and up.count(0x0010) == n_long, \
                "reference_long TTL must outlive the 1.0s reference TTL"
            time.sleep(1.7)
            _, _, fin3 = call(port3, finance_raw)
            assert fin3 == fin1 and up.count(0x0010) == n_long + 1, \
                "reference_long TTL must expire after its own 2.0s TTL"
        finally:
            stop_server(proc3)

        # 11. memory protection: expired live state is auto-pruned, and the
        #     no-cache tier (0x124a) never writes serve.documents.
        raw124a, body124a = fixture_sample(0x124a)
        up.handlers[0x124a] = lambda n: body124a
        state4 = tmp / "prune.duckdb"
        port4 = free_port()
        proc4 = start_server(str(root), str(state4), up.port, port4, ttl="0.2",
                             extra_args=["--state-prune-interval-sec", "0.15"])
        try:
            call(port4, tk)
            call(port4, cr)
            n_nocache = up.count(0x124a)
            _, _, nc1 = call(port4, raw124a)
            _, _, nc2 = call(port4, raw124a)
            assert nc1 == body124a and nc2 == body124a
            assert up.count(0x124a) == n_nocache + 2, \
                f"0x124a no-cache must hit upstream every time (before={n_nocache}, after={up.count(0x124a)})"
            time.sleep(0.9)
        finally:
            stop_server(proc4)
        con = duckdb.connect(str(state4), read_only=True)
        assert con.execute(
            "SELECT count(*) FROM serve.snapshots WHERE finalized=FALSE"
        ).fetchone()[0] == 0, "expired live snapshots should be pruned"
        assert con.execute("SELECT count(*) FROM serve.points").fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM serve.documents").fetchone()[0] == 0
        con.close()

        # 12. Upstream scheduler: least-busy endpoint wins over round-robin.
        #     Endpoint A is blocked in its handler; the next three distinct
        #     Count requests must go B, C, then B again (not busy A).
        up_multi = [MockUpstream() for _ in range(3)]
        for m in up_multi:
            m.handlers[0x044E] = lambda n: struct.pack("<H", 5000 + n)
        entered = threading.Event()
        release = threading.Event()

        def slow_count(n):
            entered.set()
            release.wait(5)
            return struct.pack("<H", 5000 + n)

        up_multi[0].handlers[0x044E] = slow_count
        state5 = tmp / "upstream_multi.duckdb"
        port5 = free_port()
        proc5 = start_server(
            str(root), str(state5), up_multi[0].port, port5, ttl="0.4",
            extra_args=["--upstream-std", f"127.0.0.1:{up_multi[1].port}",
                        "--upstream-std", f"127.0.0.1:{up_multi[2].port}"])

        def count_req(day):
            return request(0x044E, struct.pack("<HI", 0, day), 0x33334444)

        slow_thread = None
        slow_result = []
        try:
            slow_thread = threading.Thread(
                target=lambda: slow_result.append(call(port5, count_req(20261221))))
            slow_thread.start()
            assert entered.wait(3), "slow endpoint did not receive the first request"
            _, _, _ = call(port5, count_req(20261222))
            _, _, _ = call(port5, count_req(20261223))
            _, _, _ = call(port5, count_req(20261224))
            assert [m.count(0x044E) for m in up_multi] == [1, 2, 1], \
                "expected A=1, B=2, C=1; busy A must not receive the fourth request"
            release.set()
            slow_thread.join(3)
            assert not slow_thread.is_alive() and slow_result[0][0] == 0x044E
        finally:
            release.set()
            stop_server(proc5)
            if slow_thread is not None:
                slow_thread.join(3)
            for m in up_multi:
                m.close()

        # 13. Per-endpoint pacing: two endpoints, 350ms start spacing.
        #     Third distinct request must wait for the first endpoint's pace.
        up_pace = [MockUpstream(), MockUpstream()]
        for m in up_pace:
            m.handlers[0x044E] = lambda n: struct.pack("<H", 5000 + n)
        state6 = tmp / "upstream_pace.duckdb"
        port6 = free_port()
        proc6 = start_server(
            str(root), str(state6), up_pace[0].port, port6, ttl="0.4",
            extra_args=["--upstream-std", f"127.0.0.1:{up_pace[1].port}",
                        "--upstream-min-interval-ms", "350"])
        try:
            t0 = time.perf_counter()
            for day in (20261225, 20261226, 20261227):
                call(port6, count_req(day))
            elapsed = time.perf_counter() - t0
            assert elapsed >= 0.28, \
                f"min-interval pacing was not applied (3 calls took {elapsed:.3f}s)"
            assert sum(m.count(0x044E) for m in up_pace) == 3
            assert sorted(m.count(0x044E) for m in up_pace) == [1, 2]
        finally:
            stop_server(proc6)
            for m in up_pace:
                m.close()

        # 14. Failover: a dead first endpoint must not fail the request when
        #     the second endpoint is healthy.
        good = MockUpstream()
        good.handlers[0x044E] = lambda n: struct.pack("<H", 5000 + n)
        dead_port = free_port()
        state7 = tmp / "upstream_failover.duckdb"
        port7 = free_port()
        proc7 = start_server(
            str(root), str(state7), dead_port, port7, ttl="0.4",
            extra_args=["--upstream-std", f"127.0.0.1:{good.port}"])
        try:
            _, _, fb1 = call(port7, count_req(20261228))
            assert len(fb1) == 2 and good.count(0x044E) == 1
            _, _, fb2 = call(port7, count_req(20261229))
            assert len(fb2) == 2 and good.count(0x044E) == 2
        finally:
            stop_server(proc7)
            good.close()
        print("integration tests OK")
        return 0
    finally:
        if proc is not None:
            stop_server(proc)
            if proc.returncode not in (0, 1, None):
                pass
            if proc.stdout:
                out = proc.stdout.read().decode(errors="replace")
                err = proc.stderr.read().decode(errors="replace")
                if out.strip():
                    print("server stdout:\n", out[-3000:], file=sys.stderr)
                if err.strip():
                    print("server stderr:\n", err[-3000:], file=sys.stderr)
        up.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
