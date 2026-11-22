# Manatal

| | |
| --- | --- |
| Platform slug | `manatal` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/manatal.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Jobs | `GET https://www.careers-page.com/api/v1.0/c/{slug}/jobs/` | Django REST pages (`count`, `next`, `results`), each job with its full description and place. |
| Unknown | the jobs API | `404` |

**Identifier:** the careers-page slug (`{slug}.careers-page.com`). **Job pages** are `www.careers-page.com/{slug}/job/{hash}` (checked live; `{slug}.careers-page.com/jobs/{hash}` answers 404). Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | `id` |
| `title` | `position_name` |
| `company` | the source row |
| `description_html` | `description` |
| `location` | `location_display`, else city/state/country |
| `source_url / apply_url` | `www.careers-page.com/{slug}/job/{hash}` |

## Known gaps

- **No posting date, employment type or salary** in the public list.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/manatal.yaml` (50)
- [x] Recorded fixtures (Acxelsus' jobs, paged in tests) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
