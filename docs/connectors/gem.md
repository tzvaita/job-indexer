# Gem

| | |
| --- | --- |
| Platform slug | `gem` |
| Family | Hidden JSON (the board's own GraphQL batch API) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `jobs.gem.com` (one host for every board; an internal API) |
| Code | `indexer/connectors/gem.py` |
| Status | **Building**: 50 boards seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/gem`). Not yet two scheduled runs per board |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `POST https://jobs.gem.com/api/public/graphql/batch`, body `[{"operationName": "JobBoardList", "variables": {"boardId": …}, "query": …}]` | Answer is a list with one result per operation. `oatsExternalJobPostings.jobPostings`: id, extId, title, locations, location type, employment type. No description, no paging, no total. |
| One job | the same endpoint, operation `ExternalJobPostingQuery(boardId, extId)` | `descriptionHtml`, `compensationHtml`, `firstPublishedTsSec`, `job.requisitionId`. One operation per POST, for new and changed jobs only. The endpoint accepts several operations per POST; not used, because the pipeline asks for details one job at a time. |
| Unknown board | the list query | `HTTP 200` with an empty list: **indistinguishable from a board with no jobs** |
| Job page | `https://jobs.gem.com/{board}/{extId}` | A JavaScript app shell; used as source and apply URL |

The operation names and fields were learned from the MIT-licensed ats-scrapers Gem scraper and confirmed live; the queries here are trimmed to the fields used.

## Field mapping

| Record field | Gem field | Notes |
| --- | --- | --- |
| `external_id` | `id` | Base64 of `OatsJobPost:{n}` |
| `title` | `title` | |
| `company` | from the source row | The API has no company name. Investor boards (43North) list several portfolio companies and put the company in the title. |
| `description_html` | `descriptionHtml` + `compensationHtml` | Compensation appended as its own section |
| `location`, `locations` | `locations[]`: `city` (else `name`), `isoCountry` | e.g. "New York, USA", "Remote, USA" |
| `source_url`, `apply_url` | `https://jobs.gem.com/{board}/{extId}` | |
| `posted_at` | `firstPublishedTsSec` | Epoch seconds |
| `employment_type` | `job.employmentType` | `FULL_TIME`, ... |
| `remote` | `job.locationType` | `REMOTE`, `HYBRID`, `IN_OFFICE` → on site |
| `salary` | `compensationHtml` | Text such as "The base pay range for this role is $90,000 – $140,000 per year", read by the shared `parse_salary_text`; `$` is USD when every location is in the USA |
| `requisition_id` | `job.requisitionId` | |

## Sample (2026-11-21, two database runs each)

| Board | Jobs | Requests, first / second run | Salary | Requisition ID |
| --- | --- | --- | --- | --- |
| felix | 162 | 163 / 1 | 1% | 100% |
| bohler- | 148 | 149 / 1 | 43% | 100% |
| overwatch | 72 | 73 / 1 | 7% | 100% |
| resprop | 68 | 69 / 1 | 13% | 100% |
| syndesus | 25 | 26 / 1 | 76% | 100% |

Remote and employment type filled on 100%; no invalid jobs; second runs unchanged with no detail queries. `indexer seed-candidates` tried 69 boards to find 50: 15 empty, and 4 whose sampled jobs had empty descriptions (in the API and on the page).

## Known gaps

- **Internal API:** the queries are Gem's own and can change without notice. Terms of use matter more here.
- **Slow first runs:** one detail query per job at 1 request/second (Felix: under 3 minutes).
- **Unknown boards look empty**, so a mistyped source never fails.
- **Some jobs have no description at all** and are counted as invalid.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/gem.yaml` (50)
- [x] Recorded response fixtures (43North with compensation, Inspire Semiconductor remote jobs) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for five boards so far.
- [x] This page
