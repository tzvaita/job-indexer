"""Shared JobPosting JSON-LD reader."""

from __future__ import annotations

from decimal import Decimal

from indexer.normalise import jsonld

PAGE = """
<html><head>
<script type="application/ld+json">{"@type": "Organization", "name": "Acme"}</script>
<script type="application/ld+json">
{"@context": "https://schema.org", "@graph": [
  {"@type": "BreadcrumbList"},
  {"@type": ["JobPosting"], "title": "Welder",
   "hiringOrganization": {"@type": "Organization", "name": "  Acme   Ltd "},
   "jobLocation": [{"@type": "Place", "address": {"addressLocality": "Leeds",
                    "addressRegion": "West Yorkshire", "addressCountry": {"name": "GB"}}},
                   {"@type": "Place", "address": "Remote, UK"}],
   "jobLocationType": "TELECOMMUTE",
   "employmentType": ["PART_TIME", "CONTRACTOR"],
   "datePosted": "2026-11-02",
   "baseSalary": {"@type": "MonetaryAmount", "currency": "gbp",
                  "value": {"@type": "QuantitativeValue", "minValue": 30000,
                            "maxValue": "35000", "unitText": "YEAR"}},}
]}
</script>
<script type="application/ld+json">not json at all</script>
</head></html>
"""


def test_reads_postings_in_graphs_lists_and_tolerates_bad_blocks() -> None:
    [posting] = jsonld.job_postings(PAGE)
    assert posting["title"] == "Welder"
    assert jsonld.company_name(posting) == "Acme Ltd"
    assert jsonld.locations(posting) == ["Leeds, West Yorkshire, GB", "Remote, UK"]
    assert jsonld.remote_status(posting) == "remote"
    assert jsonld.job_employment_type(posting) == "part_time"
    assert jsonld.parse_date(posting["datePosted"]).isoformat() == "2026-11-02T00:00:00+00:00"
    salary = jsonld.salary(posting)
    assert (salary.min, salary.max, salary.currency, salary.period) == (
        Decimal("30000"),
        Decimal("35000"),
        "GBP",
        "year",
    )


def test_no_postings() -> None:
    assert jsonld.job_postings("<html><body>nothing</body></html>") == []
    assert jsonld.salary({"baseSalary": {"currency": "EUR", "value": {}}}) is None
