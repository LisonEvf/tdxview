#!/usr/bin/env python3
"""Validate and swap the staged 3-year md.intraday_minute / meta / bar datasets.

Usage:
    python tools/finalize_backfill_3y.py            # validate only (dry-run)
    python tools/finalize_backfill_3y.py --apply    # backup old + swap staged -> live
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
ROOT = REPO / "data" / "warehouse" / "2026_12_parquet"
BUILD = REPO / "data" / "warehouse" / "_backfill_3y_build"
NAMES = ["md/intraday_minute", "md/intraday_minute_meta", "md/bar"]


def file_stats(path: Path):
    con = duckdb.connect()
    files = sorted(path.rglob("*.parquet"))
    if not files:
        return {"files": 0, "bytes": 0, "rows": 0}
    g = (path / "**" / "*.parquet").as_posix()
    rows = con.execute(
        f"SELECT coalesce(sum(num_rows), 0) FROM parquet_file_metadata('{g}')"
    ).fetchone()[0]
    return {"files": len(files), "bytes": sum(f.stat().st_size for f in files), "rows": int(rows)}


def validate():
    dates = json.loads((BUILD / "dates.json").read_text(encoding="utf-8"))
    assert len(dates) == 725 and dates == sorted(dates) and len(set(dates)) == 725
    progress = [
        json.loads(line)
        for line in (BUILD / "progress_minute.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    pdates = [r["date"] for r in progress]
    assert len(pdates) == 725 and len(set(pdates)) == 725, (len(pdates), len(set(pdates)))
    assert set(pdates) == set(dates), "progress dates differ from dates.json"
    progress_rows = sum(r["rows"] for r in progress)

    minute_info = file_stats(BUILD / "md" / "intraday_minute")
    meta_info = file_stats(BUILD / "md" / "intraday_minute_meta")
    bar_info = file_stats(BUILD / "md" / "bar")
    print("staging minute :", minute_info)
    print("staging meta   :", meta_info)
    print("staging bar    :", bar_info)
    print("progress rows  :", progress_rows)
    assert minute_info["files"] == 725 and meta_info["files"] == 725
    assert minute_info["rows"] == progress_rows
    assert meta_info["rows"] == sum(r["stocks_nonempty"] for r in progress)
    assert bar_info["files"] == 4, bar_info
    nonstd = [r["date"] for r in progress if any(int(k) not in (0, 240) for k in r["count_hist"])]
    print("non-240 counts :", len(nonstd), nonstd[:5])
    years = {}
    for p in (BUILD / "md" / "bar").glob("year=*/data_0.parquet"):
        y = p.parent.name.split("=")[1]
        years[y] = file_stats(p.parent)["rows"]
    print("bar rows/year  :", years)
    assert set(years) == {"2023", "2024", "2025", "2026"}
    print("VALIDATE OK")
    return minute_info, meta_info, bar_info


def apply():
    validate()
    backup = ROOT.parent / "_backup_3y_pre_20261221"
    if backup.exists():
        raise SystemExit(f"backup already exists: {backup} (refusing to overwrite)")
    (backup / "md").mkdir(parents=True, exist_ok=True)
    moved = []
    try:
        for name in NAMES:
            src = ROOT / name
            dst = backup / name
            if not src.exists():
                raise SystemExit(f"missing live dir: {src}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            moved.append((dst, src))
        for name in NAMES:
            src = BUILD / name
            dst = ROOT / name
            if not src.exists():
                raise SystemExit(f"missing staged dir: {src}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
        print("SWAP OK ->", ROOT)
        print("old backup ->", backup)
    except Exception:
        # best-effort rollback of anything already moved
        for dst, src in moved:
            try:
                if src.exists():
                    shutil.rmtree(src)
                shutil.move(str(dst), str(src))
            except Exception:
                pass
        raise


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    if args.apply:
        apply()
    else:
        validate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
