# -*- coding: utf-8 -*-
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from seed import seed_data
from db import ensure_db, health_snapshot, table_status_histogram
from services import lane_svc, intake_svc, release_svc
from services.linkage import explain_blockers, snapshot_box, can_issue_formal, handoff_readiness
from services.policy import validate_status, policy_bundle


def test_lane_and_intake_lists(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDSPAN_DATA", str(tmp_path))
    ensure_db()
    seed_data()
    lanes = lane_svc.list_items()
    lots = intake_svc.list_items()
    assert lanes and lots
    assert any(x["status"] == "启用" for x in lanes)
    hist = table_status_histogram("lane_zone")
    assert hist.get("启用", 0) >= 1


def test_blockers_for_frost_box(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDSPAN_DATA", str(tmp_path))
    ensure_db()
    seed_data()
    reasons = explain_blockers("BOX-霜桥3")
    assert any("超温" in r for r in reasons)
    snap = snapshot_box("BOX-霜桥3")
    assert snap["excursion_open"] is True
    formal = can_issue_formal("BOX-霜桥3")
    assert formal["ok"] is False


def test_policy_and_status_update(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDSPAN_DATA", str(tmp_path))
    ensure_db()
    seed_data()
    bundle = policy_bundle()
    assert "formal_gates" in bundle
    validate_status("release_cert", "草案")
    item = release_svc.create_item(
        {
            "cert_no": "RC-TEST-99",
            "box_code": "BOX-海岚01",
            "cert_kind": "草案",
            "status": "草案",
        },
        "tester",
    )
    updated = release_svc.update_status(item["id"], "正式", "tester")
    assert updated["status"] == "正式"
    try:
        release_svc.update_status(item["id"], "乱写", "tester")
        assert False, "should reject"
    except ValueError:
        pass


def test_handoff_not_ready_when_shadow(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDSPAN_DATA", str(tmp_path))
    ensure_db()
    seed_data()
    ready = handoff_readiness("BOX-远航18")
    assert ready["ready"] is False
    health = health_snapshot()
    assert health["counts"]["intake"] >= 1
