"""Settings read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_USER_AGENT = "JobIndexerBot/0.1 (+contact-pending)"
DEFAULT_DATABASE_URL = "postgresql+psycopg://indexer:indexer@localhost:5433/indexer"


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
    )
    # One honest user agent for every request. Set a real contact before scheduled runs.
    user_agent: str = field(
        default_factory=lambda: os.environ.get("INDEXER_USER_AGENT", DEFAULT_USER_AGENT)
    )
    request_timeout: float = field(
        default_factory=lambda: float(os.environ.get("INDEXER_REQUEST_TIMEOUT", "30"))
    )
    # Bearer token for write endpoints (POST /v1/sources). Unset: writes are disabled.
    admin_token: str | None = field(
        default_factory=lambda: os.environ.get("INDEXER_ADMIN_TOKEN") or None
    )


def get_settings() -> Settings:
    return Settings()
