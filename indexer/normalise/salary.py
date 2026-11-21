"""Salary helpers."""

from __future__ import annotations

import re
from decimal import Decimal

from indexer.records import Salary, SalaryPeriod

_PERIOD_PATTERNS = [
    (SalaryPeriod.HOUR, re.compile(r"\b(hour|hourly|hrly|per hr|/hr)\b", re.IGNORECASE)),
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


_SYMBOLS = {"€": "EUR", "£": "GBP", "₹": "INR", "¥": "JPY"}
_CODES = re.compile(
    r"\b(USD|EUR|GBP|CAD|AUD|NZD|CHF|SEK|NOK|DKK|PLN|CZK|INR|JPY|SGD|HKD|ZAR|BRL|MXN|AED)\b",
    re.IGNORECASE,
)
_AMOUNT = re.compile(r"(\d{1,3}(?:[,\s]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*([kK])?\b")


def parse_salary_text(text: str | None, *, dollar_currency: str | None = None) -> Salary | None:
    """A Salary from short text like "$25 – $35 / hour" or "€38k - €55k per year".

    Reads at most two amounts (min and max; one amount is both). Returns a raw-only
    Salary when the text has no amounts or more than two. `$` alone doesn't say which
    dollar: it becomes `dollar_currency` when the caller knows (e.g. a US job), else
    the currency stays empty.
    """
    if not text or not text.strip():
        return None
    raw = " ".join(text.split())
    amounts = []
    for number, thousands in _AMOUNT.findall(raw):
        value = Decimal(number.replace(",", "").replace(" ", ""))
        amounts.append(value * 1000 if thousands else value)
    code = _CODES.search(raw)
    currency = code.group(1).upper() if code else None
    if currency is None:
        currency = next((c for s, c in _SYMBOLS.items() if s in raw), None)
    if currency is None and "$" in raw:
        currency = dollar_currency
    if not amounts or len(amounts) > 2:
        return Salary(raw=raw)
    return Salary(
        min=min(amounts),
        max=max(amounts),
        currency=currency,
        period=guess_period(raw),
        raw=raw,
    )
