"""Employment type from free text (Lever "commitment", JSON-LD employmentType, ...)."""

from __future__ import annotations

import re

from indexer.records import EmploymentType

# Checked in order; the first match wins.
_RULES = [
    (
        EmploymentType.INTERNSHIP,
        re.compile(r"intern|co-?op|trainee|apprentic|werkstudent|working[\s_-]?student", re.I),
    ),
    (EmploymentType.PART_TIME, re.compile(r"part[\s_-]?time|teilzeit", re.I)),
    # A fixed-term contract is temporary employment, not contracting work.
    (EmploymentType.TEMPORARY, re.compile(r"fixed[\s_-]?term|befristet", re.I)),
    (EmploymentType.CONTRACT, re.compile(r"contract|freelance|contractor", re.I)),
    (
        EmploymentType.TEMPORARY,
        re.compile(r"temp|fixed[\s_-]?term|short[\s_-]?term|seasonal|befristet", re.I),
    ),
    (EmploymentType.FULL_TIME, re.compile(r"full[\s_-]?time|permanent|regular|vollzeit", re.I)),
]


def employment_type(value: str | None) -> EmploymentType | None:
    """Map a platform's label to EmploymentType. Unrecognised labels become OTHER; empty, None."""
    if not value or not value.strip():
        return None
    for kind, pattern in _RULES:
        if pattern.search(value):
            return kind
    return EmploymentType.OTHER
