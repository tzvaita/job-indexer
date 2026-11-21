# Dayforce

| | |
| --- | --- |
| Platform slug | `dayforce` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `www.dayforcehcm.com` (every tenant starts there before the regional redirect) |
| Code | `indexer/connectors/dayforce.py` |
| Status | **Building**: 50 sites seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/dayforce`). Not yet two scheduled runs per site |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Job feed | `GET https://www.dayforcehcm.com/api/{tenant}/V1/JobFeeds?includeActivePostingOnly=true&internalJobBoardCode={board}` | `302` to the tenant's regional host (e.g. `us262-services.dayforcehcm.com`), then a JSON list with descriptions. Tenant and board are case-insensitive. No paging, no total. |
| Unknown tenant | the same | `HTTP 200` with `[]`: **indistinguishable from a board with no jobs** |

A source is one tenant **and** one board (a tenant can have several career sites, e.g. `sixflags/laronde`). The identifier is `tenant/board`, lower-case. The feed path was learned from the MIT-licensed ats-scrapers Dayforce scraper and confirmed live.

## Repeated rows

The feed has one row per location for a job posted in several places (Harrington: 56 rows, 40 jobs), and can have one per language. Rows are merged by `ReferenceNumber`: an English row's fields, every row's place. Rows of one job can spell the country as "US" and "USA"; three-letter codes are shortened before merging.

## Field mapping

| Record field | Dayforce field | Notes |
| --- | --- | --- |
| `external_id` | `ReferenceNumber` | |
| `title` | `Title` | |
| `company` | `CompanyName`, else `ParentCompanyName` | |
| `description_html` | `Description` | Plain text with blank-line paragraphs; turned into escaped `<p>` blocks |
| `location`, `locations` | `City`, `State`, `Country` of every row | |
| `source_url` | `JobDetailsUrl` | |
| `apply_url` | `ApplyUrl` | |
| `posted_at` | `DatePosted` | |
| `requisition_id` | `ParentRequisitionCode` | |
| `remote` | `IsVirtualLocation` | `true` → remote; `false` is left unknown |
| `salary` | `MinHiringRate`, `MaxHiringRate` | **No currency or period in the feed.** Currency comes from the job's country for US, CA, GB, AU, NZ and IE; the period is left empty rather than guessed from the size of the number (hourly and annual rates both occur). |
| `employment_type` | not mapped | `JobType` is an undocumented number (always 0 in samples) |

## Sample (2026-11-21, two database runs each)

| Site | Jobs | Salary | Remote | Several locations |
| --- | --- | --- | --- | --- |
| golden1/candidateportal | 204 | 100% | 9% | 1% |
| ipg/ipg | 149 | 47% | 1% | 14% |
| truefood/candidateportal | 147 | 73% | 0% | 0% |
| gannett/candidateportal | 103 | 23% | 20% | 8% |
| jbfcs/candidateportal | 89 | 99% | 0% | 6% |

One request per run each, requisition ID on 100%, no invalid jobs; second runs unchanged. `indexer seed-candidates` found jobs at all 50 sites tried.

## Known gaps

- **Salary period is unknown**, and currency is only set for six countries.
- **No employment type.**
- **Unknown tenants look empty**, so a mistyped source never fails.
- **Custom domains** are not detected.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/dayforce.yaml` (50)
- [x] Recorded response fixtures (Harrington with repeated rows, RainCity in Canada) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for five sites so far.
- [x] This page
