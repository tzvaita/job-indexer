# Trakstar (Trakstar Hire, formerly Recruiterbox)

| | |
| --- | --- |
| Platform slug | `trakstar` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `jsapi.recruiterbox.com` (one host for every account) |
| Code | `indexer/connectors/trakstar.py` |
| Status | **Building**: 50 accounts seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/trakstar`). Not yet two scheduled runs per account |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| List openings | `GET https://jsapi.recruiterbox.com/v1/openings?client_name={account}&limit=100&offset=N` | `{"meta": {"offset", "limit", "total"}, "objects": [...]}` with descriptions. 100 per page accepted. The run fails if fewer openings come back than `total`. |
| Unknown account | the same | `HTTP 400`, `{"client_name": "Invalid client name"}` |
| Job page | `hosted_url` (`https://{account}.hire.trakstar.com/jobs/{id}/`) | Read once per run (the first opening), see below. No JSON-LD and no posting date. |

**Accounts that left.** The MIT-licensed ats-scrapers Recruiterbox scraper documents that the feed goes on listing openings after an employer leaves Trakstar Hire, while the job pages answer 404 with "This employer is no longer using Trakstar Hire to collect applications". So each run reads one job page: a 404 with that notice fails the run as `SourceNotFound` instead of indexing stale openings; a 404 without it is one removed posting and the run goes on. No such account turned up among 54 checked, so this path is tested with a synthetic page only.

## Field mapping

| Record field | Trakstar field | Notes |
| --- | --- | --- |
| `external_id` | `id` | e.g. `fk0zfy6` |
| `title` | `title` | Trimmed (some have leading spaces) |
| `company` | the source's name, else `client_name` | `client_name` is the account slug |
| `description_html` | `description` | |
| `location` | `location.city`, `state`, `country` | "Remote" when there is no city and remote is allowed |
| `source_url`, `apply_url` | `hosted_url` | The form is on the job page |
| `employment_type` | `position_type` | `full_time`, `contract`, ... (often empty) |
| `remote` | `allows_remote` | `true` → remote; `false` is left unknown |
| `posted_at`, `salary`, `requisition_id` | not provided | Neither the feed nor the job page has a date |

## Sample (2026-11-21, two database runs each)

| Account | Openings | Requests per run | Employment type | Remote |
| --- | --- | --- | --- | --- |
| planate | 792 | 9 (8 pages + account check) | 100% | 9% |
| bonaventureseniorliving | 171 | 3 | 99% | 0% |
| exotel | 38 | 2 | 100% | 0% |
| easebuzz | 35 | 2 | 100% | 0% |
| whatfix101 | 33 | 2 | 100% | 0% |

No invalid openings; second runs unchanged. `indexer seed-candidates` tried 54 accounts to find 50 (4 empty).

## Known gaps

- **No posting date** anywhere; `first_seen_at` is the only date.
- **Company names** are only as good as the seed file's (the API gives the slug).
- **The "left" check is untested against a real account.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/trakstar.yaml` (50)
- [x] Recorded response fixtures (Desert View Schools, Qulinary) and tests that check normalised output, paging, the count check and the account check
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for five accounts so far.
- [x] This page
