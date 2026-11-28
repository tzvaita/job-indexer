"""Load seeds/<platform>.yaml into the platforms and sources tables."""

from __future__ import annotations

import csv
import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from indexer.connectors.base import SourceRef
from indexer.db import session_scope
from indexer.models import Platform, Source
from indexer.sources import jittered_first_run, sync_catalogue, upsert_platform, upsert_source


def seed_database(files: Iterable[Path]) -> Iterator[tuple[Path, tuple[int, int]]]:
    """Add any missing catalogue platforms, then upsert each file's sources.

    Seed file shape:

    platform: greenhouse
    sources:
      - identifier: discord
        company_name: Discord
        url: https://job-boards.greenhouse.io/discord   # optional
        refresh_hours: 72                                # optional
        transport: {client: browser}                     # optional, this source only

    An optional top-level `transport: {client: fingerprint}` is the platform's transport
    override (a person's decision after blocks, CLAUDE.md section 7), kept in the file so a
    fresh install starts with it. Without it, an override set in the database is left alone.
    A source's own `transport:` works the same way for that source.
    """
    with session_scope() as session:
        sync_catalogue(session)
    for path in files:
        data = yaml.safe_load(path.read_text()) or {}
        platform = data["platform"]
        count = 0
        with session_scope() as session:
            platform_id = upsert_platform(session, platform)
            if data.get("transport"):
                set_platform_override(session, platform_id, data["transport"])
            for entry in data.get("sources") or []:
                ref = SourceRef(platform=platform, identifier=str(entry["identifier"]))
                source_id = upsert_source(
                    session,
                    ref,
                    company_name=entry.get("company_name"),
                    url=entry.get("url"),
                    first_run_at=jittered_first_run(),  # new sources only; spread over 12h
                )
                if entry.get("transport"):
                    _check_override(entry["transport"])
                    session.get(Source, source_id).transport_override = dict(entry["transport"])
                if entry.get("refresh_hours"):
                    # For large boards whose full read takes longer than the default 12h
                    # interval allows for (CLAUDE.md section 8, scheduling).
                    session.get(Source, source_id).refresh_interval_s = int(
                        float(entry["refresh_hours"]) * 3600
                    )
                count += 1
        yield path, (1, count)


def _check_override(override: dict[str, Any]) -> None:
    unknown = set(override) - {"client", "rate_per_host"}
    if unknown:
        raise ValueError(f"unknown transport settings {sorted(unknown)}")


def set_platform_override(session: Any, platform_id: int, override: dict[str, Any]) -> None:
    _check_override(override)
    platform = session.get(Platform, platform_id)
    platform.transport = {**(platform.transport or {}), "override": dict(override)}


SAMPLE_SIZE = 3  # postings per candidate that are normalised and validated


def keep(c: CandidateResult) -> bool:
    return c.status != "failed" and c.listed > 0 and c.valid > 0


@dataclass
class CandidateResult:
    identifier: str
    company_name: str | None
    url: str | None
    status: str
    listed: int
    valid: int
    invalid: int
    error: str | None


def read_candidates(path: Path) -> list[dict[str, str]]:
    """Rows from an employer list CSV with columns name, slug, url (ats-scrapers format)."""
    with path.open(newline="", encoding="utf-8") as fh:
        return [row for row in csv.DictReader(fh) if (row.get("slug") or "").strip()]


async def check_candidates(
    platform: str,
    rows: list[dict[str, str]],
    *,
    want: int,
    max_tries: int,
    make_ctx: Callable[[], Any],
    on_result: Callable[[CandidateResult], None] | None = None,
) -> list[CandidateResult]:
    """Dry-run candidates until `want` of them list jobs that pass validation.

    Each candidate costs its listing requests plus detail requests for a sample of
    SAMPLE_SIZE postings (validation needs the detail on some platforms).
    """
    from indexer.connectors import get_connector
    from indexer.pipeline import dry_run

    connector = get_connector(platform)
    results: list[CandidateResult] = []
    found = 0
    for row in rows[:max_tries]:
        if found >= want:
            break
        ref = connector.detect(row.get("url") or "") or SourceRef(
            platform=platform, identifier=row["slug"].strip().lower()
        )
        ref = SourceRef(platform, ref.identifier, ref.url, (row.get("name") or "").strip() or None)
        try:
            async with make_ctx() as ctx:
                result = await dry_run(connector, ref, ctx, limit=SAMPLE_SIZE)
        except Exception as exc:  # one odd candidate must not stop the search
            item = CandidateResult(
                identifier=ref.identifier,
                company_name=ref.company_name,
                url=ref.url,
                status="failed",
                listed=0,
                valid=0,
                invalid=0,
                error=f"{type(exc).__name__}: {exc}"[:120],
            )
            results.append(item)
            if on_result:
                on_result(item)
            continue
        item = CandidateResult(
            identifier=ref.identifier,
            company_name=ref.company_name,
            url=ref.url,
            status=result.status,
            listed=result.listed,
            valid=len(result.records),  # of the sample
            invalid=len(result.invalid),
            error=result.error_class,
        )
        results.append(item)
        if keep(item):
            found += 1
        if on_result:
            on_result(item)
    return results


def write_seed_file(
    path: Path, platform: str, kept: list[CandidateResult], header: list[str]
) -> int:
    """Merge kept candidates into seeds/<platform>.yaml; existing entries stay first."""
    existing: list[dict[str, Any]] = []
    transport: dict[str, Any] | None = None
    if path.exists():
        data = yaml.safe_load(path.read_text()) or {}
        existing = data.get("sources") or []
        transport = data.get("transport")
    have = {str(e["identifier"]).lower() for e in existing}
    added = 0
    lines = [f"# {h}" for h in header] + [f"platform: {platform}"]
    if transport:
        items = ", ".join(f"{k}: {_yaml_scalar(v)}" for k, v in transport.items())
        lines.append(f"transport: {{{items}}}")
    lines.append("sources:")
    for e in existing:
        lines.append(f"  - identifier: {_yaml_str(e['identifier'])}")
        if e.get("company_name"):
            lines.append(f"    company_name: {_yaml_str(e['company_name'])}")
        if e.get("url"):
            lines.append(f"    url: {_yaml_str(e['url'])}")
        if e.get("refresh_hours"):
            lines.append(f"    refresh_hours: {e['refresh_hours']}")
        if e.get("transport"):
            items = ", ".join(f"{k}: {_yaml_scalar(v)}" for k, v in e["transport"].items())
            lines.append(f"    transport: {{{items}}}")
    for c in kept:
        if c.identifier in have:
            continue
        have.add(c.identifier)
        added += 1
        lines.append(f"  - identifier: {_yaml_str(c.identifier)}  # {c.listed} jobs")
        if c.company_name:
            lines.append(f"    company_name: {_yaml_str(c.company_name)}")
        if c.url:
            lines.append(f"    url: {_yaml_str(c.url)}")
    path.write_text("\n".join(lines) + "\n")
    return added


def _yaml_str(value: Any) -> str:
    return json.dumps(str(value), ensure_ascii=False)  # JSON strings are valid YAML


def _yaml_scalar(value: Any) -> str:
    return str(value) if isinstance(value, int | float) else _yaml_str(str(value))
