# -*- coding: utf-8 -*-
"""Session auth for 冷链跨段."""
from __future__ import annotations

from typing import Any

USERS = {
    "dispatcher": {
        "password": "coldspan",
        "role": "dispatcher",
        "label": "调度员",
        "can_write": True,
        "note": "可写八页业务表与状态改写",
    },
    "observer": {
        "password": "coldspan",
        "role": "observer",
        "label": "观察员",
        "can_write": False,
        "note": "只读列表、汇总与联检",
    },
}


def verify(username: str, password: str) -> dict[str, Any] | None:
    u = USERS.get(username or "")
    if not u or u["password"] != password:
        return None
    return {
        "username": username,
        "role": u["role"],
        "label": u["label"],
        "note": u["note"],
    }


def can_write(role: str) -> bool:
    return role == "dispatcher"


def describe_roles() -> list[dict[str, Any]]:
    return [
        {
            "username": name,
            "role": meta["role"],
            "label": meta["label"],
            "can_write": meta["can_write"],
            "note": meta["note"],
        }
        for name, meta in USERS.items()
    ]
