# -*- coding: utf-8 -*-
"""coldspan-10 失败测乙：贯验齐套灯在无封时不得假亮。

齐套灯的读口归属 release_svc：齐套册改读「正式收货集合」，并把有封/无封拆开。
即使 handoff_survey 里残留修复前自报的 齐套 脏灯，读集合也必须按路段铅封实物
重新计算，锡苗袋22 只能读成 未齐，列表不得空亮。

运行：
    python -m pytest tests/test_cs_f10_b.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from seed import seed_data  # noqa: E402
from services import release_svc  # noqa: E402

NO_SEAL_BOX = "锡苗袋22"


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("COLDSPAN_DATA", str(tmp_path))
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "coldspan.sqlite3")
    db.ensure_db()
    seed_data()
    return {"db": db, "release": release_svc}


def _inject_legacy_fake_green(box_code: str = NO_SEAL_BOX) -> None:
    """模拟修复前 bug 已经落库的假绿自报灯（账实不符的历史脏行）。"""
    ts = db.now_iso()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO handoff_survey "
            "(survey_no, box_code, kit_light, status, concluded_at, actor, created_at, updated_at) "
            "VALUES (?, ?, '齐套', '已贯验', ?, 'buggy', ?, ?)",
            ("SV-LEGACY-22", box_code, ts, ts, ts),
        )
        conn.commit()


def test_乙_无封箱齐套灯读为未齐(world):
    release = world["release"]
    light = release.kit_light_for_box(NO_SEAL_BOX)
    assert light["box_code"] == NO_SEAL_BOX
    assert light["kit_light"] == "未齐"
    assert light["sealed"] is False
    assert light["in_formal_set"] is True  # 锡苗袋22 是正式收货
    assert "铅封" in light["reason"]


def test_乙_残留自报齐套脏灯不影响读集合(world):
    release = world["release"]
    _inject_legacy_fake_green()
    # 表里确实躺着一盏旧的假绿灯
    with db.connect() as conn:
        stale = conn.execute(
            "SELECT kit_light FROM handoff_survey WHERE survey_no='SV-LEGACY-22'"
        ).fetchone()
    assert stale["kit_light"] == "齐套"

    light = release.kit_light_for_box(NO_SEAL_BOX)
    assert light["kit_light"] == "未齐"  # 读口不信自报灯，只认铅封实物集合


def test_乙_齐套读集合把有封无封拆开(world):
    release = world["release"]
    ks = release.kit_read_set()

    sealed = {r["box_code"]: r for r in ks["sealed"]}
    unsealed = {r["box_code"]: r for r in ks["unsealed"]}

    # 锡苗袋22 在「正式集合 - 无封」轨，灯未齐
    assert NO_SEAL_BOX in unsealed
    assert unsealed[NO_SEAL_BOX]["kit_light"] == "未齐"
    assert unsealed[NO_SEAL_BOX]["seal_no"] == ""

    # 种子中 SEAL-1001 完好的 BOX-海岚01 在有封轨，灯齐套
    assert "BOX-海岚01" in sealed
    assert sealed["BOX-海岚01"]["kit_light"] == "齐套"
    assert sealed["BOX-海岚01"]["seal_no"] == "SEAL-1001"

    # 只有断封 SEAL-1002 的 BOX-浙甬7 不得算有封
    assert "BOX-浙甬7" in unsealed
    assert "BOX-浙甬7" not in sealed

    #  partition 自身不变量：有封轨必有完好封，无封轨必无完好封，灯色一致
    for row in ks["sealed"]:
        assert row["kit_light"] == "齐套" and row["sealed"] is True and row["seal_no"]
    for row in ks["unsealed"]:
        assert row["kit_light"] == "未齐" and row["sealed"] is False

    # 影收箱不进正式齐套集合
    outside = set(ks.get("outside_formal", []))
    assert "BOX-远航18" in outside and "BOX-寒汀2" in outside
    assert "BOX-远航18" not in sealed and "BOX-远航18" not in unsealed


def test_乙_齐套读集合只认收货与铅封实物不信贯验表(world):
    """删掉全部 handoff_survey 自报灯，有封/无封拆分结果不变。"""
    release = world["release"]
    before = release.kit_read_set()
    with db.connect() as conn:
        conn.execute("DELETE FROM handoff_survey")
        conn.commit()
    after = release.kit_read_set()
    assert [r["box_code"] for r in after["sealed"]] == [r["box_code"] for r in before["sealed"]]
    assert [r["box_code"] for r in after["unsealed"]] == [r["box_code"] for r in before["unsealed"]]
    assert release.kit_light_for_box(NO_SEAL_BOX)["kit_light"] == "未齐"


def test_乙_齐套灯拒因与跨表联检一致(world):
    from services import linkage

    light = world["release"].kit_light_for_box(NO_SEAL_BOX)
    blockers = linkage.explain_blockers(NO_SEAL_BOX)
    assert any("铅封" in b for b in blockers)
    assert "铅封" in light["reason"]
