# -*- coding: utf-8 -*-
"""跨服务只读联检与中文拒因（供出题假绿三角落点）。"""
from __future__ import annotations

from typing import Any

from db import connect


def lane_enabled(lane_code: str) -> bool:
    with connect() as conn:
        r = conn.execute(
            "SELECT status FROM lane_zone WHERE lane_code=?",
            (lane_code,),
        ).fetchone()
    return bool(r and r["status"] == "启用")


def lane_temp_set(lane_code: str) -> float | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT temp_set_c FROM lane_zone WHERE lane_code=?",
            (lane_code,),
        ).fetchone()
    return float(r["temp_set_c"]) if r else None


def has_active_logger(box_code: str) -> bool:
    with connect() as conn:
        r = conn.execute(
            "SELECT id FROM logger_bind WHERE box_code=? AND status=? LIMIT 1",
            (box_code, "有效"),
        ).fetchone()
    return r is not None


def latest_logger(box_code: str) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM logger_bind WHERE box_code=? ORDER BY id DESC LIMIT 1",
            (box_code,),
        ).fetchone()
    return dict(r) if r else None


def has_open_excursion(box_code: str) -> bool:
    with connect() as conn:
        r = conn.execute(
            "SELECT id FROM excursion WHERE box_code=? AND status=? LIMIT 1",
            (box_code, "未关"),
        ).fetchone()
    return r is not None


def open_excursions(box_code: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM excursion WHERE box_code=? AND status=? ORDER BY id DESC",
            (box_code, "未关"),
        ).fetchall()
    return [dict(x) for x in rows]


def is_on_hold(box_code: str) -> bool:
    with connect() as conn:
        r = conn.execute(
            "SELECT id FROM hold_box WHERE box_code=? AND status=? LIMIT 1",
            (box_code, "扣留中"),
        ).fetchone()
    return r is not None


def active_holds(box_code: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM hold_box WHERE box_code=? AND status=? ORDER BY id DESC",
            (box_code, "扣留中"),
        ).fetchall()
    return [dict(x) for x in rows]


def has_intact_seal(box_code: str) -> bool:
    with connect() as conn:
        r = conn.execute(
            "SELECT id FROM route_seal WHERE box_code=? AND status=? LIMIT 1",
            (box_code, "完好"),
        ).fetchone()
    return r is not None


def broken_seals(box_code: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM route_seal WHERE box_code=? AND status=? ORDER BY id DESC",
            (box_code, "断封"),
        ).fetchall()
    return [dict(x) for x in rows]


def formal_release_exists(box_code: str) -> bool:
    with connect() as conn:
        r = conn.execute(
            "SELECT id FROM release_cert WHERE box_code=? AND status=? LIMIT 1",
            (box_code, "正式"),
        ).fetchone()
    return r is not None


def draft_release_exists(box_code: str) -> bool:
    with connect() as conn:
        r = conn.execute(
            "SELECT id FROM release_cert WHERE box_code=? AND status=? LIMIT 1",
            (box_code, "草案"),
        ).fetchone()
    return r is not None


def intake_status(box_code: str) -> str | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT status FROM intake_lot WHERE box_code=? ORDER BY id DESC LIMIT 1",
            (box_code,),
        ).fetchone()
    return str(r["status"]) if r else None


def survey_status(box_code: str) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM handoff_survey WHERE box_code=? ORDER BY id DESC LIMIT 1",
            (box_code,),
        ).fetchone()
    return dict(r) if r else None


def explain_blockers(box_code: str, lane_code: str | None = None) -> list[str]:
    reasons: list[str] = []
    if lane_code and not lane_enabled(lane_code):
        reasons.append("廊道未启用，禁止正式收货")
    st = intake_status(box_code)
    if st == "影收":
        reasons.append("到件仍为影收，禁止当正式收货读")
    if not has_active_logger(box_code):
        reasons.append("未绑有效记录仪，禁止正式放行")
    if has_open_excursion(box_code):
        reasons.append("超温未关，禁止交班贯验双绿")
    if is_on_hold(box_code):
        reasons.append("扣留中，禁止路段铅封")
    if not has_intact_seal(box_code):
        reasons.append("无完好铅封，贯验齐套不足")
    if draft_release_exists(box_code) and not formal_release_exists(box_code):
        reasons.append("仅有草案放行证，页面不得显示正式可发运")
    return reasons


