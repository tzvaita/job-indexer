"""Platform and source rows: upserts and lookups shared by the CLI, seeding and API."""

from __future__ import annotations

from dataclasses import asdict

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from indexer.connectors import get_connector
from indexer.connectors.base import SourceRef
from indexer.models import Platform, Source


def upsert_platform(session: Session, slug: str) -> int:
    """Create or refresh the platform row from its connector; returns the platform id."""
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
        .on_conflict_do_update(index_elements=["slug"], set_=values)
        .returning(Platform.id)
    )
    return session.execute(stmt).scalar_one()


def upsert_source(
    session: Session,
    ref: SourceRef,
    *,
    company_name: str | None = None,
    url: str | None = None,
) -> int:
    """Create the source, or update its company name and URL when given. Returns its id."""
    platform_id = upsert_platform(session, ref.platform)
    stmt = insert(Source).values(
        platform_id=platform_id,
        identifier=ref.identifier.lower(),
        company_name=company_name or ref.company_name,
        url=url or ref.url,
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
