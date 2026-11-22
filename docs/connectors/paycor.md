# Paycor

| | |
| --- | --- |
| Platform slug | `paycor` |
| Family | Templated HTML |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/paycor.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Careers home | `GET https://recruitingbypaycor.com/career/CareerHome.action?clientId={32 hex}` | Every open job on one page (93 on the largest seen): `JobIntroduction.action?…&id=` links with title and place. |
| Job page | `GET …/JobIntroduction.action?clientId=&id=&lang=en` | No JSON-LD; labelled cells `#gnewtonJobPosition`, `#gnewtonJobLocationInfo`, `#gnewtonJobID`, `#gnewtonJobDescriptionText`. New and changed jobs only. |

**Identifier:** the client id. Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | `id` in the job link |
| `title` | Position cell, else the link |
| `company` | the source row |
| `description_html` | the description cell |
| `location` | the location cell, else the list row |
| `requisition_id` | "Job Id" |
| `source_url / apply_url` | the job page |

## Known gaps

- **No dates, type or pay** on the pages.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/paycor.yaml` (50)
- [x] Recorded fixtures (VISIT FLORIDA's home and a job) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