def can_issue_formal(box_code: str) -> dict[str, Any]:
    ok = (
        has_active_logger(box_code)
        and not has_open_excursion(box_code)
        and not is_on_hold(box_code)
        and intake_status(box_code) == "正式收货"
    )
    return {
        "ok": ok,
        "reasons": [] if ok else explain_blockers(box_code),
        "note": "正式放行必须跨表齐套，单点改状态不算通过",
    }


def handoff_readiness(box_code: str) -> dict[str, Any]:
    survey = survey_status(box_code)
    kit_ok = bool(survey and survey.get("kit_light") == "齐套")
    survey_done = bool(survey and survey.get("status") == "已贯验")
    blockers = explain_blockers(box_code)
    ready = kit_ok and survey_done and not blockers and formal_release_exists(box_code)
    return {
        "box_code": box_code,
        "kit_ok": kit_ok,
        "survey_done": survey_done,
        "formal_release": formal_release_exists(box_code),
        "ready": ready,
        "blockers": blockers,
        "survey": survey,
        "note": "交班贯验双绿必须读齐套灯与正式放行，禁止只看本页按钮",
    }


def snapshot_box(box_code: str) -> dict[str, Any]:
    return {
        "box_code": box_code,
        "intake_status": intake_status(box_code),
        "logger_ok": has_active_logger(box_code),
        "logger": latest_logger(box_code),
        "excursion_open": has_open_excursion(box_code),
        "open_excursions": open_excursions(box_code),
        "on_hold": is_on_hold(box_code),
        "holds": active_holds(box_code),
        "seal_ok": has_intact_seal(box_code),
        "broken_seals": broken_seals(box_code),
        "formal_release": formal_release_exists(box_code),
        "draft_release": draft_release_exists(box_code),
        "blockers": explain_blockers(box_code),
        "handoff": handoff_readiness(box_code),
    }


def list_risk_boxes(limit: int = 40) -> list[dict[str, Any]]:
    with connect() as conn:
        boxes = {
            r["box_code"]
            for r in conn.execute("SELECT DISTINCT box_code FROM intake_lot").fetchall()
        }
    out: list[dict[str, Any]] = []
    for box in sorted(boxes):
        blockers = explain_blockers(box)
        if blockers:
            out.append({"box_code": box, "blockers": blockers, "snapshot": snapshot_box(box)})
        if len(out) >= limit:
            break
    return out


def lab_overview() -> dict[str, Any]:
    with connect() as conn:
        counts = {
            "lanes": conn.execute("SELECT COUNT(*) AS c FROM lane_zone").fetchone()["c"],
            "intake": conn.execute("SELECT COUNT(*) AS c FROM intake_lot").fetchone()["c"],
            "loggers": conn.execute("SELECT COUNT(*) AS c FROM logger_bind").fetchone()["c"],
            "excursions": conn.execute("SELECT COUNT(*) AS c FROM excursion").fetchone()["c"],
            "holds": conn.execute("SELECT COUNT(*) AS c FROM hold_box").fetchone()["c"],
            "releases": conn.execute("SELECT COUNT(*) AS c FROM release_cert").fetchone()["c"],
            "seals": conn.execute("SELECT COUNT(*) AS c FROM route_seal").fetchone()["c"],
            "surveys": conn.execute("SELECT COUNT(*) AS c FROM handoff_survey").fetchone()["c"],
        }
        open_exc = conn.execute("SELECT COUNT(*) AS c FROM excursion WHERE status='未关'").fetchone()["c"]
        holds = conn.execute("SELECT COUNT(*) AS c FROM hold_box WHERE status='扣留中'").fetchone()["c"]
        shadow = conn.execute("SELECT COUNT(*) AS c FROM intake_lot WHERE status='影收'").fetchone()["c"]
    return {
        "counts": counts,
        "open_excursions": open_exc,
        "active_holds": holds,
        "shadow_intake": shadow,
        "risk_boxes": list_risk_boxes(20),
        "chain": ["廊道", "收货", "绑仪", "超温", "扣留", "放行", "铅封", "交班贯验"],
        "note": "八页各自写本表；跨段齐套只认 linkage 联检结果",
    }


def assert_temp_compatible(lane_code: str, peak_c: float) -> str | None:
    set_c = lane_temp_set(lane_code)
    if set_c is None:
        return "廊道不存在，无法判定温区"
    # 简易：峰值高于设定+阈值即视为越界线索
    margin = 4.0 if set_c >= 0 else 8.0
    if peak_c > set_c + margin:
        return f"峰值{peak_c}℃相对廊道设定{set_c}℃越界"
    return None
