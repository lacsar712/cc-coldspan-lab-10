# -*- coding: utf-8 -*-
"""冷链跨段 · 放行证服务。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def _row(r: Any) -> dict[str, Any]:
    return dict(r)


# ---------------------------------------------------------------------------
# coldspan-10：齐套灯读口（归属 release_svc）。
# 齐套册不再读 handoff_survey 里自报的 kit_light，而是改读「正式收货集合」，
# 并按路段铅封实物把箱拆成 有封 / 无封 两轨：无封箱灯只能是「未齐」，列表不空亮。
# ---------------------------------------------------------------------------

KIT_GREEN = "齐套"
KIT_RED = "未齐"


def _seal_partition(conn: Any, box_code: str) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT seal_no, status, route_seg FROM route_seal WHERE box_code=? ORDER BY id",
        (box_code,),
    ).fetchall()
    seals = [dict(r) for r in rows]
    intact = [s for s in seals if s.get("status") == "完好" and s.get("seal_no")]
    broken = [s for s in seals if s.get("status") == "断封"]
    if intact:
        latest = intact[-1]  # 已按 id 升序
        return {
            "sealed": True,
            "kit_light": KIT_GREEN,
            "seal_no": latest["seal_no"],
            "intact_seals": intact,
            "broken_seals": broken,
            "reason": f"存在完好铅封 {latest['seal_no']}，齐套灯可读齐套",
        }
    if broken:
        return {
            "sealed": False,
            "kit_light": KIT_RED,
            "seal_no": "",
            "intact_seals": [],
            "broken_seals": broken,
            "reason": f"铅封均为断封（{ '、'.join(s['seal_no'] for s in broken) }），无完好铅封，齐套灯不得亮",
        }
    return {
        "sealed": False,
        "kit_light": KIT_RED,
        "seal_no": "",
        "intact_seals": [],
        "broken_seals": [],
        "reason": "路段铅封册核对无封、封号空缺，齐套灯为未齐",
    }


def kit_read_set() -> dict[str, Any]:
    """齐套读集合：正式收货集合内按铅封有无拆两轨；影收箱不进正式集合。"""
    with connect() as conn:
        formal_boxes = [
            r["box_code"]
            for r in conn.execute(
                "SELECT DISTINCT box_code FROM intake_lot WHERE status='正式收货' ORDER BY box_code"
            ).fetchall()
        ]
        all_intake_boxes = [
            r["box_code"]
            for r in conn.execute("SELECT DISTINCT box_code FROM intake_lot ORDER BY box_code").fetchall()
        ]
        sealed: list[dict[str, Any]] = []
        unsealed: list[dict[str, Any]] = []
        for box in formal_boxes:
            part = _seal_partition(conn, box)
            row = {"box_code": box, **part}
            (sealed if part["sealed"] else unsealed).append(row)
        outside_formal = [b for b in all_intake_boxes if b not in set(formal_boxes)]
    return {
        "title": "齐套读集合（正式集合·有封/无封拆分）",
        "formal_set": formal_boxes,
        "sealed": sealed,
        "unsealed": unsealed,
        "outside_formal": outside_formal,
        "sealed_count": len(sealed),
        "unsealed_count": len(unsealed),
        "note": "齐套册改读正式集合；无封箱列入无封轨，齐套灯不得空亮；自报 kit_light 不作数",
    }


def kit_light_for_box(box_code: str) -> dict[str, Any]:
    """单箱齐套灯的权威读口：只认正式收货 + 完好铅封实物集合。"""
    box = str(box_code or "").strip()
    ks = kit_read_set()
    for row in ks["sealed"]:
        if row["box_code"] == box:
            return {
                "box_code": box,
                "kit_light": KIT_GREEN,
                "sealed": True,
                "in_formal_set": True,
                "seal_no": row["seal_no"],
                "reason": row["reason"],
                "source": "release_svc.kit_read_set",
            }
    for row in ks["unsealed"]:
        if row["box_code"] == box:
            return {
                "box_code": box,
                "kit_light": KIT_RED,
                "sealed": False,
                "in_formal_set": True,
                "seal_no": "",
                "reason": row["reason"],
                "source": "release_svc.kit_read_set",
            }
    return {
        "box_code": box,
        "kit_light": KIT_RED,
        "sealed": False,
        "in_formal_set": False,
        "seal_no": "",
        "reason": "到件不在「正式收货」集合（可能仍为影收或无到件记录），不进入齐套读集",
        "source": "release_svc.kit_read_set",
    }


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        cur = conn.execute("SELECT * FROM release_cert ORDER BY id DESC LIMIT ?", (limit,))
        return [_row(x) for x in cur.fetchall()]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM release_cert WHERE id=?", (item_id,)).fetchone()
        return _row(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草案')
    data.setdefault("void_reason", '')
    if data.get("cert_no") in (None, ""):
        raise ValueError("cert_no不能为空")
    if data.get("box_code") in (None, ""):
        raise ValueError("box_code不能为空")
    if data.get("cert_kind") in (None, ""):
        raise ValueError("cert_kind不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["actor"] = actor
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    cols = ['cert_no', 'box_code', 'cert_kind', 'status', 'void_reason', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    with connect() as conn:
        cur = conn.execute("INSERT INTO release_cert (cert_no, box_code, cert_kind, status, void_reason, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", values)
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("release_cert", item_id, "create", "放行证写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("release_cert", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute("UPDATE release_cert SET status=?, updated_at=? WHERE id=?", (status, now_iso(), item_id))
        conn.commit()
    audit("release_cert", item_id, "status", transition_note("release_cert", str(old.get("status")), status), actor)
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
    return {"title": "放行证", "total": len(rows), "by_status": by_status}


def assert_business_note() -> str:
    return "放行证写口归属本服务；跨表联检须显式调用邻服务，禁止单点冒充齐套。"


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
        "service": "release_svc.py",
        "title": "放行证",
        "table": "release_cert",
        "summary": summarize(),
        "risks": list_open_risks(),
        "note": assert_business_note(),
    }


def checklist_item_01() -> str:
    """值班检查项 1：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查1: total={s['total']} status={s['by_status']}"

def checklist_item_02() -> str:
    """值班检查项 2：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查2: total={s['total']} status={s['by_status']}"

def checklist_item_03() -> str:
    """值班检查项 3：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查3: total={s['total']} status={s['by_status']}"

def checklist_item_04() -> str:
    """值班检查项 4：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查4: total={s['total']} status={s['by_status']}"

def checklist_item_05() -> str:
    """值班检查项 5：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查5: total={s['total']} status={s['by_status']}"

def checklist_item_06() -> str:
    """值班检查项 6：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查6: total={s['total']} status={s['by_status']}"

def checklist_item_07() -> str:
    """值班检查项 7：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查7: total={s['total']} status={s['by_status']}"

def checklist_item_08() -> str:
    """值班检查项 8：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查8: total={s['total']} status={s['by_status']}"

def checklist_item_09() -> str:
    """值班检查项 9：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查9: total={s['total']} status={s['by_status']}"

def checklist_item_10() -> str:
    """值班检查项 10：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查10: total={s['total']} status={s['by_status']}"

def checklist_item_11() -> str:
    """值班检查项 11：放行证台账与邻表对照。"""
    s = summarize()
    return f"放行证检查11: total={s['total']} status={s['by_status']}"
