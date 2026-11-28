"""Dashboard login and logout. See indexer/auth.py for how sessions and limits work.

The form is parsed by hand (urlencoded), so no multipart package is needed.
"""

from __future__ import annotations

import hmac
from urllib.parse import parse_qs

from fastapi import APIRouter, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse

from indexer.auth import (
    LOGIN_FAILURES_ALLOWED,
    LOGIN_WINDOW_S,
    SESSION_COOKIE,
    SESSION_S,
    client_ip,
    current_count,
    hit,
    make_session_cookie,
    safe_next,
)
from indexer.config import get_settings
from indexer.web.routes import templates

router = APIRouter(prefix="/dashboard", include_in_schema=False)


def _page(request: Request, next_: str, error: str | None, code: int = 200) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "login.html",
        {"page": "login", "next": next_, "error": error},
        status_code=code,
    )


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str | None = None) -> HTMLResponse:  # noqa: A002
    if not get_settings().dashboard_password:
        return _page(request, safe_next(next), "The login is not configured.", 503)
    return _page(request, safe_next(next), None)


@router.post("/login", response_class=HTMLResponse, response_model=None)
async def login(request: Request) -> HTMLResponse | RedirectResponse:
    form = parse_qs((await request.body()).decode("utf-8", "replace"), max_num_fields=10)
    given = form.get("password", [""])[0]
    next_ = safe_next(form.get("next", [None])[0])
    password = get_settings().dashboard_password
    if not password:
        return _page(request, next_, "The login is not configured.", 503)

    bucket = f"login:{client_ip(request)}"
    if current_count(bucket, LOGIN_WINDOW_S) >= LOGIN_FAILURES_ALLOWED:
        return _page(request, next_, "Too many failed attempts. Try again later.", 429)
    if not hmac.compare_digest(given.encode(), password.encode()):
        hit(bucket, LOGIN_WINDOW_S)
        return _page(request, next_, "Wrong password.", 401)

    response = RedirectResponse(next_, status_code=status.HTTP_303_SEE_OTHER)
    response.set_cookie(
        SESSION_COOKIE,
        make_session_cookie(password),
        max_age=SESSION_S,
        path="/dashboard",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


@router.post("/logout")
def logout() -> RedirectResponse:
    response = RedirectResponse("/dashboard/login", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(SESSION_COOKIE, path="/dashboard")
    return response
