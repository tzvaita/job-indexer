"""The standard job record every connector normalises into."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _non_blank(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


def _http_url(value: str) -> str:
    value = _non_blank(value)
    if not value.startswith(("http://", "https://")):
        raise ValueError("must be an http(s) URL")
    return value


NonBlank = Annotated[str, AfterValidator(_non_blank)]
HttpUrl = Annotated[str, AfterValidator(_http_url)]

REQUIRED_FIELDS = (
    "title",
    "company",
    "description_html",
    "description_text",
    "location",
    "source_url",
    "apply_url",
)
OPTIONAL_FIELDS = ("salary", "employment_type", "remote", "posted_at", "requisition_id")


class SalaryPeriod(StrEnum):
    HOUR = "hour"
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


class EmploymentType(StrEnum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    TEMPORARY = "temporary"
    INTERNSHIP = "internship"
    OTHER = "other"


class RemoteStatus(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"


class Salary(BaseModel):
    model_config = ConfigDict(frozen=True)

    min: Decimal | None = None
    max: Decimal | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    period: SalaryPeriod | None = None
    raw: str | None = None


class JobRecord(BaseModel):
    """One normalised posting from one source."""

    model_config = ConfigDict(frozen=True)

    # Identity within the source.
    external_id: NonBlank

    # Required.
    title: NonBlank
    company: NonBlank
    description_html: NonBlank
    description_text: NonBlank
    location: NonBlank
    source_url: HttpUrl
    apply_url: HttpUrl

    # Every location the posting lists (some postings have several).
    locations: list[str] = Field(default_factory=list)

    # When the platform provides them.
    salary: Salary | None = None
    employment_type: EmploymentType | None = None
    remote: RemoteStatus | None = None
    posted_at: datetime | None = None
    requisition_id: str | None = None

    def filled(self, field_name: str) -> bool:
        value = getattr(self, field_name)
        return value is not None and value != "" and value != []
