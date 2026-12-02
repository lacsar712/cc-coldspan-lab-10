# -*- coding: utf-8 -*-
"""Cookie session helpers (itsdangerous), aligned with cc-manifest-lab."""
from __future__ import annotations

import os
from typing import Any

from itsdangerous import BadSignature, URLSafeSerializer
from litestar import Request, Response
from litestar.datastructures import Cookie

SECRET = os.environ.get("COLDSPAN_SECRET", "coldspan-dev-secret-key-32bytes!!")
COOKIE_NAME = "coldspan_session"
_serializer = URLSafeSerializer(SECRET, salt="cc-coldspan-session")


def read_session(request: Request) -> dict[str, Any]:
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        return {}
    try:
        data = _serializer.loads(raw)
        return data if isinstance(data, dict) else {}
    except BadSignature:
        return {}


def set_session_cookie(response: Response, data: dict[str, Any]) -> None:
    response.set_cookie(
        Cookie(
            key=COOKIE_NAME,
            value=_serializer.dumps(data),
            path="/",
            httponly=True,
            samesite="lax",
        )
    )


def clear_session_cookie(response: Response) -> None:
    response.set_cookie(
        Cookie(
            key=COOKIE_NAME,
            value="",
            path="/",
            max_age=0,
            httponly=True,
            samesite="lax",
        )
    )
