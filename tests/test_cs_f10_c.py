# -*- coding: utf-8 -*-
"""coldspan-10 争用失败测：同一封号被两名交班员同时贯验，不得写出第二行绿。

封号锁归属 seal_svc（seal_number_lock + 封号唯一约束），贯验写口 survey_svc 在
同一事务内抢锁并写正式绿行；SQLite 唯一约束保证并发下只有一方成功。
另覆盖开场场景：锡苗袋22 无封时双人并发提交，双方都必须被拒且零正式绿行。

运行：
    python -m pytest tests/test_cs_f10_c.py -q
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from seed import seed_data  # noqa: E402
from services import intake_svc, logger_svc, seal_svc, survey_svc  # noqa: E402

NO_SEAL_BOX = "锡苗袋22"
RACE_SEAL = "SEAL-C10-LOCK"
RACE_BOX = "BOX-争用丙"


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDSPAN_DATA", str(tmp_path))
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "coldspan.sqlite3")
    db.ensure_db()
    seed_data()
    intake_svc.create_item(
        {"lot_no": "LOT-C-RACE", "box_code": RACE_BOX, "lane_code": "L-A2",
         "product_sku": "SKU-C", "qty": 1, "status": "正式收货"},
        "fixture",
    )
    logger_svc.create_item(
        {"box_code": RACE_BOX, "logger_no": "LOG-C10", "status": "有效"}, "fixture"
    )
    seal_svc.create_item(
        {"seal_no": RACE_SEAL, "box_code": RACE_BOX, "route_seg": "丙段→丁站", "status": "完好"},
        "fixture",
    )
    return {"db": db, "survey": survey_svc, "seal": seal_svc}


def _run_concurrent(targets, n=2):
    """targets: list of (actor, survey_no, seal_no|None)；返回 outcomes 列表。"""
    barrier = threading.Barrier(n)
    outcomes: list[tuple] = []

    def worker(actor: str, survey_no: str, seal_no: str | None) -> None:
        barrier.wait()
        try:
            res = survey_svc.submit_handoff(
                {"survey_no": survey_no, "box_code": RACE_BOX if seal_no else NO_SEAL_BOX,
                 **({"seal_no": seal_no} if seal_no else {})},
                actor,
            )
            outcomes.append(("ok", actor, res["item"]["id"], res["item"].get("seal_no")))
        except BaseException as e:  # noqa: BLE001 - 并发线程内捕获，主线程断言
            outcomes.append(("err", actor, type(e).__name__, str(e)))

    threads = [
        threading.Thread(target=worker, args=t, name=f"cs10-{t[0]}")
        for t in targets
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert all(not t.is_alive() for t in threads), "并发线程超时未结束"
    return outcomes


def test_丙_同一封号两人同时贯验只写一行绿(world):
    outcomes = _run_concurrent([
        ("交班员甲", "SV-C-R1", RACE_SEAL),
        ("交班员乙", "SV-C-R2", RACE_SEAL),
    ])

    oks = [o for o in outcomes if o[0] == "ok"]
    errs = [o for o in outcomes if o[0] != "ok"]
    assert len(oks) == 1, f"必须恰好一方抢锁成功，实际 outcomes={outcomes}"
    assert len(errs) == 1, f"另一方必须被封号锁拒绝，实际 outcomes={outcomes}"

    winner = oks[0]
    assert winner[3] == RACE_SEAL
    loser = errs[0]
    assert loser[2] == "SealNumberLocked"
    assert "第二行绿" in loser[3] or "锁定" in loser[3]

    with db.connect() as conn:
        green_n = conn.execute(
            "SELECT COUNT(*) AS c FROM handoff_survey "
            "WHERE seal_no=? AND kit_light='齐套' AND status='已贯验'",
            (RACE_SEAL,),
        ).fetchone()["c"]
        lock_n = conn.execute(
            "SELECT COUNT(*) AS c FROM seal_number_lock WHERE seal_no=?", (RACE_SEAL,)
        ).fetchone()["c"]
        lock = conn.execute(
            "SELECT owner_actor, status FROM seal_number_lock WHERE seal_no=?", (RACE_SEAL,)
        ).fetchone()
    assert green_n == 1, "同一封号不得写出第二行绿"
    assert lock_n == 1
    assert lock["status"] == "locked"
    assert lock["owner_actor"] in ("交班员甲", "交班员乙")


def test_丙_锁后第三人同封号再贯验仍被拒(world):
    first = survey_svc.submit_handoff(
        {"survey_no": "SV-C-SEQ1", "box_code": RACE_BOX, "seal_no": RACE_SEAL},
        actor="交班员甲",
    )
    assert first["item"]["status"] == "已贯验"
    with pytest.raises(seal_svc.SealNumberLocked):
        survey_svc.submit_handoff(
            {"survey_no": "SV-C-SEQ2", "box_code": RACE_BOX, "seal_no": RACE_SEAL},
            actor="交班员丙",
        )
    with db.connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM handoff_survey WHERE seal_no=? AND status='已贯验'",
            (RACE_SEAL,),
        ).fetchone()["c"]
    assert n == 1


def test_丙_锡苗袋22无封双人并发双双拒且零绿行(world):
    before = db.count_table("handoff_survey")
    outcomes = _run_concurrent([
        ("交班员甲", "SV-C-NOSEAL-R1", None),
        ("交班员乙", "SV-C-NOSEAL-R2", None),
    ])
    assert len(outcomes) == 2
    assert all(o[0] == "err" and o[2] == "HandoffSealGateError" for o in outcomes), outcomes
    assert all("铅封" in o[3] for o in outcomes)

    assert db.count_table("handoff_survey") == before
    with db.connect() as conn:
        green = conn.execute(
            "SELECT COUNT(*) AS c FROM handoff_survey "
            "WHERE box_code=? AND kit_light='齐套' AND status='已贯验'",
            (NO_SEAL_BOX,),
        ).fetchone()["c"]
        shadows = conn.execute(
            "SELECT track, COUNT(*) AS c FROM bypass_ledger WHERE box_code=? GROUP BY track",
            (NO_SEAL_BOX,),
        ).fetchall()
    assert green == 0
    track_counts = {r["track"]: int(r["c"]) for r in shadows}
    assert track_counts == {"bypass": 2, "external": 2}  # 两次尝试各双写两轨


def test_丙_不同封号互不阻塞(world):
    """锁按封号隔离：另一枚完好封号可以正常写出自己的绿行。"""
    seal_svc.create_item(
        {"seal_no": "SEAL-C10-OTHER", "box_code": RACE_BOX, "route_seg": "丙段→丁站", "status": "完好"},
        "fixture",
    )
    r1 = survey_svc.submit_handoff(
        {"survey_no": "SV-C-OTHER1", "box_code": RACE_BOX, "seal_no": RACE_SEAL},
        actor="交班员甲",
    )
    r2 = survey_svc.submit_handoff(
        {"survey_no": "SV-C-OTHER2", "box_code": RACE_BOX, "seal_no": "SEAL-C10-OTHER"},
        actor="交班员乙",
    )
    assert r1["item"]["seal_no"] == RACE_SEAL
    assert r2["item"]["seal_no"] == "SEAL-C10-OTHER"
    with db.connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM handoff_survey WHERE box_code=? AND kit_light='齐套' AND status='已贯验'",
            (RACE_BOX,),
        ).fetchone()["c"]
    assert n == 2
