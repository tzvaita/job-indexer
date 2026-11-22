# Hireology

| | |
| --- | --- |
| Platform slug | `hireology` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `hireology.com` |
| Code | `indexer/connectors/hireology.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Jobs | `GET https://api.hireology.com/v2/public/careers/{slug}?page=N&page_size=100` | `data`, `count`, `page`: each job with its full description, locations, remote and hybrid flags, employment status, compensation, created date, organisation, career-site URL. The run fails unless the rows served reach `count`. |
| Unknown | the jobs API | `404` |

**Identifier:** the careers slug (`{slug}.hireology.careers`). The API lead came from OpenPostings' Hireology module (facts only). Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | `id` |
| `title` | `name` |
| `company` | `organization.name` |
| `description_html` | `job_description` |
| `location` | `locations[]` city, state |
| `source_url / apply_url` | `career_site_url` |
| `salary` | `compensation`: a range or a single amount, with `comp_period` |
| `employment_type` | `employment_status` ("Full Time - salary") |
| `remote` | `remote`, `hybrid` |
| `posted_at` | `created_at` |

Only jobs with status `Open` are kept.

## Known gaps

- **No currency** in the compensation.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/hireology.yaml` (50)
- [x] Recorded fixtures (Flex HR's 17 jobs) and tests, including paging and a lost page
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
