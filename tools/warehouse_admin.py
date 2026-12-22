#!/usr/bin/env python3
"""Maintenance CLI for the canonical Parquet warehouse used by TDXView.

The desktop runtime is read-only; this tool is only needed for offline data
maintenance:

  python tools/warehouse_admin.py check
  python tools/warehouse_admin.py migrate-layout
  python tools/warehouse_admin.py backfill-manifest
  python tools/warehouse_admin.py compact --apply

Every mutation writes to <root>/_staging first, validates, and only then
replaces the published files.  The original upstream/socket backfill tools are
archived under ``legacy/tools`` and are not part of TDXView.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
DEFAULT_ROOT = REPO / "data" / "warehouse" / "2026_12_parquet"
FIELDS_CSV = REPO / "schema" / "warehouse_fields.csv"
TABLES_CSV = REPO / "schema" / "warehouse_tables.csv"

ACTIVE = [
    "md.bar",
    "md.intraday_minute",
    "md.intraday_minute_meta",
    "md.quote_snapshot",
    "md.quote_metric",
    "fund.company_finance",
    "fund.corporate_action",
    "ref.instrument",
    "ref.market",
    "ref.trading_day",
    "ref.trading_session",
    "ops.ingest_run",
    "ops.raw_payload",
]

# Expressions recorded in ops.schema_version.partition_by.
PARTITION_EXPR = {
    "md.bar": ["year(trade_date)"],
    "md.intraday_minute": ["trade_date"],
    "md.intraday_minute_meta": ["trade_date"],
    "md.quote_snapshot": ["trade_date"],
    "md.quote_metric": ["trade_date"],
    "fund.company_finance": [],
    "fund.corporate_action": ["ex_year"],
    "ref.instrument": ["market_key"],
    "ref.market": [],
    "ref.trading_day": [],
    "ref.trading_session": [],
    "ops.ingest_run": ["dataset"],
    "ops.raw_payload": ["parse_outcome", "source_protocol"],
}

SORT_KEYS = {
    "md.bar": ["freq", "instrument_id", "bar_time", "adjust_type"],
    "md.intraday_minute": ["instrument_id", "point_index", "source_protocol"],
    "md.intraday_minute_meta": ["instrument_id", "source_protocol"],
    "md.quote_snapshot": ["instrument_id", "quote_at", "source_protocol", "batch_id", "row_ordinal"],
    "md.quote_metric": ["instrument_id", "quote_at", "metric_code", "source_protocol", "batch_id", "row_ordinal"],
    "fund.company_finance": ["instrument_id", "updated_date_raw", "source_protocol"],
    "fund.corporate_action": ["instrument_id", "ex_date", "action_category", "source_protocol", "action_seq"],
    "ref.instrument": ["instrument_id"],
    "ref.market": ["market_key"],
    "ref.trading_day": ["trade_date", "market_key"],
    "ref.trading_session": ["session_date", "market_key", "session_set", "session_no"],
    "ops.ingest_run": ["started_at", "run_id"],
    "ops.raw_payload": ["observed_at", "raw_seq"],
}

SCHEMA_VERSION = "v1"
BASELINE_SNAPSHOT = "2026-12-20-baseline-v2"


# --------------------------------------------------------------------------- utils

def lit(value: str) -> str:
    """SQL single-quoted string literal."""
    return "'" + value.replace("'", "''") + "'"


def spath(path: Path) -> str:
    """DuckDB-friendly path (forward slashes, absolute)."""
    return str(Path(path).resolve()).replace("\\", "/")


def table_dir(root: Path, dataset: str) -> Path:
    return root / dataset.replace(".", "/")


def glob_for(root: Path, dataset: str) -> str:
    return spath(table_dir(root, dataset) / "**" / "*.parquet")


def now_utc_naive() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def describe_path(con: duckdb.DuckDBPyConnection, path: str, hive: bool) -> list[tuple[str, str, bool]]:
    """Return (column_name, column_type, nullable) for a Parquet file/glob."""
    sql = (
        "DESCRIBE SELECT * FROM read_parquet("
        + lit(path)
        + f", hive_partitioning={'true' if hive else 'false'}, union_by_name=true)"
    )
    rows = con.execute(sql).fetchall()
    return [(r[0], r[1], r[2] == "YES") for r in rows]


def load_field_meta() -> dict[str, dict[str, dict[str, str]]]:
    meta: dict[str, dict[str, dict[str, str]]] = {}
    with open(FIELDS_CSV, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            meta.setdefault(r["table"], {})[r["field"]] = {
                "unit": r.get("unit", ""),
                "description": r.get("description", ""),
            }
    return meta


def load_primary_keys() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    with open(TABLES_CSV, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            out[r["table"]] = [x.strip() for x in r["primary_key"].split(",") if x.strip()]
    out.setdefault("md.intraday_minute_meta", ["instrument_id", "trade_date", "source_protocol"])
    return out


def count_rows(con: duckdb.DuckDBPyConnection, glob: str) -> int:
    return con.execute(
        f"SELECT count(*) FROM read_parquet({lit(glob)}, hive_partitioning=true, union_by_name=true)"
    ).fetchone()[0]


def dup_groups(con: duckdb.DuckDBPyConnection, glob: str, cols: list[str]) -> int:
    if not cols:
        return 0
    collist = ", ".join(cols)
    return con.execute(
        "SELECT count(*) FROM ("
        f"SELECT {collist}, count(*) AS _c FROM read_parquet({lit(glob)}, "
        "hive_partitioning=true, union_by_name=true) GROUP BY ALL HAVING _c > 1)"
    ).fetchone()[0]


def files_for(root: Path, dataset: str) -> list[Path]:
    d = table_dir(root, dataset)
    return sorted(d.rglob("*.parquet")) if d.exists() else []


def with_retry_replace(src: Path, dst: Path) -> None:
    """os.replace with one retry for transient Windows sharing violations."""
    try:
        os.replace(src, dst)
    except PermissionError:
        import time

        time.sleep(0.5)
        os.replace(src, dst)


# --------------------------------------------------------------------------- check

def cmd_check(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    con = duckdb.connect()
    pk = load_primary_keys()
    issues = 0
    print(f"warehouse: {root}")
    for dataset in ACTIVE:
        files = files_for(root, dataset)
        if not files:
            print(f"[FAIL] {dataset:24s} no parquet files")
            issues += 1
            continue
        try:
            glob = glob_for(root, dataset)
            n = count_rows(con, glob)
            dup = dup_groups(con, glob, pk.get(dataset, []))
            actual = describe_path(con, glob, hive=True)
            contract = describe_path(con, spath(root / "_schema" / f"{dataset}.parquet"), hive=False)
            a = {name: typ for name, typ, _ in actual}
            c = {name: typ for name, typ, _ in contract}
            diff = []
            if a != c:
                diff.append(f"missing={sorted(set(c) - set(a))}")
                diff.append(f"extra={sorted(set(a) - set(c))}")
                dm = sorted(k for k in set(a) & set(c) if a[k] != c[k])
                if dm:
                    diff.append("type=" + str([(k, c[k], a[k]) for k in dm]))
            bad = bool(diff) or dup != 0
            issues += int(bad)
            print(
                f"[{'FAIL' if bad else 'OK':4s}] {dataset:24s} files={len(files):3d} "
                f"rows={n:>10d} cols={len(actual):2d} dup={dup}"
                + (" " + "; ".join(diff) if diff else "")
            )
        except Exception as exc:  # noqa: BLE001 - a check command must continue
            issues += 1
            print(f"[FAIL] {dataset:24s} {type(exc).__name__}: {exc}")

    # Optional manifest consistency check (after backfill-manifest).
    mf_glob = glob_for(root, "ops.dataset_manifest")
    if (root / "ops" / "dataset_manifest").exists() and files_for(root, "ops.dataset_manifest"):
        try:
            mf = con.execute(
                f"SELECT count(*) AS files, coalesce(sum(row_count),0) AS rows FROM "
                f"read_parquet({lit(mf_glob)}, hive_partitioning=true, union_by_name=true)"
            ).fetchone()
            disk_files = sum(len(files_for(root, d)) for d in ACTIVE)
            disk_rows = sum(count_rows(con, glob_for(root, d)) for d in ACTIVE)
            ok = mf[0] == disk_files and mf[1] == disk_rows
            issues += int(not ok)
            print(
                f"[{'OK' if ok else 'FAIL':4s}] dataset_manifest files={mf[0]} rows={mf[1]} "
                f"(disk files={disk_files} rows={disk_rows})"
            )
        except Exception as exc:  # noqa: BLE001
            issues += 1
            print(f"[FAIL] dataset_manifest {type(exc).__name__}: {exc}")

    print(f"CHECK {'OK' if issues == 0 else 'FAILED'}: {issues} issue(s)")
    return 0 if issues == 0 else 1


# ---------------------------------------------------------------------- migrations

def _new_backup_dir(root: Path, tag: str) -> Path:
    """Reserve a backup path lazily; callers mkdir parents only when they write."""
    return root.parent / (f"_migration_backup_{tag}_" + datetime.now().strftime("%Y%m%d_%H%M%S"))


def _migrate_bar_year(con: duckdb.DuckDBPyConnection, root: Path, backup: Path) -> bool:
    """md.bar: trade_date=YYYY-MM-DD/ shards -> year=YYYY/ shards (+ derived year)."""
    bar = root / "md" / "bar"
    day_parts = sorted(p for p in bar.glob("trade_date=*") if p.is_dir())
    if not day_parts:
        if list(bar.glob("year=*")):
            print("md.bar: already year-partitioned, skip")
            return False
        raise RuntimeError("md.bar has neither trade_date=* nor year=* partitions")
    old_glob = glob_for(root, "md.bar")
    old_n = count_rows(con, old_glob)
    old_dup = dup_groups(con, old_glob, load_primary_keys()["md.bar"])
    if old_dup != 0:
        raise RuntimeError(f"md.bar has {old_dup} duplicate primary-key groups before migration")
    print(f"md.bar: before rows={old_n} files={len(files_for(root, 'md.bar'))}")

    staging = root / "_staging"
    staging.mkdir(exist_ok=True)
    new_dir = Path(tempfile.mkdtemp(dir=staging, prefix="migrate_mdbar_"))
    years = [
        r[0]
        for r in con.execute(
            f"SELECT DISTINCT CAST(year(trade_date) AS INTEGER) FROM "
            f"read_parquet({lit(old_glob)}, hive_partitioning=true, union_by_name=true) ORDER BY 1"
        ).fetchall()
    ]
    try:
        for y in years:
            target = new_dir / f"year={y}" / "data_0.parquet"
            target.parent.mkdir(parents=True, exist_ok=True)
            con.execute(
                f"COPY (SELECT * FROM read_parquet({lit(old_glob)}, hive_partitioning=true, "
                f"union_by_name=true) WHERE year(trade_date) = {int(y)} "
                f"ORDER BY freq, instrument_id, bar_time, adjust_type) "
                f"TO {lit(spath(target))} (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)"
            )
        new_glob = spath(new_dir / "**" / "*.parquet")
        new_n = count_rows(con, new_glob)
        new_dup = dup_groups(con, new_glob, load_primary_keys()["md.bar"])
        new_cols = {n for n, _, _ in describe_path(con, new_glob, hive=True)}
        old_cols = {n for n, _, _ in describe_path(con, old_glob, hive=True)}
        if new_n != old_n or new_dup != 0 or new_cols != old_cols | {"year"}:
            raise RuntimeError(
                f"md.bar migration validation failed: rows {new_n}/{old_n}, dup {new_dup}, "
                f"cols extra={sorted(new_cols - old_cols)}, missing={sorted(old_cols - new_cols)}"
            )
        print(f"md.bar: staged rows={new_n}, years={years}, cols={len(new_cols)} (year added)")

        # Keep the old directory as the rollback copy, outside the warehouse root.
        old_backup = backup / "md" / "bar"
        old_backup.parent.mkdir(parents=True, exist_ok=True)
        os.replace(bar, old_backup)
        os.replace(new_dir, bar)

        # Extend the schema contract and the typed 0-row _schema file.
        schema_p = root / "_schema" / "md.bar.parquet"
        schema_bak = backup / "_schema" / "md.bar.parquet"
        schema_bak.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(schema_p, schema_bak)
        tmp_schema = staging / f"md.bar.schema.{uuid.uuid4().hex}.parquet.tmp"
        con.execute(
            f"COPY (SELECT *, CAST(NULL AS BIGINT) AS year FROM read_parquet({lit(spath(schema_p))}) "
            f"WHERE 1=0) TO {lit(spath(tmp_schema))} (FORMAT parquet, COMPRESSION zstd)"
        )
        with_retry_replace(tmp_schema, schema_p)
        print(f"md.bar: migrated -> {bar} (backup: {old_backup})")
        return True
    except Exception:
        if new_dir.exists():
            shutil.rmtree(new_dir, ignore_errors=True)
        raise


def _migrate_ref_snapshot(con: duckdb.DuckDBPyConnection, root: Path, backup: Path, dataset: str) -> bool:
    """Collapse a tiny daily-partitioned reference table into one snapshot file."""
    d = table_dir(root, dataset)
    day_parts = sorted(p for p in d.iterdir() if p.is_dir()) if d.exists() else []
    if not day_parts:
        print(f"{dataset}: already unpartitioned, skip")
        return False
    glob = glob_for(root, dataset)
    old_n = count_rows(con, glob)
    pk = load_primary_keys()[dataset]
    old_dup = dup_groups(con, glob, pk)
    if old_dup != 0:
        raise RuntimeError(f"{dataset} has {old_dup} duplicate primary-key groups before migration")

    staging = root / "_staging"
    staging.mkdir(exist_ok=True)
    tmp = staging / f"{dataset.replace('.', '_')}.{uuid.uuid4().hex}.parquet.tmp"
    sort_sql = ", ".join(SORT_KEYS[dataset])
    con.execute(
        f"COPY (SELECT * FROM read_parquet({lit(glob)}, hive_partitioning=true, union_by_name=true) "
        f"ORDER BY {sort_sql}) TO {lit(spath(tmp))} "
        f"(FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)"
    )
    new_n = con.execute(f"SELECT count(*) FROM read_parquet({lit(spath(tmp))})").fetchone()[0]
    old_cols = describe_path(con, glob, hive=True)
    new_cols = describe_path(con, spath(tmp), hive=False)
    if new_n != old_n or {c[0] for c in old_cols} != {c[0] for c in new_cols}:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            f"{dataset} snapshot migration validation failed: rows {new_n}/{old_n}, "
            f"cols old={len(old_cols)} new={len(new_cols)}"
        )
    old_backup = backup / dataset.replace(".", "/")
    old_backup.parent.mkdir(parents=True, exist_ok=True)
    os.replace(d, old_backup)
    d.mkdir(parents=True, exist_ok=True)
    os.replace(tmp, d / "data_0.parquet")
    print(f"{dataset}: collapsed {len(day_parts)} partitions -> 1 file, rows={new_n} (backup: {old_backup})")
    return True


def _sync_contract_types(con: duckdb.DuckDBPyConnection, root: Path, backup: Path) -> bool:
    """Make _schema type declarations match what read_parquet(..., hive) really returns.

    Known pre-existing drift: fund.corporate_action.ex_year is declared INTEGER
    but the exported Parquet column (and therefore Hive read-back) is BIGINT.
    Only same-column-set type changes are auto-synced; missing/extra columns are
    reported and left alone (they need an explicit migration).
    """
    changed = False
    for dataset in ACTIVE:
        actual = describe_path(con, glob_for(root, dataset), hive=True)
        schema_p = root / "_schema" / f"{dataset}.parquet"
        contract = describe_path(con, spath(schema_p), hive=False)
        a = {name: typ for name, typ, _ in actual}
        c = {name: typ for name, typ, _ in contract}
        if a == c:
            continue
        if set(a) != set(c):
            print(f"schema: {dataset} has column-set drift: missing={sorted(set(c) - set(a))} extra={sorted(set(a) - set(c))}")
            continue
        backup_schema = backup / "_schema" / f"{dataset}.parquet"
        backup_schema.parent.mkdir(parents=True, exist_ok=True)
        if not backup_schema.exists():
            shutil.copy2(schema_p, backup_schema)
        exprs = []
        for name, typ, _nullable in contract:
            if a[name] != typ:
                exprs.append(f'CAST("{name}" AS {a[name]}) AS "{name}"')
            else:
                exprs.append(f'"{name}"')
        tmp = root / "_staging" / f"{dataset.replace('.', '_')}.schema.{uuid.uuid4().hex}.parquet.tmp"
        con.execute(
            f"COPY (SELECT {', '.join(exprs)} FROM read_parquet({lit(spath(schema_p))}) WHERE 1=0) "
            f"TO {lit(spath(tmp))} (FORMAT parquet, COMPRESSION zstd)"
        )
        with_retry_replace(tmp, schema_p)
        fixes = [(k, c[k], a[k]) for k in a if a[k] != c[k]]
        print(f"schema: {dataset} contract types synced: {fixes}")
        changed = True
    return changed


def cmd_migrate_layout(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    con = duckdb.connect()
    backup = Path(args.backup).resolve() if args.backup else _new_backup_dir(root, "v2")
    print(f"backup dir (created only if a migration writes): {backup}")
    changed = False
    changed |= _migrate_bar_year(con, root, backup)
    changed |= _migrate_ref_snapshot(con, root, backup, "ref.trading_day")
    changed |= _migrate_ref_snapshot(con, root, backup, "ref.trading_session")
    changed |= _sync_contract_types(con, root, backup)
    print("migrate-layout:", "done" if changed else "nothing to do")
    return 0


# ------------------------------------------------------------------- minute v3 slim

def cmd_slim_minute(args: argparse.Namespace) -> int:
    """Storage v3: physical md.intraday_minute loses extra/volume_shares.

    - volume_shares is exactly volume * volume_multiplier -> recomputed by the view.
    - extra's only per-row varying value avg_increment_raw is exactly
      round((avg_price - lag(avg_price)) * 10000) for point_index > 0; point 0
      is kept in md.intraday_minute_meta.first_avg_increment_raw.
      The remaining extra fields are constant per instrument/trade_date:
      raw_id, run_id, batch_id, minute_template, volume_raw_unit -> meta.
    - Re-write with ZSTD level 19 (much smaller for this very repetitive table).
    """
    root = Path(args.root).resolve()
    con = duckdb.connect()
    src = table_dir(root, "md.intraday_minute")
    meta_dst = table_dir(root, "md.intraday_minute_meta")
    old_glob = glob_for(root, "md.intraday_minute")
    old_cols = describe_path(con, old_glob, hive=True)
    old_names = {n for n, _, _ in old_cols}
    if "extra" not in old_names and "volume_shares" not in old_names:
        print("md.intraday_minute: already slim (v3), skip")
        return 0
    if "extra" not in old_names or "volume_shares" not in old_names:
        raise RuntimeError("md.intraday_minute is in an unexpected partial v3 state")

    n_old = count_rows(con, old_glob)
    print(f"md.intraday_minute: before rows={n_old} files={len(files_for(root, 'md.intraday_minute'))}")
    bad_vol = con.execute(
        f"SELECT count(*) FROM read_parquet({lit(old_glob)}, hive_partitioning=true) "
        "WHERE volume_shares IS DISTINCT FROM volume * volume_multiplier"
    ).fetchone()[0]
    bad_incr, bad_sri = con.execute(
        "WITH x AS ("
        "  SELECT point_index, avg_price, extra, "
        "    TRY_CAST(json_extract_string(extra, '$.avg_increment_raw') AS BIGINT) AS incr, "
        "    lag(avg_price) OVER (PARTITION BY instrument_id, trade_date ORDER BY point_index) AS prev, "
        "    json_extract_string(extra, '$.source_row_index') AS sri "
        f"  FROM read_parquet({lit(old_glob)}, hive_partitioning=true)"
        ") SELECT "
        "  count(*) FILTER (WHERE point_index > 0 AND incr IS DISTINCT FROM "
        "      CAST(round((avg_price - prev) * 10000) AS BIGINT)), "
        "  count(*) FILTER (WHERE point_index > 0 AND TRY_CAST(sri AS INTEGER) IS DISTINCT FROM point_index) "
        "FROM x"
    ).fetchone()
    if bad_vol or bad_incr or bad_sri:
        raise RuntimeError(
            f"minute v3 invariants violated: volume={bad_vol}, avg_increment={bad_incr}, source_row_index={bad_sri}"
        )
    pairs = con.execute(
        "SELECT count(*) FROM (SELECT 1 FROM read_parquet("
        f"{lit(old_glob)}, hive_partitioning=true) GROUP BY instrument_id, trade_date)"
    ).fetchone()[0]
    print(f"md.intraday_minute: invariants OK (volume_shares, avg_increment formula, point pair count={pairs})")

    staging = root / "_staging"
    staging.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=staging, prefix="minute_v3_"))
    main_new = work / "main"
    meta_new = work / "meta"
    dates = [
        r[0] for r in con.execute(
            f"SELECT DISTINCT CAST(trade_date AS VARCHAR) FROM read_parquet({lit(old_glob)}, hive_partitioning=true) ORDER BY 1"
        ).fetchall()
    ]
    try:
        for d in dates:
            day_src = src / f"trade_date={d}" / "data_0.parquet"
            out_main = main_new / f"trade_date={d}" / "data_0.parquet"
            out_meta = meta_new / f"trade_date={d}" / "data_0.parquet"
            out_main.parent.mkdir(parents=True, exist_ok=True)
            out_meta.parent.mkdir(parents=True, exist_ok=True)
            con.execute(
                f"COPY (SELECT * EXCLUDE (extra, volume_shares) FROM "
                f"read_parquet({lit(spath(day_src))}, hive_partitioning=true) "
                f"ORDER BY instrument_id, point_index, source_protocol) TO {lit(spath(out_main))} "
                "(FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 19, ROW_GROUP_SIZE 122880)"
            )
            con.execute(
                f"COPY (SELECT instrument_id, market_key, trade_date, source_protocol, "
                "  any_value(json_extract_string(extra, '$._raw_id')) AS raw_id, "
                "  any_value(json_extract_string(extra, '$._run_id')) AS run_id, "
                "  any_value(json_extract_string(extra, '$._batch_id')) AS batch_id, "
                "  any_value(json_extract_string(extra, '$.minute_template')) AS minute_template, "
                "  any_value(json_extract_string(extra, '$.volume_raw_unit')) AS volume_raw_unit, "
                "  max(CASE WHEN point_index = 0 THEN "
                "      CAST(json_extract(extra, '$.avg_increment_raw') AS BIGINT) END) AS first_avg_increment_raw "
                f" FROM read_parquet({lit(spath(day_src))}, hive_partitioning=true) "
                "GROUP BY instrument_id, market_key, trade_date, source_protocol "
                f"ORDER BY instrument_id, source_protocol) TO {lit(spath(out_meta))} "
                "(FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 19, ROW_GROUP_SIZE 122880)"
            )
            print(f"  {d}: main + meta written")

        new_main_glob = spath(main_new / "**" / "*.parquet")
        new_meta_glob = spath(meta_new / "**" / "*.parquet")
        n_new = count_rows(con, new_main_glob)
        n_meta = count_rows(con, new_meta_glob)
        new_cols = describe_path(con, new_main_glob, hive=True)
        new_names = {n for n, _, _ in new_cols}
        expect = old_names - {"extra", "volume_shares"}
        if n_new != n_old or new_names != expect:
            raise RuntimeError(
                f"minute v3 validation failed: rows {n_new}/{n_old}, cols extra={sorted(new_names - expect)}, "
                f"missing={sorted(expect - new_names)}"
            )
        if n_meta != pairs:
            raise RuntimeError(f"minute meta rows mismatch: {n_meta} != {pairs}")
        if dup_groups(con, new_main_glob, load_primary_keys()["md.intraday_minute"]) != 0:
            raise RuntimeError("minute v3 has duplicate primary keys")
        if dup_groups(con, new_meta_glob, ["instrument_id", "trade_date", "source_protocol"]) != 0:
            raise RuntimeError("minute meta has duplicate primary keys")
        agg = "SELECT count(*), sum(volume), sum(amount), sum(last_price), sum(avg_price) FROM read_parquet({}, hive_partitioning=true)"
        old_agg = con.execute(agg.format(lit(old_glob))).fetchone()
        new_agg = con.execute(agg.format(lit(new_main_glob))).fetchone()
        if old_agg != new_agg:
            raise RuntimeError(f"minute v3 aggregate mismatch: {old_agg} != {new_agg}")
        print(f"md.intraday_minute: staged rows={n_new}, cols={len(new_cols)}, meta_rows={n_meta}, "
              f"aggregates equal; size={sum(f.stat().st_size for f in main_new.rglob('*.parquet')) / 1e6:.1f}MB "
              f"+ meta {sum(f.stat().st_size for f in meta_new.rglob('*.parquet')) / 1e6:.1f}MB")

        # Typed 0-row schemas for the new physical columns + auxiliary meta.
        schema_main = root / "_schema" / "md.intraday_minute.parquet"
        schema_meta = root / "_schema" / "md.intraday_minute_meta.parquet"
        tmp_smain = work / "schema.main.tmp"
        tmp_smeta = work / "schema.meta.tmp"
        con.execute(
            f"COPY (SELECT * FROM read_parquet({lit(new_main_glob)}, hive_partitioning=true) WHERE 1=0) "
            f"TO {lit(spath(tmp_smain))} (FORMAT parquet, COMPRESSION zstd)"
        )
        con.execute(
            f"COPY (SELECT * FROM read_parquet({lit(new_meta_glob)}, hive_partitioning=true) WHERE 1=0) "
            f"TO {lit(spath(tmp_smeta))} (FORMAT parquet, COMPRESSION zstd)"
        )

        backup = Path(args.backup).resolve() if args.backup else _new_backup_dir(root, "minute_v3")
        old_backup = backup / "md" / "intraday_minute"
        old_backup.parent.mkdir(parents=True, exist_ok=True)
        (backup / "_schema").mkdir(parents=True, exist_ok=True)
        shutil.copy2(schema_main, backup / "_schema" / "md.intraday_minute.parquet")
        if meta_dst.exists():
            raise RuntimeError(f"meta destination already exists: {meta_dst}")
        os.replace(src, old_backup)
        os.replace(main_new, src)
        os.replace(meta_new, meta_dst)
        with_retry_replace(tmp_smain, schema_main)
        with_retry_replace(tmp_smeta, schema_meta)
        print(f"md.intraday_minute: v3 slim applied (backup: {old_backup})")
        print("md.intraday_minute_meta: new auxiliary dataset created")
        print("now run: backfill-manifest --force --snapshot 2026-12-20-baseline-v3 ; then check")
        return 0
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise


# ------------------------------------------------------------------- manifest backfill

def _write_dict_rows(
    con: duckdb.DuckDBPyConnection,
    root: Path,
    table: str,
    rows: list[dict],
    target_name: str,
    force: bool,
) -> Path:
    """Insert dict rows into a temp table typed by _schema/<table>.parquet, then publish."""
    schema_p = root / "_schema" / f"{table}.parquet"
    cols = [r[0] for r in con.execute(
        f"DESCRIBE SELECT * FROM read_parquet({lit(spath(schema_p))})"
    ).fetchall()]
    target = table_dir(root, table) / target_name
    if target.parent.exists():
        old = list(target.parent.glob("*.parquet"))
        if old and not force:
            raise RuntimeError(f"{target.parent} already has {len(old)} parquet file(s); use --force to rebuild")
    con.execute("DROP TABLE IF EXISTS _stage_rows")
    con.execute(
        f"CREATE TEMP TABLE _stage_rows AS SELECT * FROM read_parquet({lit(spath(schema_p))}) WHERE 1=0"
    )
    values = [[r.get(c) for c in cols] for r in rows]
    con.executemany(
        f"INSERT INTO _stage_rows VALUES ({','.join(['?'] * len(cols))})", values
    )
    got = con.execute("SELECT count(*) FROM _stage_rows").fetchone()[0]
    if got != len(rows):
        raise RuntimeError(f"{table}: inserted {got}, expected {len(rows)}")
    staging = root / "_staging"
    staging.mkdir(exist_ok=True)
    tmp = staging / f"{table.replace('.', '_')}.{uuid.uuid4().hex}.parquet.tmp"
    con.execute(
        f"COPY (SELECT * FROM _stage_rows) TO {lit(spath(tmp))} "
        f"(FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    if force:
        for old in target.parent.glob("*.parquet"):
            old.unlink()
    with_retry_replace(tmp, target)
    print(f"{table}: wrote {got} rows -> {target}")
    return target


def cmd_backfill_manifest(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    con = duckdb.connect()
    force = bool(args.force)
    snapshot = args.snapshot or BASELINE_SNAPSHOT
    committed = now_utc_naive()

    mf_rows: list[dict] = []
    for dataset in ACTIVE:
        for f in files_for(root, dataset):
            rel = f.relative_to(root).as_posix()
            parts = [p for p in f.relative_to(root).parts[:-1] if "=" in p]
            pv: dict[str, str] = {}
            for p in parts:
                k, _, v = p.partition("=")
                pv[k] = v
            nrows = con.execute(
                f"SELECT coalesce(sum(num_rows), 0) FROM parquet_file_metadata({lit(spath(f))})"
            ).fetchone()[0]
            single = len(pv) == 1
            mf_rows.append(
                {
                    "manifest_id": f"{dataset}:{snapshot}:{hashlib.sha1(rel.encode()).hexdigest()[:12]}",
                    "dataset": dataset,
                    "snapshot_id": snapshot,
                    "partition_key": next(iter(pv)) if single else None,
                    "partition_value": next(iter(pv.values())) if single else None,
                    "partition_values": json.dumps(pv, ensure_ascii=False) if pv else None,
                    "file_path": rel,
                    "file_format": "parquet",
                    "row_count": int(nrows),
                    "byte_size": f.stat().st_size,
                    "content_sha256": sha256_file(f),
                    "schema_version": SCHEMA_VERSION,
                    "run_id": None,
                    "committed_at": committed,
                    "is_current": True,
                    "producer": "warehouse_admin.backfill_manifest",
                    "notes": "storage v2 baseline snapshot (after layout migration)",
                    "extra": "{}",
                }
            )
    if args.limit:
        mf_rows = mf_rows[: args.limit]
    print(f"dataset_manifest: {len(mf_rows)} files, {sum(r['row_count'] for r in mf_rows)} rows")
    _write_dict_rows(con, root, "ops.dataset_manifest", mf_rows, "data_0.parquet", force)

    # schema_version: one v1 row for each active dataset.
    meta = load_field_meta()
    sv_rows: list[dict] = []
    for dataset in ACTIVE:
        cols = describe_path(con, spath(root / "_schema" / f"{dataset}.parquet"), hive=False)
        cj = []
        ddl_parts = []
        for name, typ, nullable in cols:
            m = meta.get(dataset, {}).get(name, {})
            desc = m.get("description", "")
            if name == "year" and dataset == "md.bar":
                desc = "derived Hive partition column: year(trade_date); added by storage v2"
            cj.append(
                {
                    "name": name,
                    "type": typ,
                    "nullable": bool(nullable),
                    "unit": m.get("unit", ""),
                    "description": desc,
                }
            )
            ddl_parts.append(f'  "{name}" {typ}' + ("" if nullable else " NOT NULL"))
        ddl = f'CREATE TABLE "{dataset}" (\n' + ",\n".join(ddl_parts) + "\n);\n"
        sv_rows.append(
            {
                "table_name": dataset,
                "schema_version": SCHEMA_VERSION,
                "columns": json.dumps(cj, ensure_ascii=False),
                "ddl_sha256": hashlib.sha256(ddl.encode("utf-8")).hexdigest(),
                "partition_by": PARTITION_EXPR[dataset],
                "sort_by": SORT_KEYS[dataset],
                "effective_at": committed,
                "retired_at": None,
                "is_current": True,
                "compatible_from": [],
                "run_id": None,
                "description": "storage baseline; see doc/data_flow.md",
                "notes": "partition_by/sort_by initial contract",
                "extra": "{}",
            }
        )
    _write_dict_rows(con, root, "ops.schema_version", sv_rows, "data_0.parquet", force)
    print("backfill-manifest: done")
    return 0


# --------------------------------------------------------------------------- compact

def _compact_dataset_files(
    con: duckdb.DuckDBPyConnection,
    root: Path,
    dataset: str,
    files: list[Path],
    new_name: str,
) -> int:
    """Merge a leaf partition's files, validate, and swap.  Returns rows count."""
    if not files:
        return 0
    leaf = files[0].parent
    if any(f.parent != leaf for f in files):
        raise RuntimeError("compact: files must share one leaf partition")
    old_n = con.execute(
        f"SELECT count(*) FROM read_parquet({lit(spath(leaf / '*.parquet'))}, "
        "hive_partitioning=true, union_by_name=true)"
    ).fetchone()[0]
    old_names = {n for n, _, _ in describe_path(con, spath(leaf / "*.parquet"), hive=True)}
    con.execute("DROP TABLE IF EXISTS _compact_check")
    con.execute(
        f"CREATE TEMP TABLE _compact_check AS SELECT count(*) c FROM read_parquet("
        f"{lit(spath(leaf / '*.parquet'))}, hive_partitioning=true, union_by_name=true)"
    )
    staging = root / "_staging"
    staging.mkdir(exist_ok=True)
    tmp = staging / f"{dataset.replace('.', '_')}.compact.{uuid.uuid4().hex}.parquet.tmp"
    sort_sql = ", ".join(SORT_KEYS.get(dataset, []))
    order = f" ORDER BY {sort_sql}" if sort_sql else ""
    con.execute(
        f"COPY (SELECT * FROM read_parquet({lit(spath(leaf / '*.parquet'))}, "
        f"hive_partitioning=true, union_by_name=true){order}) TO {lit(spath(tmp))} "
        f"(FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)"
    )
    new_n = con.execute(f"SELECT count(*) FROM read_parquet({lit(spath(tmp))})").fetchone()[0]
    new_names = {n for n, _, _ in describe_path(con, spath(tmp), hive=False)}
    if new_n != old_n or new_names != old_names:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            f"compact {leaf}: validation failed rows {new_n}/{old_n}, "
            f"missing cols={sorted(old_names - new_names)}, extra={sorted(new_names - old_names)}"
        )
    # Move old files to staging backup, install the merged file, then delete backup.
    backup = staging / ("compact_old_" + uuid.uuid4().hex)
    backup.mkdir()
    for f in files:
        os.replace(f, backup / f.name)
    try:
        os.replace(tmp, leaf / new_name)
    except Exception:
        for f in backup.iterdir():
            os.replace(f, leaf / f.name)
        shutil.rmtree(backup, ignore_errors=True)
        raise
    shutil.rmtree(backup, ignore_errors=True)
    print(f"compact: {leaf.relative_to(root)}: {len(files)} files -> {new_name}, rows={new_n}")
    return new_n


