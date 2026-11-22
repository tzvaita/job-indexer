# Rival (SilkRoad)

| | |
| --- | --- |
| Platform slug | `rival` |
| Family | Templated HTML |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/rival.py` |
| Status | **Building**: 22 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Careers | `GET https://jobs.silkroad.com/{company}/Careers?page=N` | 25 a page; the paging buttons (`data-href`) name the last page; every page before it must have jobs. |
| Job page | `GET …/Careers/jobs/{id}` | `JobPosting` JSON-LD. New and changed jobs only. |

**Identifier:** the company key (the site ignores its case). The list had 41 employers; 22 had jobs. Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | the job id in the link |
| everything else | JSON-LD, including `identifier` as the requisition id and `baseSalary` |

## Known gaps

- **Small list:** 22 employers is all OpenPostings had with jobs.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/rival.yaml` (22)
- [x] Recorded fixtures (Cameron University's two pages and a job) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
