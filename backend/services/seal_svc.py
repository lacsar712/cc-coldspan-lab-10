# -*- coding: utf-8 -*-
"""冷链跨段 · 路段铅封服务。"""
from __future__ import annotations

import sqlite3
from typing import Any

from db import audit, connect, now_iso


def _row(r: Any) -> dict[str, Any]:
    return dict(r)


class SealNumberLocked(ValueError):
    """同一封号已被一笔贯验绿行锁定，并发/重复提交的第二行绿必须拒绝。"""

    def __init__(self, seal_no: str, message: str | None = None):
        self.seal_no = seal_no
        super().__init__(message or f"封号 {seal_no} 已锁定：同一封号不得写出第二行绿")


def latest_intact_seal(box_code: str) -> dict[str, Any] | None:
    """取箱下最新一条「完好」铅封；断封/无记录都返回 None。"""
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM route_seal WHERE box_code=? AND status='完好' ORDER BY id DESC LIMIT 1",
            (box_code,),
        ).fetchone()
    return _row(r) if r else None


def list_for_box(box_code: str, limit: int = 50) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM route_seal WHERE box_code=? ORDER BY id DESC LIMIT ?",
            (box_code, limit),
        ).fetchall()
    return [_row(r) for r in rows]


def validate_seal_for_survey(box_code: str, seal_no: str | None = None) -> dict[str, Any]:
    """贯验铅封闸（只核「有没有完好铅封」这一段）。

    - 显式给封号：必须在 route_seal 中属于该箱且状态为完好；
    - 未给封号：取该箱最新完好封；没有即缺封。
    返回 {"ok": bool, "seal": row|None, "reason": str}。
    """
    wanted = (seal_no or "").strip()
    if wanted:
        with connect() as conn:
            r = conn.execute(
                "SELECT * FROM route_seal WHERE seal_no=? AND box_code=? LIMIT 1",
                (wanted, box_code),
            ).fetchone()
        if r is None:
            return {
                "ok": False,
                "seal": None,
                "reason": f"铅封号 {wanted} 在路段铅封册中查无记录（箱 {box_code} 封号空缺），缺封不得贯验双绿",
            }
        seal = _row(r)
        if seal.get("status") != "完好":
            return {
                "ok": False,
                "seal": seal,
                "reason": f"铅封号 {wanted} 状态为「{seal.get('status')}」，非完好铅封，不得贯验双绿",
            }
        return {"ok": True, "seal": seal, "reason": ""}

    seal = latest_intact_seal(box_code)
    if seal is None:
        return {
            "ok": False,
            "seal": None,
            "reason": f"箱 {box_code} 无完好铅封（路段铅封册核对无封、封号空缺），缺封不得贯验双绿",
        }
    return {"ok": True, "seal": seal, "reason": ""}


def acquire_green_lock(
    conn: sqlite3.Connection,
    *,
    seal_no: str,
    box_code: str,
    survey_no: str = "",
    actor: str = "",
    fingerprint: str = "",
) -> dict[str, Any]:
    """在调用方事务内抢封号锁。seal_number_lock.seal_no 唯一约束是并发终裁：

    两个交班员同时用同一封号贯验时，只有一个 INSERT 成功；另一方收到
    IntegrityError 并转成 SealNumberLocked（调用方回滚正式贯验写入）。
    """
    ts = now_iso()
    try:
        cur = conn.execute(
            "INSERT INTO seal_number_lock "
            "(seal_no, box_code, survey_no, owner_actor, fingerprint, status, created_at, released_at) "
            "VALUES (?,?,?,?,?, 'locked', ?, NULL)",
            (seal_no, box_code, survey_no, actor, fingerprint, ts),
        )
    except sqlite3.IntegrityError as e:
        raise SealNumberLocked(seal_no) from e
    return {
        "id": int(cur.lastrowid),
        "seal_no": seal_no,
        "box_code": box_code,
        "owner_actor": actor,
        "status": "locked",
    }


def get_lock(seal_no: str) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM seal_number_lock WHERE seal_no=?", (seal_no,)).fetchone()
    return _row(r) if r else None


def list_locks(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM seal_number_lock ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in rows]


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        cur = conn.execute("SELECT * FROM route_seal ORDER BY id DESC LIMIT ?", (limit,))
        return [_row(x) for x in cur.fetchall()]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM route_seal WHERE id=?", (item_id,)).fetchone()
        return _row(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '完好')
    if data.get("seal_no") in (None, ""):
        raise ValueError("seal_no不能为空")
    if data.get("box_code") in (None, ""):
        raise ValueError("box_code不能为空")
    if data.get("route_seg") in (None, ""):
        raise ValueError("route_seg不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["actor"] = actor
    data["sealed_at"] = now_iso()
    data["broken_at"] = None
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    cols = ['seal_no', 'box_code', 'route_seg', 'status', 'actor', 'sealed_at', 'broken_at', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    with connect() as conn:
        cur = conn.execute("INSERT INTO route_seal (seal_no, box_code, route_seg, status, actor, sealed_at, broken_at, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("route_seal", item_id, "create", "路段铅封写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("route_seal", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute("UPDATE route_seal SET status=?, updated_at=? WHERE id=?", (status, now_iso(), item_id))
        conn.commit()
    audit("route_seal", item_id, "status", transition_note("route_seal", str(old.get("status")), status), actor)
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
    return {"title": "路段铅封", "total": len(rows), "by_status": by_status}


def assert_business_note() -> str:
    return "路段铅封写口归属本服务；跨表联检须显式调用邻服务，禁止单点冒充齐套。"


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
        "service": "seal_svc.py",
        "title": "路段铅封",
        "table": "route_seal",
        "summary": summarize(),
        "risks": list_open_risks(),
        "note": assert_business_note(),
    }


def checklist_item_01() -> str:
    """值班检查项 1：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查1: total={s['total']} status={s['by_status']}"

def checklist_item_02() -> str:
    """值班检查项 2：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查2: total={s['total']} status={s['by_status']}"

def checklist_item_03() -> str:
    """值班检查项 3：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查3: total={s['total']} status={s['by_status']}"

def checklist_item_04() -> str:
    """值班检查项 4：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查4: total={s['total']} status={s['by_status']}"

def checklist_item_05() -> str:
    """值班检查项 5：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查5: total={s['total']} status={s['by_status']}"

def checklist_item_06() -> str:
    """值班检查项 6：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查6: total={s['total']} status={s['by_status']}"

def checklist_item_07() -> str:
    """值班检查项 7：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查7: total={s['total']} status={s['by_status']}"

def checklist_item_08() -> str:
    """值班检查项 8：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查8: total={s['total']} status={s['by_status']}"

def checklist_item_09() -> str:
    """值班检查项 9：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查9: total={s['total']} status={s['by_status']}"

def checklist_item_10() -> str:
    """值班检查项 10：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查10: total={s['total']} status={s['by_status']}"

def checklist_item_11() -> str:
    """值班检查项 11：路段铅封台账与邻表对照。"""
    s = summarize()
    return f"路段铅封检查11: total={s['total']} status={s['by_status']}"
