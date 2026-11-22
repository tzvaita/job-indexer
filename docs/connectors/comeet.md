# Comeet

| | |
| --- | --- |
| Platform slug | `comeet` |
| Family | Public feed (data embedded in the careers page) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/comeet.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Careers page | `GET https://www.comeet.com/jobs/{company}/{uid}` | Embeds `COMPANY_POSITIONS_DATA`: every position with its full text (description, responsibilities, requirements, benefits), location, employment type, workplace type and position page URL. One request per employer. |
| Unknown page | the careers page | `404` |

**Identifier:** `{company}/{uid}`, e.g. `tripleten/98.008`. The official API needs each company's token; the public page doesn't. Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | `uid` |
| `title` | `name` |
| `company` | `company_name` |
| `description_html` | `custom_fields.details` in order, headed |
| `location` | `location` city, state, country |
| `source_url / apply_url` | `url_active_page` |
| `employment_type` | `employment_type` |
| `remote` | `workplace_type`, or `location.is_remote` |

## Known gaps

- **No posting date:** only `time_updated`, which isn't the posting date.
- **Internal positions** (`is_internal`) are skipped.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/comeet.yaml` (50)
- [x] Recorded fixtures (TripleTen's careers page, 235 positions, gzipped) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
