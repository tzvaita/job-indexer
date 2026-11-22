"""The coverage checklist (CLAUDE.md section 10): per platform, its status, live examples,
last successful run and jobs indexed. Shown on the dashboard and exported to Markdown
(`indexer export-checklist` → docs/coverage.md)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from indexer.catalogue import BY_SLUG, GROUPS
from indexer.models import Platform, Posting, Run, Source

DOCS = Path(__file__).resolve().parent.parent / "docs" / "connectors"
_STATUS_ROW = re.compile(r"^\|\s*Status\s*\|\s*(.+?)\s*\|\s*$", re.M)
EXAMPLES = 3


@dataclass
class Example:
    identifier: str
    company: str | None
    open_jobs: int
    last_ok: datetime


@dataclass
class ChecklistRow:
    slug: str
    name: str
    group: str
    status: str  # from the platform's docs page, else its build status
    sources: int
    sources_ok: int  # sources with at least one ok run
    last_ok: datetime | None
    open_jobs: int
    examples: list[Example] = field(default_factory=list)

    @property
    def doc(self) -> str:
        return f"docs/connectors/{self.slug}.md"


def doc_status(slug: str) -> str | None:
    """The Status line of docs/connectors/{slug}.md, in plain words (bold markers dropped,
    cut at its first full stop or colon)."""
    path = DOCS / f"{slug}.md"
    if not path.exists():
        return None
    found = _STATUS_ROW.search(path.read_text())
    if not found:
        return None
    text = found.group(1).replace("**", "")
    return re.split(r"(?<=[a-z\)])[:.;] ", text, maxsplit=1)[0].strip()


def checklist(session: Session) -> list[ChecklistRow]:
    platforms = {p.slug: p for p in session.scalars(select(Platform))}
    sources = dict(
        session.execute(
            select(Source.platform_id, func.count())
            .where(Source.active)
            .group_by(Source.platform_id)
        ).all()
    )
    ok_runs = (
        select(Run.source_id, func.max(Run.finished_at).label("last_ok"))
        .where(Run.status == "ok")
        .group_by(Run.source_id)
        .subquery()
    )
    open_jobs = (
        select(Posting.source_id, func.count().label("open"))
        .where(Posting.status == "open")
        .group_by(Posting.source_id)
        .subquery()
    )
    per_source = session.execute(
        select(
            Source.platform_id,
            Source.identifier,
            Source.company_name,
            ok_runs.c.last_ok,
            func.coalesce(open_jobs.c.open, 0),
        )  # fmt: skip
        .join(ok_runs, ok_runs.c.source_id == Source.id)
        .outerjoin(open_jobs, open_jobs.c.source_id == Source.id)
        .where(Source.active)
    ).all()
    by_platform: dict[int, list[Example]] = {}
    for platform_id, identifier, company, last_ok, open_count in per_source:
        by_platform.setdefault(platform_id, []).append(
            Example(identifier, company, open_count, last_ok)
        )

    rows = []
    for slug, entry in BY_SLUG.items():
        p = platforms.get(slug)
        examples = sorted(
            by_platform.get(p.id, []) if p else [], key=lambda e: (-e.open_jobs, e.identifier)
        )
        rows.append(
            ChecklistRow(
                slug=slug,
                name=entry.name,
                group=entry.group,
                status=doc_status(slug) or (p.build_status if p else "planned"),
                sources=sources.get(p.id, 0) if p else 0,
                sources_ok=len(examples),
                last_ok=max((e.last_ok for e in examples), default=None),
                open_jobs=sum(e.open_jobs for e in examples),
                examples=[e for e in examples if e.open_jobs][:EXAMPLES],
            )
        )
    return rows


def markdown(rows: list[ChecklistRow], generated: datetime) -> str:
    lines = [
        "# Coverage checklist",
        "",
        f"Exported from the index by `indexer export-checklist` on {generated:%Y-%m-%d %H:%M} UTC. "
        "Per platform: its status (from its docs page), sources, sources with a successful run, "
        "the last successful run, open jobs indexed, and up to three live examples. Every "
        "platform's page in `docs/connectors/` says what was verified and what wasn't.",
        "",
    ]
    totals = (sum(r.sources for r in rows), sum(r.open_jobs for r in rows))
    working = sum(1 for r in rows if r.sources_ok >= 3)
    some = sum(1 for r in rows if 0 < r.sources_ok < 3)
    lines += [
        f"**{working} of {len(rows)} platforms** have three or more sources with a successful run; "
        f"{some} more have one or two. {totals[0]:,} active sources, {totals[1]:,} open jobs.",
        "",
    ]
    for group, label in GROUPS.items():
        group_rows = [r for r in rows if r.group == group]
        if not group_rows:
            continue
        lines += [f"## {label}", "",
                  "| Platform | Status | Sources (ok) | Last ok run | Open jobs | Live examples |",
                  "| --- | --- | --- | --- | --- | --- |"]  # fmt: skip
        for r in group_rows:
            examples = (
                ", ".join(f"`{e.identifier}` ({e.open_jobs:,})" for e in r.examples) or "none yet"
            )
            last = f"{r.last_ok:%Y-%m-%d}" if r.last_ok else "never"
            name = f"[{r.name}](connectors/{r.slug}.md)"
            counts = f"{r.sources} ({r.sources_ok})"
            lines.append(
                f"| {name} | {_cell(r.status)} | {counts} | {last} | {r.open_jobs:,} | {examples} |"
            )
        lines.append("")
    return "\n".join(lines)


def _cell(text: str) -> str:
    return text.replace("|", "/").strip()
