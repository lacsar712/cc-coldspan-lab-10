# -*- coding: utf-8 -*-
"""SQLite for 冷链跨段中转台."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DATA_DIR = Path(os.environ.get("COLDSPAN_DATA", "/data"))
DB_PATH = DATA_DIR / "coldspan.sqlite3"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS lane_zone (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lane_code TEXT NOT NULL UNIQUE,
    zone_name TEXT NOT NULL,
    temp_set_c REAL NOT NULL,
    status TEXT NOT NULL DEFAULT '停用',
    note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS intake_lot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lot_no TEXT NOT NULL UNIQUE,
    box_code TEXT NOT NULL,
    lane_code TEXT NOT NULL,
    product_sku TEXT NOT NULL,
    qty INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT '影收',
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS logger_bind (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    box_code TEXT NOT NULL,
    logger_no TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '有效',
    bound_at TEXT NOT NULL,
    unbound_at TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS excursion (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    box_code TEXT NOT NULL,
    peak_c REAL NOT NULL,
    threshold_c REAL NOT NULL,
    status TEXT NOT NULL DEFAULT '未关',
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hold_box (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    box_code TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '扣留中',
    placed_at TEXT NOT NULL,
    released_at TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS release_cert (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cert_no TEXT NOT NULL UNIQUE,
    box_code TEXT NOT NULL,
    cert_kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '草案',
    issued_at TEXT,
    void_reason TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS route_seal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seal_no TEXT NOT NULL UNIQUE,
    box_code TEXT NOT NULL,
    route_seg TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '完好',
    sealed_at TEXT NOT NULL,
    broken_at TEXT,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS handoff_survey (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    survey_no TEXT NOT NULL UNIQUE,
    box_code TEXT NOT NULL,
    kit_light TEXT NOT NULL DEFAULT '未齐',
    status TEXT NOT NULL DEFAULT '待贯验',
    concluded_at TEXT,
    seal_no TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL DEFAULT '',
    gate_key TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- coldspan-10：冷链快照表。缺封闸键（gate_key）随每次贯验联检嵌入本表，
-- 贯验写口在同一事务内读取闸键决定拒回刷或放行。
CREATE TABLE IF NOT EXISTS cold_chain_snapshot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    box_code TEXT NOT NULL,
    gate_key TEXT NOT NULL,
    seal_present INTEGER NOT NULL DEFAULT 0,
    formal_intake INTEGER NOT NULL DEFAULT 0,
    seal_fingerprint TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL DEFAULT '{}',
    actor TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshot_box ON cold_chain_snapshot(box_code, id);

-- coldspan-10：中转旁路账册（无封偷绿影子）。一次拒贯同事务双写两轨：
-- track='bypass' 中转旁路轨 / track='external' 外检轨，pair_key 配对对账。
CREATE TABLE IF NOT EXISTS bypass_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shadow_no TEXT NOT NULL UNIQUE,
    pair_key TEXT NOT NULL,
    track TEXT NOT NULL,
    box_code TEXT NOT NULL,
    survey_no TEXT NOT NULL DEFAULT '',
    seal_no TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL DEFAULT '',
    seal_stamp TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '拒贯验',
    actor TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_bypass_box ON bypass_ledger(box_code);
CREATE INDEX IF NOT EXISTS idx_bypass_pair ON bypass_ledger(pair_key);
CREATE INDEX IF NOT EXISTS idx_bypass_stamp ON bypass_ledger(seal_stamp);

-- coldspan-10：封号锁。seal_no 唯一：同一封号并发贯验只有一方能抢到锁、写出绿行。
CREATE TABLE IF NOT EXISTS seal_number_lock (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seal_no TEXT NOT NULL UNIQUE,
    box_code TEXT NOT NULL,
    survey_no TEXT NOT NULL DEFAULT '',
    owner_actor TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'locked',
    created_at TEXT NOT NULL,
    released_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_trail (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity TEXT NOT NULL,
    entity_id INTEGER,
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

BUSINESS_TABLES = (
    "lane_zone",
    "intake_lot",
    "logger_bind",
    "excursion",
    "hold_box",
    "release_cert",
    "route_seal",
    "handoff_survey",
)
# coldspan-10 新增的 cold_chain_snapshot / bypass_ledger / seal_number_lock 为
# 运行时闸口/台账表，由 survey_svc / bypass_svc / seal_svc 写入，不纳入 seed
# 全表填充断言与 count_table 白名单的业务八表。

# 旧库 handoff_survey 缺少 coldspan-10 新增列时的轻量迁移（新库建表已含）。
_SURVEY_MIGRATION_COLUMNS = (
    ("seal_no", "TEXT NOT NULL DEFAULT ''"),
    ("fingerprint", "TEXT NOT NULL DEFAULT ''"),
    ("gate_key", "TEXT NOT NULL DEFAULT ''"),
)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _migrate(conn: sqlite3.Connection) -> None:
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(handoff_survey)").fetchall()}
    for name, ddl in _SURVEY_MIGRATION_COLUMNS:
        if name not in cols:
            conn.execute(f"ALTER TABLE handoff_survey ADD COLUMN {name} {ddl}")


def ensure_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA_SQL)
        _migrate(conn)
        conn.commit()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    ensure_db()
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def audit(entity: str, entity_id: int | None, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_trail(entity, entity_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (entity, entity_id, action, detail, actor, now_iso()),
        )
        conn.commit()


def count_table(table: str) -> int:
    if table not in BUSINESS_TABLES and table != "audit_trail":
        raise ValueError(f"拒绝查询未知表 {table}")
    with connect() as conn:
        return int(conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"])


def recent_audit(limit: int = 30) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_trail ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def table_status_histogram(table: str) -> dict[str, int]:
    if table not in BUSINESS_TABLES:
        raise ValueError(f"拒绝统计未知表 {table}")
    with connect() as conn:
        rows = conn.execute(f"SELECT status, COUNT(*) AS c FROM {table} GROUP BY status").fetchall()
    return {str(r["status"]): int(r["c"]) for r in rows}


def fetch_by_box(table: str, box_code: str, limit: int = 20) -> list[dict[str, Any]]:
    if table not in BUSINESS_TABLES:
        raise ValueError(f"拒绝按箱查询未知表 {table}")
    # lane_zone 无 box_code
    if table == "lane_zone":
        return []
    with connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM {table} WHERE box_code=? ORDER BY id DESC LIMIT ?",
            (box_code, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def health_snapshot() -> dict[str, Any]:
    counts = {t: count_table(t) for t in BUSINESS_TABLES}
    # 兼容既有测试/页面使用的短键名（intake -> intake_lot）
    counts["intake"] = counts["intake_lot"]
    return {
        "db_path": str(DB_PATH),
        "counts": counts,
        "audit": count_table("audit_trail"),
        "generated_at": now_iso(),
    }
