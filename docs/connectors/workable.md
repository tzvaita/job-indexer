# Workable

| | |
| --- | --- |
| Platform slug | `workable` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 0.5 requests/second per host (one every 2 s). Workable is reported to rate-limit hard; no 429 was seen at this rate across 100+ requests. |
| Code | `indexer/connectors/workable.py` |
| Status | **Building**: 50 accounts seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/workable`). Not yet two scheduled runs per account |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| List all jobs with descriptions | `GET https://apply.workable.com/api/v1/widget/accounts/{account}?details=true` | One request per account, no paging, no total. Without `details=true` the rows have no description. The response also carries the account's display `name`. |
| Unknown account | the same | `HTTP 404`, body `Not Found`. The run fails with `SourceNotFound`. |

Endpoint behaviour (the `details` parameter, repeated rows) was learned from the MIT-licensed ats-scrapers Workable scraper and then confirmed live; no code was copied.

## Repeated rows

The widget returns **one row per location** for a job posted in several places, with the same `shortcode`. CXG's 1,580 rows are 559 jobs; Avomind's 349 are 272. Rows are merged by shortcode; every location goes into `locations`. The `locations` array inside each row held one entry in every account checked.

## Field mapping

| Record field | Workable field | Notes |
| --- | --- | --- |
| `external_id` | `shortcode` | e.g. `BF029408E5` |
| `title` | `title` | |
| `company` | response `name` | The account's display name, e.g. "ARBOC" |
| `description_html` | `description` + `requirements` + `benefits` | The last two under `<h3>` headings when present |
| `description_text` | from `description_html` | Shared `html_to_text` |
| `location`, `locations` | `city`, `state`, `country` of each row, plus `locations[]` (`region`) | "City, Region, Country"; hidden locations skipped |
| `source_url` | `url` | `https://apply.workable.com/j/{shortcode}` |
| `apply_url` | `application_url` | `…/apply` |
| `posted_at` | `published_on`, else `created_at` | Dates only; stored as midnight UTC |
| `employment_type` | `employment_type` | "Full-time", "Part-time", "Contract", ... via the shared normaliser. Often empty (49% at two accounts). |
| `remote` | `telecommuting` | `true` → remote. `false` is left unknown: it doesn't distinguish on site from hybrid. |
| `requisition_id` | `code` | Rarely set |
| `salary` | not provided | |

## Sample (2026-11-21, two database runs each)

| Account | Rows | Jobs | Bytes | Remote filled | Several locations |
| --- | --- | --- | --- | --- | --- |
| cxg | 1,580 | 559 | 6.4 MB | 11% | 51% |
| qiddiya-investment-company-1 | 281 | 281 | 1.4 MB | 0% | 0% |
| avomind | 349 | 272 | 1.7 MB | 39% | 14% |
| creativechaos | 183 | 183 | 0.8 MB | 81% | 5% |
| apm-monaco | 154 | 154 | 0.5 MB | 0% | 0% |

One request per run each; the second runs reported every job unchanged. `indexer seed-candidates` tried 84 accounts to find 50 with jobs: 31 were empty and 3 no longer exist.

## Known gaps

- **Remote is one-sided:** only "remote" is ever set; hybrid and on-site jobs stay unknown.
- **No salary** in the widget feed. Workable's newer v2/v3 career-page APIs may carry more fields; not explored.
- **Size:** large accounts are several MB per run because descriptions come with the list.
- **Custom domains:** only `apply.workable.com` and `{account}.workable.com` URLs are detected.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/workable.yaml` (50)
- [x] Recorded response fixtures (ARBOC, Blueground, Avomind's repeated rows) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs of five accounts, 1,449 jobs, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for five accounts so far.
- [x] This page
