"""Polymer connector against responses recorded live on 2026-11-28 (Return: 18 jobs;
Pirate Wires: 7, one remote with no place; an unknown organisation)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from indexer.connectors.base import SourceRef
from indexer.connectors.polymer import PolymerConnector, _remote
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS, RemoteStatus
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "polymer"
polymer = PolymerConnector()


def load(name: str):
    return json.loads((FIXTURES / name).read_text())


def ctx_for(slug: str, *, pages: int | None = None) -> FetchContext:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        parts = request.url.path.strip("/").split("/")  # v1 hire organizations X jobs [id]
        calls.append(
            request.url.path + (f"?{request.url.query.decode()}" if request.url.query else "")
        )
        if parts[3] != slug:
            return httpx.Response(422, json=load("not_found.json"))
        if len(parts) == 5:
            body = load(f"{slug}_list.json")
            if pages is not None:  # pretend the API reported more pages than it served
                body["meta"]["total"] = pages
            return httpx.Response(200, json=body)
        detail = FIXTURES / f"{slug}_{parts[5]}.json"
        if not detail.exists():  # one detail per board recorded: serve it for any id
            detail = next(FIXTURES.glob(f"{slug}_[0-9]*.json"))
        return httpx.Response(200, json=json.loads(detail.read_text()))

    ctx = FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                       transport=httpx.MockTransport(handler))  # fmt: skip
    ctx.calls = calls  # type: ignore[attr-defined]
    return ctx


def test_detect() -> None:
    ref = polymer.detect("https://jobs.polymer.co/Return/41931")
    assert ref is not None and (ref.identifier, ref.url) == (
        "return",
        "https://jobs.polymer.co/return",
    )
    api = polymer.detect("https://api.polymer.co/v1/hire/organizations/eli/jobs")
    assert api is not None and api.identifier == "eli"
    for other in ("https://jobs.polymer.co/", "https://jobs.polymer.co/robots.txt",
                  "https://jobs.polymer.co/applicant-tracking-for-startups",
                  "https://www.polymer.co/pricing", "https://jobs.lever.co/eli"):  # fmt: skip
        assert polymer.detect(other) is None, other


async def test_list_and_job_fields() -> None:
    source = SourceRef("polymer", "return", company_name="Return")
    async with ctx_for("return") as ctx:
        result = await dry_run(polymer, source, ctx, limit=3)
    assert result.status == "ok" and result.listed == 18 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    assert ctx.calls[0] == "/v1/hire/organizations/return/jobs?page=1"
    r = next(r for r in result.records if r.external_id == "41931")
    assert r.title == "BESS Asset Manager"
    assert r.location == "Amsterdam, NL" and r.remote == RemoteStatus.HYBRID
    assert r.source_url == r.apply_url == "https://jobs.polymer.co/return/41931"
    assert r.company == "Return" and r.posted_at is not None
    assert len(r.description_text) > 200


async def test_a_remote_job_without_a_place() -> None:
    source = SourceRef("polymer", "pirate-wires", company_name="Pirate Wires")
    async with ctx_for("pirate-wires") as ctx:
        result = await dry_run(polymer, source, ctx)
    assert result.status == "ok" and result.listed == 7 and not result.invalid
    staff = next(r for r in result.records if r.external_id == "35050")
    assert staff.location == "Remote" and staff.remote == RemoteStatus.REMOTE


async def test_missing_pages_fail_the_run() -> None:
    # meta.total counts pages on this endpoint; a page short means an incomplete run.
    source = SourceRef("polymer", "return")
    async with ctx_for("return", pages=2) as ctx:
        result = await dry_run(polymer, source, ctx, limit=1)
    assert result.status == "failed" and result.error_class == "IncompleteRun"


async def test_an_unknown_organisation_is_not_found() -> None:
    async with ctx_for("return") as ctx:
        result = await dry_run(polymer, SourceRef("polymer", "warmly"), ctx)
    assert result.status == "failed" and result.error_class == "SourceNotFound"


def test_remote_labels() -> None:
    assert _remote("No remote") == RemoteStatus.ONSITE
    assert _remote("Hybrid") == RemoteStatus.HYBRID
    assert _remote("Remote") == _remote("Remote friendly") == RemoteStatus.REMOTE
    assert _remote(None) is None
