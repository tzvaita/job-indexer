"""Platform and source rows: upserts and lookups shared by the CLI, seeding and API."""

from __future__ import annotations

import random
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from indexer.catalogue import CATALOGUE
from indexer.connectors import CONNECTORS, get_connector
from indexer.connectors.base import SourceRef
from indexer.models import Platform, Source


def upsert_platform(session: Session, slug: str) -> int:
    """Create or refresh the platform row from its connector; returns the platform id.

    A catalogue row still at `planned` moves to `building`; any later status (live,
    blocked) is set by a person and kept.
    """
    connector = get_connector(slug)
    values = {
        "name": connector.name,
        "kind": connector.kind,
        "family": connector.family,
        "provides": connector.provides,
        "transport": asdict(connector.transport),
    }
    stmt = (
        insert(Platform)
        .values(slug=slug, build_status="building", **values)
        .on_conflict_do_update(
            index_elements=["slug"],
            set_={
                **values,
                # The connector's defaults are refreshed; a person's override is kept.
                "transport": insert(Platform).excluded.transport.op("||")(
                    func.jsonb_build_object("override", Platform.transport["override"])
                ),
                "build_status": case(
                    (Platform.build_status == "planned", "building"),
                    else_=Platform.build_status,
                ),
            },
        )
        .returning(Platform.id)
    )
    return session.execute(stmt).scalar_one()


def sync_catalogue(session: Session) -> int:
    """Make sure all 78 catalogue platforms have a row. Returns how many were added.

    Platforms without a connector are inserted as `planned` and never overwritten here;
    platforms with a connector are refreshed from it.
    """
    before = session.scalar(select(func.count()).select_from(Platform)) or 0
    for entry in CATALOGUE:
        if entry.slug in CONNECTORS:
            upsert_platform(session, entry.slug)
            continue
        session.execute(
            insert(Platform)
            .values(
                slug=entry.slug,
                name=entry.name,
                kind=entry.kind,
                family=entry.family,
                build_status="planned",
            )
            .on_conflict_do_nothing(index_elements=["slug"])
        )
    after = session.scalar(select(func.count()).select_from(Platform)) or 0
    return after - before


DEFAULT_INTERVAL_S = 12 * 3600


def jittered_first_run(interval_s: int = DEFAULT_INTERVAL_S) -> datetime:
    """Spread sources added in bulk over one interval so they don't all run at once."""
    return datetime.now(UTC) + timedelta(seconds=random.uniform(0, interval_s))


def upsert_source(
    session: Session,
    ref: SourceRef,
    *,
    company_name: str | None = None,
    url: str | None = None,
    first_run_at: datetime | None = None,
) -> int:
    """Create the source, or update its company name and URL when given. Returns its id.

    `first_run_at` applies to a new source only; None means due at once.
    """
    platform_id = upsert_platform(session, ref.platform)
    stmt = insert(Source).values(
        platform_id=platform_id,
        identifier=ref.identifier.lower(),
        company_name=company_name or ref.company_name,
        url=url or ref.url,
        next_run_at=first_run_at,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["platform_id", "identifier"],
        set_={
            "company_name": func.coalesce(stmt.excluded.company_name, Source.company_name),
            "url": func.coalesce(stmt.excluded.url, Source.url),
        },
    ).returning(Source.id)
    return session.execute(stmt).scalar_one()


def find_source(session: Session, platform: str, identifier: str) -> Source | None:
    return session.scalars(
        select(Source)
        .join(Platform)
        .where(Platform.slug == platform, Source.identifier == identifier.lower())
    ).one_or_none()


def source_ref(source: Source) -> SourceRef:
    return SourceRef(
        platform=source.platform.slug,
        identifier=source.identifier,
        url=source.url,
        company_name=source.company_name,
    )
