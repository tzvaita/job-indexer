"""Connector base class and the types connectors exchange with the pipeline."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from indexer.records import JobRecord
from indexer.transport import FetchContext


class IncompleteRun(Exception):
    """The job list could not be read in full. The run must not close anything."""


class SourceNotFound(Exception):
    """The platform says this employer or board does not exist (for example HTTP 404)."""


@dataclass(frozen=True)
class SourceRef:
    platform: str
    identifier: str
    url: str | None = None
    company_name: str | None = None


@dataclass
class RawJob:
    """One posting as the platform returned it, before normalising."""

    source: SourceRef
    external_id: str
    data: dict[str, Any]
    detail: dict[str, Any] | None = None


@dataclass(frozen=True)
class Transport:
    client: Literal["http", "fingerprint", "browser"] = "http"
    proxy: Literal["datacenter", "residential"] | None = None
    rate_per_host: float = 2.0

    @property
    def rung(self) -> int:
        if self.client == "browser":
            return 5
        if self.proxy == "residential":
            return 4
        if self.proxy == "datacenter":
            return 3
        return 2 if self.client == "fingerprint" else 1

    def with_overrides(self, *overrides: dict | None) -> Transport:
        """This transport with settings from configuration applied in order (the platform's,
        then the source's): `{"client": "fingerprint"}`, `{"rate_per_host": 0.5}`. A person
        sets these after an alert; nothing changes them automatically (CLAUDE.md section 7)."""
        fields = {"client": self.client, "proxy": self.proxy, "rate_per_host": self.rate_per_host}
        for override in overrides:
            for key, value in (override or {}).items():
                if key in fields and value is not None:
                    fields[key] = value
        if fields["client"] not in ("http", "fingerprint", "browser"):
            raise ValueError(f"unknown transport client {fields['client']!r}")
        return Transport(**fields)


class Connector(ABC):
    platform: ClassVar[str]
    name: ClassVar[str]
    kind: ClassVar[Literal["ats", "board"]] = "ats"
    family: ClassVar[str]
    # Fields beyond the required ones that this platform can supply.
    provides: ClassVar[dict[str, bool]] = {}
    transport: ClassVar[Transport] = Transport()
    # Whether fetch_detail adds anything; the pipeline skips it when False.
    has_detail: ClassVar[bool] = False

    @abstractmethod
    def detect(self, url: str) -> SourceRef | None:
        """Recognise a career-page URL and return the source identifier."""

    @abstractmethod
    def list_jobs(self, source: SourceRef, ctx: FetchContext) -> AsyncIterator[RawJob]:
        """Yield every open job. Raise IncompleteRun if any listing page fails."""

    async def fetch_detail(self, raw: RawJob, ctx: FetchContext) -> RawJob:
        """Optional: fetch extra fields for one job. Only called for new or changed postings."""
        return raw

    def is_gone(self, raw: RawJob) -> bool:
        """Optional: whether the job's own page says it is over although it is still
        listed (CLAUDE.md section 8, rule 4: a past `validThrough`, removed `JobPosting`
        markup, a 404 or 410). Such a job counts as missing, so the usual closure rules
        (two clean runs in a row) apply to it. Called after the detail is known, fresh or
        stored."""
        return False

    @abstractmethod
    def normalise(self, raw: RawJob) -> JobRecord:
        """Map platform fields to the standard record."""
