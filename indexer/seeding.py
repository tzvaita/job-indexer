"""Load seeds/<platform>.yaml into the platforms and sources tables."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path

import yaml

from indexer.connectors.base import SourceRef
from indexer.db import session_scope
from indexer.sources import jittered_first_run, sync_catalogue, upsert_platform, upsert_source


def seed_database(files: Iterable[Path]) -> Iterator[tuple[Path, tuple[int, int]]]:
    """Add any missing catalogue platforms, then upsert each file's sources.

    Seed file shape:

    platform: greenhouse
    sources:
      - identifier: discord
        company_name: Discord
        url: https://job-boards.greenhouse.io/discord   # optional
    """
    with session_scope() as session:
        sync_catalogue(session)
    for path in files:
        data = yaml.safe_load(path.read_text()) or {}
        platform = data["platform"]
        count = 0
        with session_scope() as session:
            upsert_platform(session, platform)
            for entry in data.get("sources") or []:
                ref = SourceRef(platform=platform, identifier=str(entry["identifier"]))
                upsert_source(
                    session,
                    ref,
                    company_name=entry.get("company_name"),
                    url=entry.get("url"),
                    first_run_at=jittered_first_run(),  # new sources only; spread over 12h
                )
                count += 1
        yield path, (1, count)
