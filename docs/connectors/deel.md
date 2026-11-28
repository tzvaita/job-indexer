# Deel

| | |
| --- | --- |
| Platform slug | `deel` |
| Family | Structured data (list page + JSON-LD) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per host |
| Code | `indexer/connectors/deel.py` |
| Status | **Building** (2026-11-28): 50 companies seeded; dry runs valid; scheduled runs started 2026-11-28 |

## How it was reached

On 2026-11-22 only Deel's own (marketing) page was found. The **Common Crawl index** (`jobs.deel.com/*`) on 2026-11-28 gave 67 company slugs (Klarna, ByteBridge, Airbase, …); 50 of 58 tried had open jobs.

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `GET https://jobs.deel.com/{company}` | No `<a>` links (rendered by JavaScript); the jobs are in a JSON-LD `ItemList` (Klarna 80, ByteBridge 53), all on one page. |
| One job | `/{company}/job-details/{uuid}/overview` | `JobPosting` JSON-LD with place, salary and employment type. |
| Not found | the company page | HTTP 200 titled "Job Board Not Found" → `SourceNotFound`; a removed job: "Job Not Found", no JSON-LD → closed |

## Field mapping

All from JSON-LD. Company slugs are **case-sensitive** (`LANDIGlobal`); the connector takes the case from the source URL, since identifiers are stored lower-case.

## Known gaps

- 8 of the 58 candidates had no open jobs (left out).

## Done checklist

- [x] At least three sources from different employers or boards (`seeds/deel.yaml`)
- [x] Recorded fixtures and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
