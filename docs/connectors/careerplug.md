# CareerPlug

| | |
| --- | --- |
| Platform slug | `careerplug` |
| Family | Templated HTML |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/careerplug.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Jobs | `GET https://{company}.careerplug.com/jobs?page=N` | 30 a page; the paging links name the last page (74 for Crunch); every page before it must have jobs. |
| Job page | `GET …/jobs/{id}` | `JobPosting` JSON-LD. New and changed jobs only. |

**Identifier:** the subdomain. Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | the job id |
| everything else | JSON-LD |

## Known gaps

- **First runs cost a page per job.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/careerplug.yaml` (50)
- [x] Recorded fixtures (Bear's Fitness' list and a job, a synthetic gap test) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
