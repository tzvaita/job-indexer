"""Salary helpers."""

from __future__ import annotations

import re

from indexer.records import SalaryPeriod

_PERIOD_PATTERNS = [
    (SalaryPeriod.HOUR, re.compile(r"\b(hour|hourly|per hr|/hr)\b", re.IGNORECASE)),
    (SalaryPeriod.DAY, re.compile(r"\b(day|daily|per diem)\b", re.IGNORECASE)),
    (SalaryPeriod.WEEK, re.compile(r"\b(week|weekly)\b", re.IGNORECASE)),
    (SalaryPeriod.MONTH, re.compile(r"\b(month|monthly)\b", re.IGNORECASE)),
    (SalaryPeriod.YEAR, re.compile(r"\b(year|yearly|annual|annually|annum|/yr)\b", re.IGNORECASE)),
]


def guess_period(*texts: str | None) -> SalaryPeriod | None:
    """Period stated in free text, or None. Only returns a value when exactly one period matches."""
    found = {
        period
        for period, pattern in _PERIOD_PATTERNS
        for text in texts
        if text and pattern.search(text)
    }
    return found.pop() if len(found) == 1 else None
