# Rippling

| | |
| --- | --- |
| Platform slug | `rippling` |
| Family | Public feed (detail call per job) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second per host. All boards share `api.rippling.com`, so this is a single budget for the whole platform. |
| Code | `indexer/connectors/rippling.py` |
| Status | **Building**: 50 boards seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/rippling`). Not yet two scheduled runs per board |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `GET https://api.rippling.com/platform/api/ats/v1/board/{board}/jobs` | A JSON list: `uuid`, `name`, `department`, `url`, one `workLocation`. No description, no paging, no total (the largest seeded board returned 120). |
| One job | `GET …/board/{board}/jobs/{uuid}` | Description (`role` and `company` parts), `workLocations`, `employmentType`, `createdOn`, `payRangeDetails`, `companyName`, plus the application form definition (dropped before storing). Fetched for new and changed jobs only. |
| Unknown board | the list call | `HTTP 404`, `{"error_code": "RESOURCE_NOT_FOUND", "message": "Job Board not found"}` |
| Apply form | `{job url}/apply` | Answers 200 |

Endpoint paths were learned from the MIT-licensed ats-scrapers Rippling scraper and confirmed live; no code was copied.

## Field mapping

| Record field | Rippling field | Notes |
| --- | --- | --- |
| `external_id` | `uuid` | |
| `title` | `name` | |
| `company` | detail `companyName` | |
| `description_html` | detail `description.role`, then `description.company` under "About {company}" | |
| `location`, `locations` | detail `workLocations` + list `workLocation.label` | e.g. "Remote (Akron, OH, US)" |
| `source_url` | `url` | `https://ats.rippling.com/{board}/jobs/{uuid}` |
| `apply_url` | `url` + `/apply` | |
| `posted_at` | detail `createdOn` | |
| `employment_type` | detail `employmentType.label` | `SALARIED_FT`/`HOURLY_FT` → full time, `*_PT` → part time, `TEMP` → temporary (its label "Temporary / Intern" would otherwise read as internship), `INTERN`, `CONTRACTOR` → contract |
| `remote` | none | Remote only when a location says so |
| `salary` | detail `payRangeDetails[]` | `rangeStart`, `rangeEnd`, `currency`, `frequency` (`YEAR`, `HOUR`). Several ranges (per location) collapse when currency and frequency agree; otherwise only the summary text is kept. |
| `requisition_id` | not provided | |

## Sample (2026-11-21, two database runs each)

| Board | Jobs | Requests, first / second run | Salary | Remote |
| --- | --- | --- | --- | --- |
| dunmor-careers | 120 | 121 / 1 | 0% | 100% |
| forbes-advisor | 58 | 59 / 1 | 0% | 7% |
| ias-careers | 41 | 42 / 1 | 0% | 0% |
| pediatrica-health-group-inc | 26 | 27 / 1 | 0% | 0% |
| mwg | 5 | 6 / 1 | 60% | 0% |

Employment type filled on 100%; no invalid jobs; second runs unchanged with no detail calls. The four large boards publish no pay ranges at all. `indexer seed-candidates` tried 65 boards to find 50 (12 empty, 3 gone).

## Known gaps

- **First runs cost a request per job**, all on one host shared by every board.
- **Remote status** is only inferred from location text.
- **No total** to check the list against.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/rippling.yaml` (50)
- [x] Recorded response fixtures (FlexAI, Mitchell Wine Group: lists and every job's detail) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for five boards so far.
- [x] This page
