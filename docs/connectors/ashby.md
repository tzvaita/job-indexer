# Ashby

| | |
| --- | --- |
| Platform slug | `ashby` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second per host (our own choice; Ashby publishes none for this API) |
| Code | `indexer/connectors/ashby.py` |
| Status | **Building**: 50 boards seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/ashby`). Not yet two scheduled runs per board |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| List all jobs | `GET https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true` | Every job in one response, no paging, no total. Large boards are big: OpenAI's 852 jobs came to 15 MB, Ramp's 187 to 3.4 MB. |
| Unknown board | the same | `HTTP 404`, body `Not Found` (plain text). The run fails with `SourceNotFound`. |

Board names are case-insensitive (`Linear` and `linear` both work), so identifiers are stored lower-case. Some contain spaces (`marathon fusion`); they are URL-encoded in requests.

## Field mapping

| Record field | Ashby field | Notes |
| --- | --- | --- |
| `external_id` | `id` | UUID |
| `title` | `title` | One OpenAI posting had an empty title; it fails validation and is counted as invalid on the run (still present, so it can't be closed by mistake). |
| `company` | from the source row | The posting API has no company name; seeds set it. |
| `description_html` | `descriptionHtml` | |
| `description_text` | from `description_html` | Shared `html_to_text`; Ashby's own `descriptionPlain` is not used, so text is shaped the same way on every platform. |
| `location` | `location` | Free text, e.g. "New York, NY (HQ)", "Europe". |
| `locations` | `location` + `secondaryLocations[].location` | De-duplicated. |
| `source_url` | `jobUrl` | `https://jobs.ashbyhq.com/{board}/{id}` |
| `apply_url` | `applyUrl` | `…/{id}/application` |
| `posted_at` | `publishedAt` | |
| `employment_type` | `employmentType` | `FullTime`, `PartTime`, `Intern`, `Contract`, `Temporary` through the shared normaliser. |
| `remote` | `workplaceType` | `Remote`, `Hybrid`, `OnSite`. Often null (Notion: 72 of 170); then unknown. `isRemote` is not used: it is `true` for hybrid jobs too. |
| `salary` | `compensation.compensationTiers[].components[]` with `compensationType = Salary` | Only when `shouldDisplayCompensationOnJobPostings` is true. Several tiers (usually one per location) in one currency and interval collapse to the lowest minimum and highest maximum; mixed currencies (Ramp: USD and CAD) keep only the summary text. Period from `interval` (`1 YEAR`, `1 MONTH`). Equity, bonus and commission components are ignored. `raw` is `scrapeableCompensationSalarySummary`. |
| `requisition_id` | not provided | |

Jobs with `isListed: false` are skipped (none seen so far).

## Sample (2026-11-21, database runs)

| Board | Jobs | Requests per run | Bytes | Salary filled | Remote filled |
| --- | --- | --- | --- | --- | --- |
| openai | 852 (1 invalid) | 1 | 15.0 MB | 79% | 74% |
| ramp | 187 | 1 | 3.4 MB | 96% | 100% |
| notion | 170 | 1 | 3.2 MB | 0% | 58% |
| cursor | 89 | 1 | 0.9 MB | 0% | 96% |
| linear | 32 | 1 | 0.5 MB | 38% | 100% |

The second run of linear and ramp reported every job unchanged. `indexer seed-candidates` dry-ran 54 boards to find 50 with jobs; the other four were empty (vercel, deel, figure) or gone (reprise, 404).

## Known gaps

- **Size:** a board is one response with every description, so a large board costs megabytes per run even when nothing changed. There is no lighter listing endpoint without descriptions in this API.
- **No total:** nothing to check the job count against, so a truncated response can't be detected beyond a JSON parse error.
- **Custom domains:** only `jobs.ashbyhq.com` and `api.ashbyhq.com` URLs are detected. Employers who embed the board on their own site are not recognised.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/ashby.yaml` (50)
- [x] Recorded response fixtures (Linear, Ramp, Notion) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (every board in the seed run; one invalid OpenAI posting with a blank title)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for linear and ramp so far; the worker schedules all 50.
- [x] This page
