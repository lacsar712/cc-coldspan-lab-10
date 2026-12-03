# -*- coding: utf-8 -*-
"""冷链跨段 · 中转旁路账册（coldspan-10）。

无封偷绿的影子不进正式贯验表，而是同事务双写两轨：
- track='bypass'   中转旁路轨（影子账册本体）
- track='external' 外检轨（跨表外检留痕）
两轨共享 pair_key 与 seal_fingerprint，供「联查影子对账」。

本模块只做旁路账册读写与对账；铅封闸判定在 survey_svc / seal_svc，
齐套读集合在 release_svc，禁止用本模块单点冒充齐套。
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any, Sequence

from db import connect, now_iso

NO_SEAL_STAMP = "无封"
NO_SEAL_CODE = "NO_SEAL"

TRACK_BYPASS = "bypass"
TRACK_EXTERNAL = "external"
DUAL_TRACKS = (TRACK_BYPASS, TRACK_EXTERNAL)


def fingerprint_seal_set(box_code: str, seal_rows: Sequence[Any]) -> str:
    """对箱内铅封集合求稳定指纹：封号+状态排序后哈希。无封集合也有确定指纹。"""
    parts = [str(box_code)]
    for r in sorted(seal_rows, key=lambda x: (str(x.get("seal_no", "")), str(x.get("status", "")))):
        parts.append(f"{r.get('seal_no', '')}:{r.get('status', '')}")
    digest = hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]
    return f"FP-{digest}"


def _new_shadow_no(track: str) -> str:
    tag = "BP" if track == TRACK_BYPASS else "EX"
    return f"SH-{tag}-{uuid.uuid4().hex[:10]}"


def _new_pair_key() -> str:
    return f"PAIR-{uuid.uuid4().hex[:12]}"


def record_no_seal_shadow(
    conn: Any,
    *,
    box_code: str,
    reason: str,
    fingerprint: str,
    survey_no: str = "",
    seal_no: str = "",
    actor: str = "",
    pair_key: str | None = None,
    stamp: str = NO_SEAL_STAMP,
) -> dict[str, Any]:
    """在调用方事务连接 conn 内同事务双写两轨影子行，返回配对信息。

    调用方负责 commit/rollback，保证「快照闸键 + 两轨影子」同事务落库。
    """
    pair_key = pair_key or _new_pair_key()
    ts = now_iso()
    written: list[dict[str, Any]] = []
    for track in DUAL_TRACKS:
        shadow_no = _new_shadow_no(track)
        cur = conn.execute(
            "INSERT INTO bypass_ledger "
            "(shadow_no, pair_key, track, box_code, survey_no, seal_no, fingerprint, "
            " seal_stamp, reason, status, actor, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                shadow_no,
                pair_key,
                track,
                box_code,
                survey_no or "",
                seal_no or "",
                fingerprint,
                stamp,
                reason,
                "拒贯验",
                actor or "",
                ts,
            ),
        )
        written.append({"id": int(cur.lastrowid), "shadow_no": shadow_no, "track": track})
    return {"pair_key": pair_key, "fingerprint": fingerprint, "stamp": stamp, "rows": written}


def list_shadows(box_code: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        if box_code:
            rows = conn.execute(
                "SELECT * FROM bypass_ledger WHERE box_code=? ORDER BY id DESC LIMIT ?",
                (box_code, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM bypass_ledger ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    return [dict(r) for r in rows]


def bypass_fingerprint_set(box_code: str | None = None) -> set[str]:
    """贯验表改读的「旁路指纹集」：所有带无封戳的指纹。"""
    rows = list_shadows(box_code, limit=1000)
    return {r["fingerprint"] for r in rows if r.get("seal_stamp") == NO_SEAL_STAMP and r.get("fingerprint")}


def no_seal_stamped_boxes() -> list[str]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT box_code FROM bypass_ledger WHERE seal_stamp=? ORDER BY box_code",
            (NO_SEAL_STAMP,),
        ).fetchall()
    return [r["box_code"] for r in rows]


def reconcile_shadows() -> dict[str, Any]:
    """影子对账：每个 pair 必须两轨齐全且指纹/戳/拒因一致；

    并联查正式贯验表：带无封戳的箱不得存在 齐套+已贯验 正式绿行（账实对齐）。
    """
    mismatches: list[str] = []
    with connect() as conn:
        pairs = conn.execute("SELECT DISTINCT pair_key FROM bypass_ledger ORDER BY pair_key").fetchall()
        pair_reports: list[dict[str, Any]] = []
        for p in pairs:
            key = p["pair_key"]
            rows = conn.execute(
                "SELECT track, fingerprint, seal_stamp, reason, box_code FROM bypass_ledger WHERE pair_key=?",
                (key,),
            ).fetchall()
            tracks = sorted(r["track"] for r in rows)
            fps = {r["fingerprint"] for r in rows}
            stamps = {r["seal_stamp"] for r in rows}
            reasons = {r["reason"] for r in rows}
            ok = (
                tracks == list(DUAL_TRACKS)
                and len(fps) == 1
                and len(stamps) == 1
                and len(reasons) == 1
            )
            if not ok:
                mismatches.append(f"{key}: tracks={tracks} fps={len(fps)} stamps={stamps}")
            pair_reports.append({"pair_key": key, "ok": ok, "tracks": tracks})

        stamped_boxes = [
            r["box_code"]
            for r in conn.execute(
                "SELECT DISTINCT box_code FROM bypass_ledger WHERE seal_stamp=?", (NO_SEAL_STAMP,)
            ).fetchall()
        ]
        formal_green: list[dict[str, Any]] = []
        for box in stamped_boxes:
            greens = conn.execute(
                "SELECT survey_no, actor FROM handoff_survey "
                "WHERE box_code=? AND kit_light='齐套' AND status='已贯验'",
                (box,),
            ).fetchall()
            for g in greens:
                formal_green.append({"box_code": box, "survey_no": g["survey_no"], "actor": g["actor"]})

    return {
        "ok": not mismatches and not formal_green,
        "pairs": len(pair_reports),
        "pair_reports": pair_reports,
        "mismatches": mismatches,
        "stamped_boxes": stamped_boxes,
        "formal_green_on_stamped_boxes": formal_green,
        "note": "中转旁路两轨同事务双写；对账联查正式贯验表，无封戳箱不得有正式双绿",
    }
