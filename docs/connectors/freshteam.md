# Freshteam

| | |
| --- | --- |
| Platform slug | `freshteam` |
| Family | Templated HTML |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/freshteam.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Careers page | `GET https://{company}.freshteam.com/jobs` | Server-rendered; links every open job (`/jobs/{code}/{slug}`). No paging. |
| Job page | `GET …/jobs/{code}/{slug}` | `JobPosting` JSON-LD. New and changed jobs only. |
| Unknown | the careers page | `200` with "We couldn't find …": treated as not found |

**Identifier:** the Freshteam subdomain. Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | the job code in the link |
| `title, company, description, location, posted_at, employment_type` | JSON-LD |
| `remote` | JSON-LD `jobLocationType`, else its `remote` flag |
| `source_url / apply_url` | the job page |

## Known gaps

- **First runs cost a page per job.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/freshteam.yaml` (50)
- [x] Recorded fixtures (Maxen Technologies' list and a job, the unknown-company page) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
