"""Per-host rate limit shared by every process, stored in Postgres (CLAUDE.md section 8).

Each request claims the next free slot for its host in one atomic upsert on
`host_rate_limits`, then sleeps until that slot. The row lock serialises claims, so
two workers can never use the same slot. Times come from the database clock, so
worker clocks don't need to agree.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from sqlalchemy import Engine, text

_CLAIM = text(
    """
    INSERT INTO host_rate_limits (host, next_at)
    VALUES (:host, clock_timestamp() + make_interval(secs => :interval))
    ON CONFLICT (host) DO UPDATE
        SET next_at = greatest(host_rate_limits.next_at, clock_timestamp())
                      + make_interval(secs => :interval)
    RETURNING extract(epoch FROM (next_at - make_interval(secs => :interval)
                                  - clock_timestamp()))
    """
)


class PostgresRateLimiter:
    """At most `rate_per_host` requests per second per host, across all processes."""

    def __init__(self, get_engine: Callable[[], Engine], rate_per_host: float):
        self._get_engine = get_engine
        self.interval = 1.0 / rate_per_host if rate_per_host > 0 else 0.0

    async def acquire(self, host: str) -> None:
        if not self.interval:
            return
        wait = await asyncio.to_thread(self._claim, host)
        if wait > 0:
            await asyncio.sleep(wait)

    def _claim(self, host: str) -> float:
        with self._get_engine().begin() as conn:
            return float(conn.execute(_CLAIM, {"host": host, "interval": self.interval}).scalar())