def cmd_compact(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    con = duckdb.connect()
    apply = bool(args.apply)
    min_files = args.min_files
    min_avg_mb = args.min_avg_mb
    fwd_threshold = args.fwd_threshold
    candidates: list[tuple[str, list[Path], str]] = []

    for dataset in ACTIVE:
        d = table_dir(root, dataset)
        if not d.exists():
            continue
        leaves = sorted({f.parent for f in d.rglob("*.parquet")})
        for leaf in leaves:
            files = sorted(leaf.glob("*.parquet"))
            if dataset == "ops.raw_payload":
                fwd = [f for f in files if f.name.startswith("fwd_")]
                if len(fwd) < fwd_threshold:
                    continue
                # Merge the whole leaf (fwd shards + existing data/compact files).
                new_name = "compact_" + datetime.now().strftime("%Y-%m") + ".parquet"
                candidates.append((dataset, files, new_name))
            else:
                if len(files) < 2:
                    continue
                avg_mb = sum(f.stat().st_size for f in files) / len(files) / (1024 * 1024)
                if len(files) >= min_files or avg_mb < min_avg_mb:
                    new_name = "compact_" + datetime.now().strftime("%Y%m%d%H%M%S") + ".parquet"
                    candidates.append((dataset, files, new_name))

    if not candidates:
        print("compact: nothing to do")
        return 0
    for dataset, files, new_name in candidates:
        print(
            f"compact candidate: {files[0].parent.relative_to(root).as_posix()} "
            f"files={len(files)} -> {new_name}"
        )
        if apply:
            _compact_dataset_files(con, root, dataset, files, new_name)
    if not apply:
        print("compact: dry-run only; pass --apply to write")
    return 0


# --------------------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=str(DEFAULT_ROOT), help="warehouse root")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="row counts, duplicate keys, schema vs _schema").set_defaults(func=cmd_check)
    m = sub.add_parser("migrate-layout", help="md.bar -> year partition; collapse tiny ref snapshots")
    m.add_argument("--backup", default=None)
    m.set_defaults(func=cmd_migrate_layout)
    sm = sub.add_parser("slim-minute", help="storage v3: derive volume_shares/avg_increment; zstd19 minute")
    sm.add_argument("--backup", default=None)
    sm.set_defaults(func=cmd_slim_minute)
    b = sub.add_parser("backfill-manifest", help="write ops.dataset_manifest + ops.schema_version baseline")
    b.add_argument("--force", action="store_true")
    b.add_argument("--snapshot", default=None)
    b.add_argument("--limit", type=int, default=0, help=argparse.SUPPRESS)
    b.set_defaults(func=cmd_backfill_manifest)
    c = sub.add_parser("compact", help="dry-run by default; --apply merges small partition files")
    c.add_argument("--apply", action="store_true")
    c.add_argument("--min-files", type=int, default=16)
    c.add_argument("--min-avg-mb", type=float, default=16.0)
    c.add_argument("--fwd-threshold", type=int, default=32)
    c.set_defaults(func=cmd_compact)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
