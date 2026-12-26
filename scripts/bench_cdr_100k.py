"""100,000-row CDR deterministic parse & PostgreSQL COPY benchmark (NFR-PERF).

Measures wall-clock time, throughput (rows/sec), and peak Python memory (tracemalloc),
then cleans up its temporary synthetic case & file.
"""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
import tempfile
import time
import tracemalloc
import uuid
from datetime import datetime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select

from app.auth.security import hash_password
from app.db.init_db import init_database
from app.db.models import Case, CaseFile, User
from app.db.session import SessionLocal, engine
from app.parsers.cdr_parser import parse_cdr_file


def _generate_100k_cdr(path: Path, num_rows: int) -> None:
    base = datetime(2026, 11, 1, 0, 0, 0)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("Operator: Airtel Tamil Nadu (Synthetic Benchmark)\n")
        fh.write("Circle: Tamil Nadu\n\n")
        writer = csv.writer(fh)
        writer.writerow([
            "Calling Number", "Called Number", "Date Time", "Duration",
            "Call Type", "IMEI", "IMSI", "Cell ID", "Tower Location",
        ])
        for i in range(num_rows):
            dt = base + timedelta(seconds=i * 15)
            writer.writerow([
                f"98400{i % 100000:05d}",
                f"98410{(i * 7) % 100000:05d}",
                dt.strftime("%Y-%m-%d %H:%M:%S"),
                (i * 13) % 600,
                "OUT" if i % 2 == 0 else "IN",
                f"35489109{i % 10000000:07d}",
                f"40445012{i % 10000000:07d}",
                f"404-45-{1000 + (i % 500)}",
                "T Nagar, Chennai" if i % 2 == 0 else "Gandhipuram, Coimbatore",
            ])


def run_benchmark(num_rows: int = 100_000) -> None:
    init_database()
    tmp_dir = Path(tempfile.mkdtemp(prefix="tnp_bench_"))
    csv_path = tmp_dir / f"cdr_{num_rows}.csv"

    t_gen = time.perf_counter()
    _generate_100k_cdr(csv_path, num_rows)
    gen_s = time.perf_counter() - t_gen
    size_mb = csv_path.stat().st_size / (1024 * 1024)

    case_id = uuid.uuid4()
    file_id = uuid.uuid4()
    bench_username = f"bench_io_{uuid.uuid4().hex[:8]}"

    with SessionLocal() as db:
        user = User(
            username=bench_username,
            full_name="Benchmark IO",
            role="IO",
            password_hash=hash_password("BenchPwd#1234"),
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        case = Case(
            id=case_id,
            owner_user_id=user.id,
            crime_number=f"BENCH-{uuid.uuid4().hex[:6]}",
            station="Benchmark Station",
            district="Chennai",
            evidence_folder_path=str(tmp_dir),
            output_folder_path=str(tmp_dir / "_out"),
            status="OPEN",
        )
        db.add(case)
        db.flush()

        cf = CaseFile(
            id=file_id,
            case_id=case_id,
            relative_path=csv_path.name,
            file_name=csv_path.name,
            file_ext=".csv",
            detected_file_kind="CSV",
            detected_record_type="CDR",
            status="READY",
        )
        db.add(cf)
        db.commit()

    try:
        tracemalloc.start()
        t0 = time.perf_counter()
        raw_sa_conn = engine.raw_connection()
        try:
            res = parse_cdr_file(raw_sa_conn.driver_connection, csv_path, case_id, file_id)
            raw_sa_conn.commit()
        finally:
            raw_sa_conn.close()
        elapsed_s = time.perf_counter() - t0
        _current_mem, peak_mem = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        rows_per_sec = res.rows_parsed / elapsed_s if elapsed_s > 0 else 0
        peak_mb = peak_mem / (1024 * 1024)

        print("=== 100k-Row CDR Benchmark Results ===")
        print(f"Input file size : {size_mb:.2f} MB ({num_rows:,} data rows, generated in {gen_s:.2f}s)")
        print(f"Rows read       : {res.rows_read:,}")
        print(f"Rows parsed     : {res.rows_parsed:,}")
        print(f"Rows rejected   : {res.rows_rejected:,}")
        print(f"Total time      : {elapsed_s:.2f} s ({res.duration_ms:,} ms)")
        print(f"Throughput      : {rows_per_sec:,.0f} rows/sec")
        print(f"Peak Python mem : {peak_mb:.2f} MB (tracemalloc)")
        print(f"NFR-PERF status : {'PASS (< 60s target)' if elapsed_s < 60 else 'CHECK'}")
    finally:
        with SessionLocal() as db:
            c = db.get(Case, case_id)
            if c is not None:
                db.delete(c)
                db.commit()
            u = db.execute(select(User).where(User.username == bench_username)).scalar_one_or_none()
            if u is not None:
                db.delete(u)
                db.commit()
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=100_000)
    args = parser.parse_args()
    run_benchmark(num_rows=args.rows)
