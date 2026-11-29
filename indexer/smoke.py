"""Smoke test for a new machine: one short dry run per source on a list, to check that the
sites read from here (another network, another IP address) still answer the same way.

`export_targets` picks, per platform, the sources whose latest run was ok and complete,
with the transport each one is configured to use. `smoke` runs them as dry runs (nothing
is written, no database needed), a few platforms at a time, a few postings each.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from indexer.config import get_settings
from indexer.connectors import get_connector
from indexer.connectors.base import SourceRef
from indexer.db import get_engine
from indexer.models import Platform, Run, Source
from indexer.pipeline import dry_run
from indexer.scheduler import source_transport
from indexer.transport import FetchContext
from indexer.transport.ratelimit import PostgresRateLimiter


@dataclass(frozen=True)
class Target:
    platform: str
    identifier: str
    url: str | None
    client: str
    rate_per_host: float


@dataclass
class Outcome:
    target: Target
    status: str
    listed: int = 0
    valid: int = 0
    invalid: int = 0
    detail_failures: int = 0
    error: str = ""

    @property
    def passed(self) -> bool:
        # Reached and read: at least one valid record. Invalid ones are shown, but they are
        # the site's data (a blank company, say), not this machine's access.
        return self.status != "failed" and self.valid > 0


def export_targets(session: Session, per_platform: int = 2) -> list[Target]:
    """Up to `per_platform` sources per platform whose latest run was ok and complete,
    largest first (by jobs seen in that run)."""
    latest = (
        select(Run.source_id, func.max(Run.started_at).label("started_at"))
        .group_by(Run.source_id)
        .subquery()
    )
    rows = session.execute(
        select(Platform.slug, Source.id, Source.identifier, Source.url, Run.seen_count)
        .join(Source, Source.platform_id == Platform.id)
        .join(latest, latest.c.source_id == Source.id)
        .join(Run, (Run.source_id == Source.id) & (Run.started_at == latest.c.started_at))
        .where(Source.active, Run.status == "ok", Run.complete, Run.seen_count > 0)
        .order_by(Platform.slug, Run.seen_count.desc(), Source.identifier)
    ).all()
    picked: dict[str, list[Target]] = {}
    for slug, source_id, identifier, url, _seen in rows:
        chosen = picked.setdefault(slug, [])
        if len(chosen) >= per_platform:
            continue
        transport = source_transport(get_connector(slug), source_id)
        chosen.append(Target(slug, identifier, url, transport.client, transport.rate_per_host))
    return [t for targets in picked.values() for t in targets]


def dump(targets: Iterable[Target]) -> str:
    return "".join(json.dumps(asdict(t)) + "\n" for t in targets)


def load(text: str) -> list[Target]:
    return [Target(**json.loads(line)) for line in text.splitlines() if line.strip()]


async def _one(target: Target, limit: int, seconds: float, shared: bool) -> Outcome:
    connector = get_connector(target.platform)
    source = SourceRef(target.platform, target.identifier, url=target.url)
    transport = connector.transport.with_overrides(
        {"client": target.client, "rate_per_host": target.rate_per_host}
    )
    settings = get_settings()
    try:
        async with FetchContext(
            user_agent=settings.user_agent,
            rate_per_host=transport.rate_per_host,
            timeout=settings.request_timeout,
            transport_rung=transport.rung,
            client=transport.client,
            limiter=PostgresRateLimiter(get_engine, transport.rate_per_host) if shared else None,
        ) as ctx:
            async with asyncio.timeout(seconds):
                result = await dry_run(connector, source, ctx, limit=limit)
    except TimeoutError:
        return Outcome(target, "failed", error=f"timed out after {seconds:.0f} s")
    except Exception as exc:  # noqa: BLE001 - a smoke test reports every failure
        return Outcome(target, "failed", error=f"{type(exc).__name__}: {exc}"[:300])
    error = f"{result.error_class}: {result.error}"[:300] if result.error else ""
    return Outcome(
        target,
        result.status,
        listed=result.listed,
        valid=len(result.records),
        invalid=len(result.invalid),
        detail_failures=result.detail_failures,
        error=error,
    )


async def smoke(
    targets: list[Target],
    *,
    limit: int = 3,
    parallel: int = 6,
    seconds_each: float = 600,
    shared_limits: bool = False,
) -> list[Outcome]:
    """Dry-run every target. Different platforms run in parallel; one platform's sources
    run one after another (they usually share a host); browser runs one at a time. With
    `shared_limits`, requests count against the per-host limits in Postgres, so a worker
    running on the same database doesn't double the rate at any site."""
    by_platform: dict[str, list[Target]] = {}
    for target in targets:
        by_platform.setdefault(target.platform, []).append(target)
    slots, browser = asyncio.Semaphore(parallel), asyncio.Semaphore(1)
    outcomes: list[Outcome] = []

    async def platform(group: list[Target]) -> None:
        async with slots:
            for target in group:
                if target.client == "browser":
                    async with browser:
                        outcomes.append(await _one(target, limit, seconds_each, shared_limits))
                else:
                    outcomes.append(await _one(target, limit, seconds_each, shared_limits))

    await asyncio.gather(*(platform(g) for g in by_platform.values()))
    return sorted(outcomes, key=lambda o: (o.target.platform, o.target.identifier))


def report(outcomes: list[Outcome]) -> str:
    """One line per source, then the platforms where no source passed."""
    lines = ["platform\tsource\tclient\tstatus\tlisted\tvalid\tinvalid\tdetail_fail\terror"]
    for o in outcomes:
        t = o.target
        lines.append(
            f"{t.platform}\t{t.identifier}\t{t.client}\t{'PASS' if o.passed else 'FAIL'}"
            f" {o.status}\t{o.listed}\t{o.valid}\t{o.invalid}\t{o.detail_failures}\t{o.error}"
        )
    platforms = sorted({o.target.platform for o in outcomes})
    passing = {o.target.platform for o in outcomes if o.passed}
    failing = [p for p in platforms if p not in passing]
    lines.append("")
    lines.append(f"{len(platforms) - len(failing)} of {len(platforms)} platforms passed")
    if failing:
        lines.append("no source passed: " + ", ".join(failing))
    return "\n".join(lines) + "\n"
