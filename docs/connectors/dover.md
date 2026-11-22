# Dover

| | |
| --- | --- |
| Platform slug | `dover` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/dover.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Company | `GET https://app.dover.com/api/v1/careers-page-slug/{slug}` | The company id and name |
| Jobs | `GET …/api/v1/job-groups/{id}/job-groups` | Every published job, grouped by team: title, locations, workplace type. Sample jobs are skipped. |
| Job | `GET …/api/v1/inbound/application-portal-job/{job id}` | Description, compensation (bounds, currency, period, employment type), created date, employer name. New and changed jobs only. |

**Identifier:** the careers-page slug (`app.dover.com/jobs/{slug}`). The list and company endpoints were confirmed from OpenPostings' Dover module (facts only); the job endpoint was found by trying the career page's own paths. Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | job `id` |
| `title` | `title` |
| `company` | `client_name` |
| `description_html` | `user_provided_description` |
| `location` | `locations[].location_option.display_name` |
| `source_url / apply_url` | `app.dover.com/jobs/{slug}/{id}` |
| `salary` | `compensation` bounds, currency, `salary_range_type` |
| `employment_type` | `compensation.employment_type` |
| `remote` | `workplace_type` |
| `posted_at` | `created` |

## Known gaps

- **First runs cost a call per job.**
- **Job pages are a JavaScript app** (no JSON-LD); links point to them anyway.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/dover.yaml` (50)
- [x] Recorded fixtures (Accretio Africa's company, groups and one job) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
