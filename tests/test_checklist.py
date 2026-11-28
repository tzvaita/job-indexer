"""The coverage checklist: statuses from the docs pages, counts from the index."""

from __future__ import annotations

from datetime import UTC, datetime

from indexer.checklist import checklist, doc_status, markdown
from indexer.db import session_scope
from tests.test_pipeline import FakeGreenhouse, add_source, load


def test_status_comes_from_the_docs_page() -> None:
    assert doc_status("jobboardfire") == "Blocked (checked 2026-11-22 and 2026-11-28)"
    assert doc_status("no-such-platform") is None


async def test_checklist_counts_and_markdown(db: str) -> None:
    board = FakeGreenhouse(load("greenhouse/discord_jobs.json")["jobs"][:4])
    await board.run(add_source("greenhouse", "discord", "Discord"))
    with session_scope() as session:
        rows = checklist(session)
    assert len(rows) == 78
    gh = next(r for r in rows if r.slug == "greenhouse")
    assert (gh.sources, gh.sources_ok, gh.open_jobs) == (1, 1, 4)
    assert [e.identifier for e in gh.examples] == ["discord"]
    text = markdown(rows, datetime(2026, 11, 22, tzinfo=UTC))
    assert "| [Greenhouse](connectors/greenhouse.md) |" in text
    assert "`discord` (4)" in text
