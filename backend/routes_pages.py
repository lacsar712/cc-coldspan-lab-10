# -*- coding: utf-8 -*-
"""HTML page routes."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Union

from litestar import Request, Response, get
from litestar.exceptions import HTTPException
from litestar.response import Redirect

from session_util import read_session

FRONTEND = Path(os.environ.get("COLDSPAN_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend")))


def _send(name: str) -> Response[str]:
    path = FRONTEND / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"missing {name}")
    # 禁止用 File()：默认 attachment，且带 filename 时部分浏览器仍会下载
    html = path.read_text(encoding="utf-8")
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


def _guard(request: Request, name: str) -> Union[Response[str], Redirect]:
    if not read_session(request).get("user"):
        return Redirect(path="/login")
    return _send(name)


@get("/")
async def page_root() -> Redirect:
    return Redirect(path="/login")


@get("/login")
async def page_login() -> Response[str]:
    return _send("login.html")


@get("/lanes")
async def page_lanes(request: Request) -> Union[Response[str], Redirect]:
    return _guard(request, "lanes.html")


@get("/intake")
async def page_intake(request: Request) -> Union[Response[str], Redirect]:
    return _guard(request, "intake.html")


@get("/loggers")
async def page_loggers(request: Request) -> Union[Response[str], Redirect]:
    return _guard(request, "loggers.html")


@get("/excursions")
async def page_excursions(request: Request) -> Union[Response[str], Redirect]:
    return _guard(request, "excursions.html")


@get("/holds")
async def page_holds(request: Request) -> Union[Response[str], Redirect]:
    return _guard(request, "holds.html")


@get("/releases")
async def page_releases(request: Request) -> Union[Response[str], Redirect]:
    return _guard(request, "releases.html")


@get("/seals")
async def page_seals(request: Request) -> Union[Response[str], Redirect]:
    return _guard(request, "seals.html")


@get("/surveys")
async def page_surveys(request: Request) -> Union[Response[str], Redirect]:
    return _guard(request, "surveys.html")


PAGE_HANDLERS = [
    page_root,
    page_login,
    page_lanes,
    page_intake,
    page_loggers,
    page_excursions,
    page_holds,
    page_releases,
    page_seals,
    page_surveys,
]
