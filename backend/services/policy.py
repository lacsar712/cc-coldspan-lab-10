# -*- coding: utf-8 -*-
"""冷链跨段业务策略说明与状态合法性（页面可读中文）。"""
from __future__ import annotations

from typing import Any

ALLOWED_STATUS: dict[str, set[str]] = {
    "lane_zone": {"启用", "停用"},
    "intake_lot": {"影收", "正式收货"},
    "logger_bind": {"有效", "失效"},
    "excursion": {"未关", "已关"},
    "hold_box": {"扣留中", "已放"},
    "release_cert": {"草案", "正式", "作废"},
    "route_seal": {"完好", "断封"},
    "handoff_survey": {"待贯验", "已贯验"},
}

KIT_LIGHTS = {"齐套", "未齐"}

PAGE_HINTS: dict[str, str] = {
    "lanes": "廊道停用时，收货页不得把该廊上的到件读成可正式入库。",
    "intake": "影收只表示到件影子入册，正式收货才进入下游齐套读口。",
    "loggers": "有效绑仪是正式放行与交班贯验的前置条件之一。",
    "excursions": "未关超温会阻断交班贯验双绿，关事件后才可继续。",
    "holds": "扣留中禁止施封；已放后铅封页才允许完好写入。",
    "releases": "草案证不得在页面上显示为可发运；正式证才算放行读绿。",
    "seals": "断封另册；贯验齐套只认至少一条完好铅封。",
    "surveys": "齐套灯与正式放行须联读，禁止只点本页按钮冒充双绿。",
}


def validate_status(table: str, status: str) -> None:
    allowed = ALLOWED_STATUS.get(table)
    if not allowed:
        raise ValueError(f"未知业务表 {table}")
    if status not in allowed:
        raise ValueError(f"状态「{status}」非法，允许：{' / '.join(sorted(allowed))}")


def validate_kit_light(value: str) -> None:
    if value not in KIT_LIGHTS:
        raise ValueError("齐套灯只能是 齐套 或 未齐")


def transition_note(table: str, old: str, new: str) -> str:
    return f"{table} 状态从 {old} 改为 {new}；跨表读口须重新联检，禁止沿用旧绿。"


def formal_release_gate_text() -> list[str]:
    return [
        "到件须为正式收货",
        "须有有效记录仪",
        "不得有未关超温",
        "不得处于扣留中",
        "正式放行证才可发运读绿",
    ]


def handoff_gate_text() -> list[str]:
    return [
        "齐套灯为齐套",
        "贯验状态为已贯验",
        "存在正式放行证",
        "无联检拒因",
    ]


def describe_pages() -> list[dict[str, str]]:
    return [{"slug": k, "hint": v} for k, v in PAGE_HINTS.items()]


def policy_bundle() -> dict[str, Any]:
    return {
        "allowed_status": {k: sorted(v) for k, v in ALLOWED_STATUS.items()},
        "kit_lights": sorted(KIT_LIGHTS),
        "page_hints": describe_pages(),
        "formal_gates": formal_release_gate_text(),
        "handoff_gates": handoff_gate_text(),
        "note": "策略模块只解释规则；写库仍走各业务服务。",
    }
