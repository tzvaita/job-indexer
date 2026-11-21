"""Change detection: map a JobRecord to posting columns, hash them, diff them."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from indexer.records import JobRecord

# Posting columns that come from the record. All of them feed the content hash.
TRACKED_FIELDS = (
    "title",
    "company",
    "description_html",
    "description_text",
    "location",
    "locations",
    "source_url",
    "apply_url",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "salary_raw",
    "employment_type",
    "remote",
    "posted_at",
    "requisition_id",
)
# description_text is derived from description_html, so a change row for it adds nothing.
LOGGED_FIELDS = tuple(f for f in TRACKED_FIELDS if f != "description_text")

_CENT = Decimal("0.01")


def record_columns(record: JobRecord) -> dict[str, Any]:
    salary = record.salary
    return {
        "title": record.title,
        "company": record.company,
        "description_html": record.description_html,
        "description_text": record.description_text,
        "location": record.location,
        "locations": list(record.locations),
        "source_url": record.source_url,
        "apply_url": record.apply_url,
        "salary_min": salary.min if salary else None,
        "salary_max": salary.max if salary else None,
        "salary_currency": salary.currency if salary else None,
        "salary_period": salary.period.value if salary and salary.period else None,
        "salary_raw": salary.raw if salary else None,
        "employment_type": record.employment_type.value if record.employment_type else None,
        "remote": record.remote.value if record.remote else None,
        "posted_at": record.posted_at,
        "requisition_id": record.requisition_id,
    }


def comparable(value: Any) -> Any:
    """A JSON-safe form that is equal for equal values, whichever side they came from.

    The database hands back Decimal('200000.00') and UTC datetimes; the record has
    Decimal('200000') and the platform's own offset. Both must compare equal.
    """
    if isinstance(value, Decimal):
        return str(value.quantize(_CENT))
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, list | tuple):
        return [comparable(v) for v in value]
    if isinstance(value, dict):
        return {k: comparable(v) for k, v in value.items()}
    return value


def content_hash(columns: dict[str, Any]) -> str:
    payload = {name: comparable(columns.get(name)) for name in TRACKED_FIELDS}
    return _sha256(payload)


def listing_hash(data: dict[str, Any]) -> str:
    """Hash of the platform's listing payload; equal means detail can be reused."""
    return _sha256(data)


def changed_fields(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    return [f for f in LOGGED_FIELDS if comparable(old.get(f)) != comparable(new.get(f))]


def _sha256(obj: Any) -> str:
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()
