# -*- coding: utf-8 -*-
"""coldspan-10 失败测甲：锡苗袋22 无铅封，交班贯验不得写出双绿。

验收口径（只堵「交班贯验缺铅封仍双绿」这一段）：
1. 无完好铅封时提交贯验必须被拒，拒因含「铅封」；
2. 正式贯验表 handoff_survey 行数不得增加，不得出现 齐套+已贯验 绿行；
3. 拒因必须在贯验列表读得到（旁路影子行，带「无封」戳）；
4. 缺封闸键必须嵌入冷链快照表 cold_chain_snapshot；
5. 无封偷绿的影子同事务双写中转旁路账册两轨（bypass/external），影子对账平。

运行：
    python -m pytest tests/test_cs_f10_a.py -q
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
from services import intake_svc, logger_svc, seal_svc, survey_svc  # noqa: E402

NO_SEAL_BOX = "锡苗袋22"


@pytest.fixture()
def world(tmp_path, monkeypatch):
    # 每个用例独立 SQLite 目录，不依赖外部 COLDSPAN_DATA，也不污染 /data
    monkeypatch.setenv("COLDSPAN_DATA", str(tmp_path))
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "coldspan.sqlite3")
    db.ensure_db()
    seed_data()  # seed 已含锡苗袋22：正式收货 + LOG-XM22 有效绑仪，刻意无铅封
    return {
        "tmp": tmp_path,
        "db": db,
        "survey": survey_svc,
        "seal": seal_svc,
        "intake": intake_svc,
        "logger": logger_svc,
    }


def test_甲_锡苗袋22夹具确实无铅封(world):
    """红题夹具前提：路段铅封册中锡苗袋22 没有任何封号。"""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT seal_no, status FROM route_seal WHERE box_code=?", (NO_SEAL_BOX,)
        ).fetchall()
    assert rows == []


def test_甲_无封提交贯验被拒且正式贯验行不增加(world):
    survey = world["survey"]
    before = db.count_table("handoff_survey")

    with pytest.raises(survey.HandoffSealGateError) as excinfo:
        survey.submit_handoff(
            {"survey_no": "SV-F10A-01", "box_code": NO_SEAL_BOX},
            actor="交班员甲",
        )

    err = excinfo.value
    assert getattr(err, "code", "") == "NO_SEAL"
    assert "铅封" in str(err)

    # 正式贯验表一行都不得增加
    assert db.count_table("handoff_survey") == before
    formal = db.fetch_by_box("handoff_survey", NO_SEAL_BOX)
    assert formal == [] or all(
        not (r.get("kit_light") == "齐套" and r.get("status") == "已贯验") for r in formal
    )


def test_甲_拒因进贯验列表并带无封戳(world):
    survey = world["survey"]
    with pytest.raises(survey.HandoffSealGateError):
        survey.submit_handoff(
            {"survey_no": "SV-F10A-02", "box_code": NO_SEAL_BOX},
            actor="交班员甲",
        )

    view = survey.list_view()
    shadow_rows = [r for r in view["shadows"] if r["box_code"] == NO_SEAL_BOX]
    assert shadow_rows, "贯验列表必须能读到无封拒因影子行"
    assert all("铅封" in r["reject_reason"] for r in shadow_rows)
    assert all(r["seal_stamp"] == "无封" for r in shadow_rows)

    merged = [r for r in view["items"] if r.get("box_code") == NO_SEAL_BOX]
    assert any(r.get("row_kind") == "bypass_shadow" for r in merged)
    # 列表里锡苗袋22 不得出现齐套绿灯
    assert all(not (r.get("kit_light") == "齐套") for r in merged)


def test_甲_缺封闸键嵌入冷链快照表(world):
    survey = world["survey"]
    with pytest.raises(survey.HandoffSealGateError):
        survey.submit_handoff(
            {"survey_no": "SV-F10A-03", "box_code": NO_SEAL_BOX},
            actor="交班员甲",
        )
    with db.connect() as conn:
        snap = conn.execute(
            "SELECT gate_key, seal_present, seal_fingerprint FROM cold_chain_snapshot "
            "WHERE box_code=? ORDER BY id DESC LIMIT 1",
            (NO_SEAL_BOX,),
        ).fetchone()
    assert snap is not None
    assert "NO_SEAL" in snap["gate_key"]
    assert int(snap["seal_present"]) == 0
    assert snap["seal_fingerprint"]


def test_甲_影子同事务双写两轨且对账平(world):
    from services import bypass_svc

    survey = world["survey"]
    with pytest.raises(survey.HandoffSealGateError):
        survey.submit_handoff(
            {"survey_no": "SV-F10A-04", "box_code": NO_SEAL_BOX},
            actor="交班员甲",
        )

    shadows = bypass_svc.list_shadows(NO_SEAL_BOX)
    assert len(shadows) == 2  # 一次偷绿尝试 -> 中转旁路轨 + 外检轨
    assert {r["track"] for r in shadows} == {"bypass", "external"}
    pair_keys = {r["pair_key"] for r in shadows}
    assert len(pair_keys) == 1
    assert len({r["fingerprint"] for r in shadows}) == 1  # 两轨同一指纹

    recon = bypass_svc.reconcile_shadows()
    assert recon["ok"] is True
    assert recon["mismatches"] == []
    # 对账必须联查正式贯验表：无封戳箱不得存在正式双绿
    assert recon["formal_green_on_stamped_boxes"] == []


def test_甲_旧通用写口也不能伪造无封双绿(world):
    """通用 POST /api/surveys 背后的 create_item 同样过铅封闸，禁止绕口。"""
    survey = world["survey"]
    before = db.count_table("handoff_survey")
    with pytest.raises(survey.HandoffSealGateError):
        survey.create_item(
            {
                "survey_no": "SV-F10A-RAW",
                "box_code": NO_SEAL_BOX,
                "kit_light": "齐套",
                "status": "已贯验",
            },
            "交班员甲",
        )
    assert db.count_table("handoff_survey") == before


def test_甲_有完好铅封时贯验正常写双绿(world):
    """正向控制：闸只拦无封，有封箱照常通过，避免一刀切。"""
    seal = world["seal"]
    intake = world["intake"]
    logger = world["logger"]
    survey = world["survey"]
    box = "BOX-F10A-有封"
    intake.create_item(
        {"lot_no": "LOT-F10A-OK", "box_code": box, "lane_code": "L-A2",
         "product_sku": "SKU-OK", "qty": 1, "status": "正式收货"},
        "fixture",
    )
    logger.create_item({"box_code": box, "logger_no": "LOG-F10A", "status": "有效"}, "fixture")
    seal.create_item(
        {"seal_no": "SEAL-F10A-OK", "box_code": box, "route_seg": "仓A→站北", "status": "完好"},
        "fixture",
    )
    res = survey.submit_handoff(
        {"survey_no": "SV-F10A-OK", "box_code": box}, actor="交班员甲"
    )
    assert res["item"]["kit_light"] == "齐套"
    assert res["item"]["status"] == "已贯验"
    assert res["item"]["seal_no"] == "SEAL-F10A-OK"
