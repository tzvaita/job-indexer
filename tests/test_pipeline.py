"""Runs in a row against a real Postgres: new, changed, unchanged, missing, failed, partial.

This is build step 1's "done when" check.
"""

from __future__ import annotations

import copy
import json
from collections import Counter
from pathlib import Path

import httpx
from sqlalchemy import select

from indexer.connectors.base import SourceRef
from indexer.db import session_scope
from indexer.models import Posting, PostingChange, Run, Source
from indexer.pipeline import run_source
from indexer.sources import upsert_source
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent / "fixtures"


def load(path: str):
    return json.loads((FIXTURES / path).read_text())


class FakeGreenhouse:
    """Serves a mutable Greenhouse board and counts requests per kind."""

    def __init__(self, jobs: list[dict]):
        self.jobs = jobs
        self.detail = load("greenhouse/discord_job_8917177002_pay.json")
        self.calls: Counter[str] = Counter()
        self.fail_list = False
        self.fail_detail_ids: set[str] = set()

    def handler(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.strip("/").split("/")  # v1 boards discord jobs [id]
        if len(parts) == 4:
            self.calls["list"] += 1
            if self.fail_list:
                return httpx.Response(503)
            return httpx.Response(200, json={"jobs": self.jobs, "meta": {"total": len(self.jobs)}})
        self.calls["detail"] += 1
        if parts[4] in self.fail_detail_ids:
            return httpx.Response(500)
        return httpx.Response(200, json=self.detail)

    def ctx(self) -> FetchContext:
        return FetchContext(
            user_agent="test",
            rate_per_host=0,
            backoff_base=0,
            max_attempts=1,
            transport=httpx.MockTransport(self.handler),
        )

    async def run(self, source_id: int):
        self.calls.clear()
        async with self.ctx() as ctx:
            return await run_source(source_id, ctx)


def add_source(platform: str, identifier: str, company: str | None = None) -> int:
    with session_scope() as session:
        return upsert_source(
            session, SourceRef(platform=platform, identifier=identifier), company_name=company
        )


def postings(source_id: int) -> dict[str, Posting]:
    with session_scope() as session:
        rows = session.scalars(select(Posting).where(Posting.source_id == source_id)).all()
        return {p.external_id: p for p in rows}


def changes() -> list[tuple[str, str, object, object]]:
    with session_scope() as session:
        rows = session.execute(
            select(
                Posting.external_id,
                PostingChange.field,
                PostingChange.old_value,
                PostingChange.new_value,
            )
            .join(Posting)
            .order_by(PostingChange.id)
        ).all()
        return [tuple(r) for r in rows]


async def test_runs_in_a_row_report_new_changed_unchanged(db: str) -> None:
    base = load("greenhouse/discord_jobs.json")["jobs"]
    a, b, c, d = (copy.deepcopy(j) for j in base[:4])
    board = FakeGreenhouse([a, b, c])
    source_id = add_source("greenhouse", "discord")

    # Run 1: everything is new; detail fetched once per job.
    r1 = await board.run(source_id)
    assert (r1.status, r1.new, r1.changed, r1.unchanged, r1.missing) == ("ok", 3, 0, 0, 0)
    assert board.calls == {"list": 1, "detail": 3}
    after1 = postings(source_id)
    assert set(after1) == {str(a["id"]), str(b["id"]), str(c["id"])}
    assert all(p.status == "open" and p.salary_min is not None for p in after1.values())

    # Run 2: same data. Nothing changes, no detail requests, only timestamps move.
    r2 = await board.run(source_id)
    assert (r2.status, r2.new, r2.changed, r2.unchanged, r2.missing) == ("ok", 0, 0, 3, 0)
    assert board.calls == {"list": 1}
    after2 = postings(source_id)
    for ext, p in after2.items():
        assert p.content_hash == after1[ext].content_hash
        assert p.first_seen_at == after1[ext].first_seen_at
        assert p.last_seen_at > after1[ext].last_seen_at
        assert p.salary_min == after1[ext].salary_min  # stored detail was reused
    assert changes() == []

    # Run 3: A retitled, B removed, D added, C untouched.
    a["title"] = "Senior " + a["title"]
    a["updated_at"] = "2026-11-13T09:00:00-05:00"
    board.jobs = [a, c, d]
    r3 = await board.run(source_id)
    assert (r3.status, r3.new, r3.changed, r3.unchanged, r3.missing) == ("ok", 1, 1, 1, 1)
    assert board.calls == {"list": 1, "detail": 2}  # A (listing changed) and D (new)
    after3 = postings(source_id)
    assert changes() == [(str(a["id"]), "title", base[0]["title"], a["title"])]
    pa, pb = after3[str(a["id"])], after3[str(b["id"])]
    assert pa.first_seen_at == after1[str(a["id"])].first_seen_at
    # B is missing: still open (closing is step 3), checked but not seen.
    assert pb.status == "open"
    assert pb.last_seen_at == after2[str(b["id"])].last_seen_at
    assert pb.last_checked_at > after2[str(b["id"])].last_checked_at

    with session_scope() as session:
        runs = session.scalars(select(Run).order_by(Run.id)).all()
        assert [
            (r.status, r.complete, r.seen_count, r.new_count, r.changed_count, r.missing_count)
            for r in runs
        ] == [
            ("ok", True, 3, 3, 0, 0),
            ("ok", True, 3, 0, 0, 0),
            ("ok", True, 3, 1, 1, 1),
        ]
        assert runs[0].field_coverage["title"] == 1.0
        assert runs[0].requests == 4 and runs[0].bytes > 0


async def test_failed_run_changes_nothing(db: str) -> None:
    board = FakeGreenhouse(copy.deepcopy(load("greenhouse/discord_jobs.json")["jobs"][:2]))
    source_id = add_source("greenhouse", "discord")
    await board.run(source_id)
    before = postings(source_id)

    board.fail_list = True
    result = await board.run(source_id)
    assert result.status == "failed" and result.error_class == "FetchError"

    after = postings(source_id)
    for ext, p in after.items():
        assert (p.last_seen_at, p.last_checked_at, p.status) == (
            before[ext].last_seen_at,
            before[ext].last_checked_at,
            "open",
        )
    with session_scope() as session:
        assert session.get(Source, source_id).consecutive_failures == 1
        last = session.scalars(select(Run).order_by(Run.id.desc())).first()
        assert (last.status, last.complete, last.missing_count) == ("failed", False, 0)

    board.fail_list = False
    await board.run(source_id)
    with session_scope() as session:
        assert session.get(Source, source_id).consecutive_failures == 0


async def test_detail_failure_is_partial_and_retried_next_run(db: str) -> None:
    jobs = copy.deepcopy(load("greenhouse/discord_jobs.json")["jobs"][:2])
    board = FakeGreenhouse(jobs)
    board.fail_detail_ids = {str(jobs[0]["id"])}
    source_id = add_source("greenhouse", "discord")

    r1 = await board.run(source_id)
    assert (r1.status, r1.new, r1.detail_failures) == ("partial", 2, 1)
    assert postings(source_id)[str(jobs[0]["id"])].salary_min is None  # saved without salary

    board.fail_detail_ids = set()
    r2 = await board.run(source_id)
    assert r2.status == "ok"
    assert board.calls == {"list": 1, "detail": 1}  # only the one that had no stored detail
    assert r2.changed == 1 and r2.unchanged == 1
    assert postings(source_id)[str(jobs[0]["id"])].salary_min is not None
    assert {c[1] for c in changes()} >= {"salary_min", "salary_max"}


async def test_lever_two_runs_and_workplace_change(db: str) -> None:
    jobs = load("lever/spotify_postings_sample.json")

    def handler(request: httpx.Request) -> httpx.Response:
        skip = int(request.url.params.get("skip", 0))
        return httpx.Response(200, json=jobs[skip : skip + 100])

    async def run(source_id: int):
        async with FetchContext(
            user_agent="t", rate_per_host=0, transport=httpx.MockTransport(handler)
        ) as ctx:
            return await run_source(source_id, ctx)

    source_id = add_source("lever", "spotify", company="Spotify")
    r1 = await run(source_id)
    assert (r1.status, r1.new, r1.unchanged) == ("ok", 5, 0)
    assert {p.company for p in postings(source_id).values()} == {"Spotify"}

    r2 = await run(source_id)
    assert (r2.status, r2.new, r2.changed, r2.unchanged) == ("ok", 0, 0, 5)

    jobs = copy.deepcopy(jobs)
    old = jobs[0]["workplaceType"]
    jobs[0]["workplaceType"] = "remote" if old != "remote" else "onsite"
    r3 = await run(source_id)
    assert (r3.changed, r3.unchanged) == (1, 4)
    assert changes() == [(jobs[0]["id"], "remote", old, jobs[0]["workplaceType"])]


async def test_placeholder_descriptions_are_invalid(db: str) -> None:
    jobs = copy.deepcopy(load("greenhouse/discord_jobs.json")["jobs"][:2])
    jobs[0]["content"] = (
        "&lt;p&gt;Lorem ipsum dolor sit amet, consectetur adipiscing elit.&lt;/p&gt;"
    )
    board = FakeGreenhouse(jobs)
    source_id = add_source("greenhouse", "discord")
    result = await board.run(source_id)
    assert (result.status, result.new, len(result.invalid)) == ("ok", 1, 1)
    assert result.invalid[0].errors == ["description: placeholder text"]
