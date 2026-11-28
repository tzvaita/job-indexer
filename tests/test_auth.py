"""Access control: API keys and rate limits on /v1, and the dashboard login."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from indexer.auth import (
    LOGIN_FAILURES_ALLOWED,
    SESSION_S,
    create_api_key,
    delete_old_counters,
    hit,
    make_session_cookie,
    revoke_api_key,
    safe_next,
    valid_session_cookie,
)
from indexer.db import session_scope
from tests.conftest import DASHBOARD_PASSWORD


def client() -> TestClient:
    from indexer.api.app import app

    return TestClient(app)


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


# --- /v1 ------------------------------------------------------------------------------


def test_anonymous_requests_are_limited_per_ip(db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INDEXER_API_ANON_PER_MINUTE", "3")
    c = client()
    first = c.get("/v1/stats")
    assert first.status_code == 200
    assert first.headers["X-RateLimit-Limit"] == "3"
    assert first.headers["X-RateLimit-Remaining"] == "2"
    assert [c.get("/v1/stats").status_code for _ in range(2)] == [200, 200]
    over = c.get("/v1/platforms")  # the limit is per client, not per route
    assert over.status_code == 429
    assert int(over.headers["Retry-After"]) >= 0
    assert c.get("/health").status_code == 200  # outside /v1: never limited


def test_keys_get_their_own_limit(db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INDEXER_API_ANON_PER_MINUTE", "1")
    with session_scope() as session:
        _, key = create_api_key(session, "reviewer", per_minute=5)
    c = client()
    assert c.get("/v1/stats").status_code == 200
    assert c.get("/v1/stats").status_code == 429  # anonymous budget used up
    ok = c.get("/v1/stats", headers=bearer(key))
    assert ok.status_code == 200 and ok.headers["X-RateLimit-Limit"] == "5"
    assert [c.get("/v1/stats", headers=bearer(key)).status_code for _ in range(5)][-1] == 429


def test_unknown_and_revoked_keys_are_refused(db: str) -> None:
    with session_scope() as session:
        row, key = create_api_key(session, "old")
        key_id = row.id
    c = client()
    assert c.get("/v1/stats", headers=bearer("jik_nope")).status_code == 401
    assert c.get("/v1/stats", headers=bearer(key)).status_code == 200
    with session_scope() as session:
        revoke_api_key(session, key_id)
    assert c.get("/v1/stats", headers=bearer(key)).status_code == 401


def test_anonymous_off_requires_a_key(db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INDEXER_API_ANON_PER_MINUTE", "0")
    with session_scope() as session:
        _, key = create_api_key(session, "app")
    c = client()
    assert c.get("/v1/stats").status_code == 401
    assert c.get("/v1/stats", headers=bearer(key)).status_code == 200


def test_admin_token_is_not_limited(db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INDEXER_API_ANON_PER_MINUTE", "1")
    monkeypatch.setenv("INDEXER_ADMIN_TOKEN", "s3cret")
    c = client()
    assert [c.get("/v1/stats", headers=bearer("s3cret")).status_code for _ in range(3)] == [200] * 3


def test_keys_are_stored_hashed(db: str) -> None:
    from sqlalchemy import select

    from indexer.models import ApiKey

    with session_scope() as session:
        _, key = create_api_key(session, "x")
        stored = session.scalars(select(ApiKey.key_hash)).one()
    assert key.startswith("jik_") and key not in stored and len(stored) == 64


def test_old_counter_windows_are_deleted(db: str) -> None:
    hit("ip:old", 60, now=1_000_000.0)  # 1970
    hit("ip:new", 60)
    with session_scope() as session:
        assert delete_old_counters(session) == 1


def test_openapi_documents_the_key(db: str) -> None:
    spec = client().get("/openapi.json").json()
    assert "HTTPBearer" in spec["components"]["securitySchemes"]


# --- dashboard --------------------------------------------------------------------------


def test_dashboard_needs_a_configured_password(db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INDEXER_DASHBOARD_PASSWORD", raising=False)
    c = client()
    assert c.get("/dashboard/", follow_redirects=False).status_code == 503
    assert c.post("/dashboard/login", data={"password": ""}).status_code == 503
    assert c.get("/").status_code == 200  # public search is unaffected


def test_dashboard_redirects_to_login_and_back(db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INDEXER_DASHBOARD_PASSWORD", DASHBOARD_PASSWORD)
    c = client()
    page = c.get("/dashboard/runs?status=failed", follow_redirects=False)
    assert page.status_code == 303
    assert page.headers["location"] == "/dashboard/login?next=/dashboard/runs%3Fstatus%3Dfailed"
    form = c.get(page.headers["location"])
    assert form.status_code == 200 and 'value="/dashboard/runs?status=failed"' in form.text

    wrong = c.post("/dashboard/login", data={"password": "nope"}, follow_redirects=False)
    assert wrong.status_code == 401 and "Wrong password" in wrong.text
    login = c.post(
        "/dashboard/login",
        data={"password": DASHBOARD_PASSWORD, "next": "/dashboard/runs?status=failed"},
        follow_redirects=False,
    )
    assert login.status_code == 303 and login.headers["location"] == "/dashboard/runs?status=failed"
    cookie = login.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/dashboard" in cookie
    assert c.get("/dashboard/runs", follow_redirects=False).status_code == 200

    c.post("/dashboard/logout", follow_redirects=False)
    assert c.get("/dashboard/", follow_redirects=False).status_code == 303


def test_failed_logins_are_limited(db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INDEXER_DASHBOARD_PASSWORD", DASHBOARD_PASSWORD)
    c = client()
    for _ in range(LOGIN_FAILURES_ALLOWED):
        assert c.post("/dashboard/login", data={"password": "guess"}).status_code == 401
    # Locked out, even with the right password, until the window passes.
    right = c.post("/dashboard/login", data={"password": DASHBOARD_PASSWORD})
    assert right.status_code == 429


def test_changing_the_password_ends_sessions(db: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INDEXER_DASHBOARD_PASSWORD", "first")
    c = client()
    c.post("/dashboard/login", data={"password": "first"}, follow_redirects=False)
    assert c.get("/dashboard/", follow_redirects=False).status_code == 200
    monkeypatch.setenv("INDEXER_DASHBOARD_PASSWORD", "second")
    assert c.get("/dashboard/", follow_redirects=False).status_code == 303


def test_session_cookie_checks() -> None:
    cookie = make_session_cookie("pw", now=1000)
    assert valid_session_cookie("pw", cookie, now=1001)
    assert not valid_session_cookie("pw", cookie, now=1000 + SESSION_S + 1)  # expired
    assert not valid_session_cookie("other", cookie, now=1001)
    version, expires, sig = cookie.split(".")
    longer = f"{version}.{int(expires) + 10**6}.{sig}"  # extended by hand
    assert not valid_session_cookie("pw", longer, now=1001)
    for junk in ("", "x", "v1.abc.def", "a.b.c.d"):
        assert not valid_session_cookie("pw", junk, now=1001)


def test_login_never_redirects_off_the_dashboard() -> None:
    assert safe_next("/dashboard/runs?x=1") == "/dashboard/runs?x=1"
    for bad in (None, "", "https://evil.example", "//evil.example", "/", "/dashboard\\@evil"):
        assert safe_next(bad) == "/dashboard/"
