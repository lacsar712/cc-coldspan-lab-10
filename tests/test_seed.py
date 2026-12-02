# -*- coding: utf-8 -*-
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from seed import seed_data
from db import connect, ensure_db, BUSINESS_TABLES


def test_seed_fills_all_business_tables(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDSPAN_DATA", str(tmp_path))
    ensure_db()
    seed_data()
    with connect() as conn:
        for table in BUSINESS_TABLES:
            n = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"]
            assert n >= 1, table


def test_seed_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDSPAN_DATA", str(tmp_path))
    ensure_db()
    seed_data()
    seed_data()
    with connect() as conn:
        n = conn.execute("SELECT COUNT(*) AS c FROM lane_zone").fetchone()["c"]
        assert n == 5
