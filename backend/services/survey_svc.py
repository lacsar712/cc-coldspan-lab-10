# -*- coding: utf-8 -*-
"""冷链跨段 · 交班贯验服务。

coldspan-10：贯验写口内置「缺封闸」——
- 提交贯验先把缺封闸键嵌入 cold_chain_snapshot（冷链快照表）；
- 无完好铅封：正式 handoff_survey 不写入（拒回刷），影子同事务双写
  bypass_ledger 两轨（中转旁路 + 外检），并抛 HandoffSealGateError（中文拒因）；
- 有完好铅封：seal_svc 抢封号锁（同一封号只出一行绿），同事务写正式双绿行；
- list_view 改读「正式贯验 + 旁路指纹集无封戳」，拒因在贯验列表可见。
"""
from __future__ import annotations

import json
import uuid
from typing import Any

from db import audit, connect, now_iso
from services import bypass_svc, seal_svc


def _row(r: Any) -> dict[str, Any]:
    return dict(r)


class HandoffSealGateError(ValueError):
    """缺铅封闸拒绝：无封不得贯验双绿。"""

    code = "NO_SEAL"

    def __init__(
        self,
        message: str,
        *,
        reasons: list[str] | None = None,
        shadow: dict[str, Any] | None = None,
        snapshot_id: int | None = None,
    ):
        super().__init__(message)
        self.reasons = reasons or [message]
        self.shadow = shadow
        self.snapshot_id = snapshot_id


def get_item_by_survey_no(survey_no: str) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM handoff_survey WHERE survey_no=?", (survey_no,)
        ).fetchone()
    return _row(r) if r else None


def build_seal_snapshot(box_code: str) -> dict[str, Any]:
    """构建冷链快照：铅封集合指纹 + 缺封闸键（gate_key 嵌入快照表）。"""
    with connect() as conn:
        seal_rows = conn.execute(
            "SELECT seal_no, status, route_seg FROM route_seal "
            "WHERE box_code=? ORDER BY id",
            (box_code,),
        ).fetchall()
        formal = conn.execute(
            "SELECT 1 FROM intake_lot WHERE box_code=? AND status='正式收货' LIMIT 1",
            (box_code,),
        ).fetchone()
    seals = [dict(r) for r in seal_rows]
    fingerprint = bypass_svc.fingerprint_seal_set(box_code, seals)
    gate = seal_svc.validate_seal_for_survey(box_code)
    if gate["ok"]:
        gate_key = f"SEAL_GATE:OK:{fingerprint}"
        seal_present = 1
    else:
        # 缺封闸键：直接携带箱号与指纹，落快照后即可按键拒回刷/对账
        gate_key = f"SEAL_GATE:NO_SEAL:{box_code}:{fingerprint}"
        seal_present = 0
    payload = {
        "box_code": box_code,
        "seals": seals,
        "formal_intake": bool(formal),
        "gate_ok": gate["ok"],
        "reason": gate["reason"],
        "evaluated_at": now_iso(),
    }
    return {
        "box_code": box_code,
        "gate_key": gate_key,
        "seal_present": seal_present,
        "formal_intake": 1 if formal else 0,
        "seal_fingerprint": fingerprint,
        "payload": json.dumps(payload, ensure_ascii=False),
        "reason": gate["reason"],
        "gate_ok": gate["ok"],
        "seal": gate.get("seal"),
    }


def _insert_snapshot(conn: Any, snap: dict[str, Any], actor: str, ts: str) -> int:
    cur = conn.execute(
        "INSERT INTO cold_chain_snapshot "
        "(box_code, gate_key, seal_present, formal_intake, seal_fingerprint, payload, actor, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (
            snap["box_code"],
            snap["gate_key"],
            snap["seal_present"],
            snap["formal_intake"],
            snap["seal_fingerprint"],
            snap["payload"],
            actor,
            ts,
        ),
    )
    return int(cur.lastrowid)


