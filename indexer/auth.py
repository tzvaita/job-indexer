"""Access control (CLAUDE.md section 10): API keys and rate limits for /v1, and the
dashboard login.

- **/v1:** a request carries `Authorization: Bearer <API key>` and is limited to the
  key's requests per minute. Without a key it is limited per client IP
  (`INDEXER_API_ANON_PER_MINUTE`; 0 makes a key required). The admin token is never
  limited. Keys are made with `indexer api-keys create`; only their SHA-256 is stored.
- **Dashboard:** one password (`INDEXER_DASHBOARD_PASSWORD`). A correct password sets a
  signed, HttpOnly cookie for 7 days. Failed logins are limited per client IP. With no
  password set, the dashboard refuses every request rather than opening up.

Counters live in Postgres (`rate_counters`, fixed windows) so they hold across app
processes and restarts; the manager deletes windows older than a day.

The client IP is the connection's address. Behind a reverse proxy, uvicorn must be
started with `--proxy-headers --forwarded-allow-ips <proxy>` or every client shares the
proxy's address.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from indexer.config import get_settings
from indexer.db import session_scope
from indexer.models import ApiKey, RateCounter

KEY_PREFIX = "jik_"
DEFAULT_KEY_PER_MINUTE = 600
API_WINDOW_S = 60

SESSION_COOKIE = "indexer_session"
SESSION_S = 7 * 24 * 3600
LOGIN_WINDOW_S = 15 * 60
LOGIN_FAILURES_ALLOWED = 10  # per client IP per window

_PROCESS_SECRET = secrets.token_bytes(32)


# --- rate counters ------------------------------------------------------------------


def _window_start(now: float, window_s: int) -> datetime:
    return datetime.fromtimestamp(int(now) // window_s * window_s, UTC)


def hit(bucket: str, window_s: int, now: float | None = None) -> tuple[int, int]:
    """Count one request in `bucket`'s current window. Returns (count, seconds to reset).

    Runs in its own transaction, so a request that later fails still counts.
    """
    now = time.time() if now is None else now
    start = _window_start(now, window_s)
    stmt = insert(RateCounter).values(bucket=bucket, window_start=start, count=1)
    stmt = stmt.on_conflict_do_update(
        index_elements=["bucket", "window_start"], set_={"count": RateCounter.count + 1}
    ).returning(RateCounter.count)
    with session_scope() as session:
        count = session.execute(stmt).scalar_one()
    return count, int(start.timestamp()) + window_s - int(now)


def current_count(bucket: str, window_s: int, now: float | None = None) -> int:
    now = time.time() if now is None else now
    with session_scope() as session:
        count = session.scalar(
            select(RateCounter.count).where(
                RateCounter.bucket == bucket,
                RateCounter.window_start == _window_start(now, window_s),
            )
        )
    return count or 0


def delete_old_counters(session: Session, older_than: timedelta = timedelta(days=1)) -> int:
    cutoff = datetime.now(UTC) - older_than
    result = session.execute(delete(RateCounter).where(RateCounter.window_start < cutoff))
    return result.rowcount or 0


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# --- API keys -----------------------------------------------------------------------


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_api_key(
    session: Session, name: str, per_minute: int = DEFAULT_KEY_PER_MINUTE
) -> tuple[ApiKey, str]:
    """Make a key. Returns the row and the key itself, which is shown only this once."""
    key = KEY_PREFIX + secrets.token_urlsafe(24)
    row = ApiKey(name=name, prefix=key[:12], key_hash=_hash_key(key), per_minute=per_minute)
    session.add(row)
    session.flush()
    return row, key


def revoke_api_key(session: Session, key_id: int) -> ApiKey:
    row = session.get(ApiKey, key_id)
    if row is None:
        raise LookupError(f"no API key {key_id}")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
    return row


@dataclass(frozen=True)
class KeyInfo:
    id: int
    per_minute: int


def find_api_key(key: str) -> KeyInfo | None:
    """The live key matching `key`, marking it used (at most once a minute)."""
    with session_scope() as session:
        row = session.execute(
            select(ApiKey.id, ApiKey.per_minute).where(
                ApiKey.key_hash == _hash_key(key), ApiKey.revoked_at.is_(None)
            )
        ).first()
        if row is None:
            return None
        now = datetime.now(UTC)
        stale = ApiKey.last_used_at.is_(None) | (ApiKey.last_used_at < now - timedelta(minutes=1))
        session.execute(update(ApiKey).where(ApiKey.id == row.id, stale).values(last_used_at=now))
    return KeyInfo(id=row.id, per_minute=row.per_minute)


def _is_admin(given: str) -> bool:
    token = get_settings().admin_token
    return bool(token) and hmac.compare_digest(given.encode(), token.encode())


bearer = HTTPBearer(
    auto_error=False,
    description="An API key (`indexer api-keys create`). Optional while anonymous access is on.",
)


def api_access(
    request: Request,
    response: Response,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    """FastAPI dependency for every /v1 route: check the key and apply the rate limit."""
    given = credentials.credentials.strip() if credentials else ""
    if given and _is_admin(given):
        return
    if given:
        key = find_api_key(given)
        if key is None:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "unknown or revoked API key",
                headers={"WWW-Authenticate": "Bearer"},
            )
        bucket, limit = f"key:{key.id}", key.per_minute
    else:
        limit = get_settings().api_anon_per_minute
        if limit <= 0:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "an API key is required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        bucket = f"ip:{client_ip(request)}"
    count, reset = hit(bucket, API_WINDOW_S)
    headers = {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(max(limit - count, 0)),
        "X-RateLimit-Reset": str(reset),
    }
    if count > limit:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"rate limit: {limit} requests a minute",
            headers={**headers, "Retry-After": str(reset)},
        )
    response.headers.update(headers)


# --- dashboard login ----------------------------------------------------------------


def _cookie_key(password: str) -> bytes:
    # The password is part of the key, so changing it ends every login.
    secret = get_settings().secret_key
    base = secret.encode() if secret else _PROCESS_SECRET
    return hmac.new(base, password.encode(), hashlib.sha256).digest()


def make_session_cookie(password: str, now: float | None = None) -> str:
    expires = int(time.time() if now is None else now) + SESSION_S
    payload = f"v1.{expires}"
    sig = hmac.new(_cookie_key(password), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def valid_session_cookie(password: str, value: str | None, now: float | None = None) -> bool:
    if not value:
        return False
    try:
        version, expires, sig = value.split(".")
        expires_at = int(expires)
    except ValueError:
        return False
    payload = f"{version}.{expires}"
    want = hmac.new(_cookie_key(password), payload.encode(), hashlib.sha256).hexdigest()
    if version != "v1" or not hmac.compare_digest(sig, want):
        return False
    return expires_at > (time.time() if now is None else now)


def safe_next(target: str | None) -> str:
    """Where to go after logging in: only a dashboard path, never another site."""
    if target and target.startswith("/dashboard") and "\\" not in target:
        return target
    return "/dashboard/"


def require_login(request: Request) -> None:
    """FastAPI dependency for every dashboard route."""
    password = get_settings().dashboard_password
    if not password:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "the dashboard login is not configured: set INDEXER_DASHBOARD_PASSWORD",
        )
    if not valid_session_cookie(password, request.cookies.get(SESSION_COOKIE)):
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        raise HTTPException(
            status.HTTP_303_SEE_OTHER,
            headers={"Location": "/dashboard/login?next=" + quote(target, safe="/")},
        )
