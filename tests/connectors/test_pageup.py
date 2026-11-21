"""PageUp connector against RSS feeds recorded live on 2026-11-21 (client 1058: Enerveo;
client 1220: Adelaide University)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from indexer.connectors.base import SourceRef
from indexer.connectors.pageup import PageUpConnector, _places
from indexer.pipeline import dry_run
from indexer.records import REQUIRED_FIELDS
from indexer.transport import FetchContext

FIXTURES = Path(__file__).parent.parent / "fixtures" / "pageup"
pageup = PageUpConnector()


def ctx_for(client: str | None) -> FetchContext:
    def handler(request: httpx.Request) -> httpx.Response:
        if client is None:
            return httpx.Response(404, text="Not Found")
        return httpx.Response(200, text=(FIXTURES / f"{client}.rss").read_text())

    return FetchContext(user_agent="t", rate_per_host=0, backoff_base=0, max_attempts=1,
                        transport=httpx.MockTransport(handler))  # fmt: skip


@pytest.mark.parametrize(
    ("url", "identifier"),
    [("https://careers.pageuppeople.com/1220/cw/en/listing/", "1220/cw/en"),
     ("https://careers.pageuppeople.com/1129/cw/en-us/job/123", "1129/cw/en-us")],
)  # fmt: skip
def test_detect(url: str, identifier: str) -> None:
    ref = pageup.detect(url)
    assert ref is not None and ref.identifier == identifier


def test_detect_rejects() -> None:
    assert pageup.detect("https://careers.pageuppeople.com/") is None
    assert pageup.detect("https://www.pageuppeople.com/1220/cw/en") is None


def test_places() -> None:
    assert _places("England|Newcastle Upon Tyne") == ["Newcastle Upon Tyne, England"]
    assert _places("Work Location/s (Visible)|Adelaide CBD") == ["Adelaide CBD"]
    assert _places("Australia|Perth,Australia|Broome") == ["Perth, Australia", "Broome, Australia"]
    assert _places("Head Office, Canberra") == ["Head Office, Canberra"]


async def test_enerveo_feed() -> None:
    async with ctx_for("1058") as ctx:
        result = await dry_run(
            pageup, SourceRef("pageup", "1058/cw/en", company_name="Enerveo"), ctx
        )
    assert result.status == "ok" and len(result.records) == 7 and not result.invalid
    assert all(result.coverage()[f] == 1.0 for f in REQUIRED_FIELDS)
    r = next(r for r in result.records if r.external_id == "495690")
    assert r.title == "Highways Lighting Operative"
    assert r.company == "Enerveo"
    assert r.location == "Newcastle Upon Tyne, England"
    assert r.employment_type == "full_time"  # "Permanent - Full Time"
    assert r.requisition_id == "495690"
    assert r.posted_at is not None and r.posted_at.date().isoformat() == "2026-10-07"
    assert r.apply_url.startswith("https://secure.dc3.pageuppeople.com/apply/1058/")
    assert "Embark on a Journey with Enerveo" in r.description_text


async def test_adelaide_labels_and_unknown_client() -> None:
    async with ctx_for("1220") as ctx:
        result = await dry_run(pageup, SourceRef("pageup", "1220/cw/en"), ctx)
    assert len(result.records) == 28
    assert all(not r.location.startswith("Work Location") for r in result.records)

    async with ctx_for(None) as ctx:
        missing = await dry_run(pageup, SourceRef("pageup", "99999/cw/en"), ctx)
    assert missing.status == "failed" and missing.error_class == "SourceNotFound"