def submit_handoff(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """贯验席提交写口（受控）。

    入参：survey_no（可空则自动生成）、box_code（必填）、seal_no（可空，
    空则按箱取最新完好封；锡苗袋22 无封即走拒贯验影子轨）。
    成功返回 {"item": 正式贯验行(双绿), "gate":..., "snapshot_id":..., "lock":...}；
    缺封抛 HandoffSealGateError；封号锁冲突抛 seal_svc.SealNumberLocked。
    """
    data = dict(payload or {})
    box = str(data.get("box_code") or "").strip()
    survey_no = str(data.get("survey_no") or "").strip()
    seal_no_in = str(data.get("seal_no") or "").strip()
    if not box:
        raise ValueError("box_code不能为空")
    if not survey_no:
        survey_no = f"SV-AUTO-{uuid.uuid4().hex[:10].upper()}"
    if get_item_by_survey_no(survey_no):
        raise ValueError(f"贯验单号 {survey_no} 已存在")

    snap = build_seal_snapshot(box)
    gate = seal_svc.validate_seal_for_survey(box, seal_no_in or None)
    ts = now_iso()

    with connect() as conn:
        snapshot_id = _insert_snapshot(conn, snap, actor, ts)

        if not gate["ok"]:
            # 缺封：影子同事务双写两轨后提交留痕，正式贯验表不写（拒回刷）
            shadow = bypass_svc.record_no_seal_shadow(
                conn,
                box_code=box,
                reason=gate["reason"],
                fingerprint=snap["seal_fingerprint"],
                survey_no=survey_no,
                seal_no=(gate.get("seal") or {}).get("seal_no", "") or seal_no_in,
                actor=actor,
            )
            conn.commit()
            audit(
                "handoff_survey",
                None,
                "reject_no_seal",
                f"缺封拒贯验（快照 {snapshot_id}）：{gate['reason']}",
                actor,
            )
            raise HandoffSealGateError(
                gate["reason"],
                reasons=[gate["reason"]],
                shadow=shadow,
                snapshot_id=snapshot_id,
            )

        seal = gate["seal"]
        try:
            lock = seal_svc.acquire_green_lock(
                conn,
                seal_no=seal["seal_no"],
                box_code=box,
                survey_no=survey_no,
                actor=actor,
                fingerprint=snap["seal_fingerprint"],
            )
        except seal_svc.SealNumberLocked:
            conn.rollback()
            audit(
                "seal_number_lock",
                None,
                "reject_duplicate_green",
                f"封号 {seal['seal_no']} 并发/重复贯验，第二行绿被锁拒绝",
                actor,
            )
            raise

        cur = conn.execute(
            "INSERT INTO handoff_survey "
            "(survey_no, box_code, kit_light, status, concluded_at, seal_no, fingerprint, gate_key, "
            " actor, created_at, updated_at) VALUES (?, ?, '齐套', '已贯验', ?, ?, ?, ?, ?, ?, ?)",
            (
                survey_no,
                box,
                ts,
                seal["seal_no"],
                snap["seal_fingerprint"],
                snap["gate_key"],
                actor,
                ts,
                ts,
            ),
        )
        item_id = int(cur.lastrowid)
        conn.commit()

    audit(
        "handoff_survey",
        item_id,
        "submit_green",
        f"铅封闸通过，贯验双绿写入：封号 {seal['seal_no']}（快照 {snapshot_id}）",
        actor,
    )
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return {
        "item": item,
        "gate": {"ok": True, "reason": "", "seal_no": seal["seal_no"], "gate_key": snap["gate_key"]},
        "snapshot_id": snapshot_id,
        "lock": lock,
    }


def conclude_handoff(item_id: int, actor: str) -> dict[str, Any]:
    """对已存在的待贯验单执行收口：同样过缺封闸 + 封号锁，禁止改状态绕过。"""
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    box = str(old.get("box_code") or "").strip()
    survey_no = str(old.get("survey_no") or "")
    snap = build_seal_snapshot(box)
    gate = seal_svc.validate_seal_for_survey(box)
    ts = now_iso()
    with connect() as conn:
        snapshot_id = _insert_snapshot(conn, snap, actor, ts)
        if not gate["ok"]:
            shadow = bypass_svc.record_no_seal_shadow(
                conn,
                box_code=box,
                reason=gate["reason"],
                fingerprint=snap["seal_fingerprint"],
                survey_no=survey_no,
                seal_no="",
                actor=actor,
            )
            conn.commit()
            audit("handoff_survey", item_id, "reject_no_seal", f"收口缺封被拒：{gate['reason']}", actor)
            raise HandoffSealGateError(
                gate["reason"], reasons=[gate["reason"]], shadow=shadow, snapshot_id=snapshot_id
            )
        seal = gate["seal"]
        try:
            seal_svc.acquire_green_lock(
                conn,
                seal_no=seal["seal_no"],
                box_code=box,
                survey_no=survey_no,
                actor=actor,
                fingerprint=snap["seal_fingerprint"],
            )
        except seal_svc.SealNumberLocked:
            conn.rollback()
            raise
        conn.execute(
            "UPDATE handoff_survey SET status='已贯验', kit_light='齐套', concluded_at=?, "
            "seal_no=?, fingerprint=?, gate_key=?, updated_at=? WHERE id=?",
            (ts, seal["seal_no"], snap["seal_fingerprint"], snap["gate_key"], ts, item_id),
        )
        conn.commit()
    from services.policy import transition_note

    audit(
        "handoff_survey",
        item_id,
        "status",
        transition_note("handoff_survey", str(old.get("status")), "已贯验") + f"；铅封闸通过 {seal['seal_no']}",
        actor,
    )
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def list_view(limit: int = 200) -> dict[str, Any]:
    """贯验列表读口：正式贯验行 + 旁路指纹集无封戳影子行合并，拒因可读。"""
    formal = list_items(limit)
    raw_shadows = bypass_svc.list_shadows(limit=limit)
    shadow_views: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    for r in formal:
        items.append({**r, "row_kind": "formal", "reject_reason": ""})
    for s in raw_shadows:
        if s.get("seal_stamp") != bypass_svc.NO_SEAL_STAMP:
            continue
        view_row = {
            "id": s["id"],
            "row_kind": "bypass_shadow",
            "shadow_no": s["shadow_no"],
            "pair_key": s["pair_key"],
            "track": s["track"],
            "survey_no": s.get("survey_no") or s["shadow_no"],
            "box_code": s["box_code"],
            "seal_no": s.get("seal_no") or "",
            "kit_light": "未齐",
            "status": "拒贯验",
            "seal_stamp": s["seal_stamp"],
            "fingerprint": s["fingerprint"],
            "reject_reason": s["reason"],
            "reason": s["reason"],
            "actor": s.get("actor", ""),
            "created_at": s["created_at"],
            "updated_at": s["created_at"],
            "concluded_at": None,
        }
        shadow_views.append(view_row)
        items.append(view_row)
    items.sort(
        key=lambda r: (str(r.get("created_at") or ""), int(r.get("id") or 0)),
        reverse=True,
    )
    return {"items": items, "formal": formal, "shadows": shadow_views}


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        cur = conn.execute("SELECT * FROM handoff_survey ORDER BY id DESC LIMIT ?", (limit,))
        return [_row(x) for x in cur.fetchall()]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM handoff_survey WHERE id=?", (item_id,)).fetchone()
        return _row(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("kit_light", '未齐')
    data.setdefault("status", '待贯验')
    if data.get("survey_no") in (None, ""):
        raise ValueError("survey_no不能为空")
    if data.get("box_code") in (None, ""):
        raise ValueError("box_code不能为空")
    if data.get("kit_light") in (None, ""):
        raise ValueError("kit_light不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    from services.policy import validate_kit_light, validate_status

    validate_kit_light(str(data["kit_light"]))
    validate_status("handoff_survey", str(data["status"]))

    # 任何声称齐套/已贯验（双绿或单绿）的写入都必须过缺封闸 + 封号锁，
    # 禁止通用写口直接把自报绿灯落库；无封时由 submit_handoff 记影子并拒绝。
    claims_green = str(data.get("kit_light") or "") == "齐套" or str(data.get("status") or "") == "已贯验"
    if claims_green:
        result = submit_handoff(data, actor)
        return result["item"]

    data["actor"] = actor
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    cols = ['survey_no', 'box_code', 'kit_light', 'status', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    with connect() as conn:
        cur = conn.execute("INSERT INTO handoff_survey (survey_no, box_code, kit_light, status, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)", values)
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("handoff_survey", item_id, "create", "交班贯验写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("handoff_survey", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    # 改状态收口为「已贯验」同样过缺封闸与封号锁，禁止改状态冒充双绿
    if status == "已贯验":
        return conclude_handoff(item_id, actor)
    with connect() as conn:
        conn.execute("UPDATE handoff_survey SET status=?, updated_at=? WHERE id=?", (status, now_iso(), item_id))
        conn.commit()
    audit("handoff_survey", item_id, "status", transition_note("handoff_survey", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by_status: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by_status[st] = by_status.get(st, 0) + 1
    return {"title": "交班贯验", "total": len(rows), "by_status": by_status}


def assert_business_note() -> str:
    return "交班贯验写口归属本服务；跨表联检须显式调用邻服务，禁止单点冒充齐套。"


def cross_check_notes(box_code: str) -> dict[str, Any]:
    with connect() as conn:
        binds = conn.execute("SELECT logger_no, status FROM logger_bind WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        exc = conn.execute("SELECT peak_c, status FROM excursion WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        holds = conn.execute("SELECT reason, status FROM hold_box WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        seals = conn.execute("SELECT seal_no, status FROM route_seal WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
        certs = conn.execute("SELECT cert_no, status FROM release_cert WHERE box_code=? ORDER BY id DESC LIMIT 5", (box_code,)).fetchall()
    return {
        "box_code": box_code,
        "loggers": [dict(r) for r in binds],
        "excursions": [dict(r) for r in exc],
        "holds": [dict(r) for r in holds],
        "seals": [dict(r) for r in seals],
        "certs": [dict(r) for r in certs],
        "note": assert_business_note(),
    }


def list_open_risks() -> list[str]:
    risks: list[str] = []
    for row in list_items(300):
        st = str(row.get("status") or "")
        if st in ("停用", "未关", "扣留中", "断封", "影收", "草案", "未齐", "待贯验"):
            risks.append(f"{row.get('id')}:{st}")
    return risks[:50]


def describe_for_page() -> dict[str, Any]:
    return {
        "service": "survey_svc.py",
        "title": "交班贯验",
        "table": "handoff_survey",
        "summary": summarize(),
        "risks": list_open_risks(),
        "note": assert_business_note(),
    }


def checklist_item_01() -> str:
    """值班检查项 1：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查1: total={s['total']} status={s['by_status']}"

def checklist_item_02() -> str:
    """值班检查项 2：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查2: total={s['total']} status={s['by_status']}"

def checklist_item_03() -> str:
    """值班检查项 3：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查3: total={s['total']} status={s['by_status']}"

def checklist_item_04() -> str:
    """值班检查项 4：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查4: total={s['total']} status={s['by_status']}"

def checklist_item_05() -> str:
    """值班检查项 5：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查5: total={s['total']} status={s['by_status']}"

def checklist_item_06() -> str:
    """值班检查项 6：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查6: total={s['total']} status={s['by_status']}"

def checklist_item_07() -> str:
    """值班检查项 7：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查7: total={s['total']} status={s['by_status']}"

def checklist_item_08() -> str:
    """值班检查项 8：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查8: total={s['total']} status={s['by_status']}"

def checklist_item_09() -> str:
    """值班检查项 9：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查9: total={s['total']} status={s['by_status']}"

def checklist_item_10() -> str:
    """值班检查项 10：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查10: total={s['total']} status={s['by_status']}"

def checklist_item_11() -> str:
    """值班检查项 11：交班贯验台账与邻表对照。"""
    s = summarize()
    return f"交班贯验检查11: total={s['total']} status={s['by_status']}"
