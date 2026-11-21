# Paylocity

| | |
| --- | --- |
| Platform slug | `paylocity` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `paylocity.com` |
| Code | `indexer/connectors/paylocity.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/paylocity`). Not yet two scheduled runs per company |

## Pages (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Careers page | `GET https://recruiting.paylocity.com/Recruiting/Jobs/All/{guid}` | Embeds every job as `window.pageData` JSON (`Jobs`: id, title, published date, structured location, `IsRemote`, `IsInternal`, a short teaser) and the company name (`ModuleTitle`). No paging. |
| Job page | `GET …/Recruiting/Jobs/Details/{id}` | `JobPosting` JSON-LD with the full description on most; some pages have none, and the text comes from the labelled sections ("Job Type", "Description"). New and changed jobs only. |
| Apply | `…/Recruiting/Jobs/Apply/{id}` | The page's own link; answers 200 |
| Unknown company | the careers page | Redirect to `/Recruiting/Jobs/JobNotFound` |

**Identifier:** the company's GUID, lower-case.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | `JobId` | |
| `title` | `JobTitle` | |
| `company` | `ModuleTitle` | The JSON-LD employer is often a short code ("ISG") |
| `description_html` | JSON-LD `description`, else the page's Description section | The listing only has a teaser |
| `location`, `locations` | `JobLocation` (city, state, country) and `LocationName` | Empty when the employer hides it (`ShouldDisplayLocation: false`); then the job is invalid |
| `source_url`, `apply_url` | `Details/{id}`, `Apply/{id}` | |
| `posted_at` | `PublishedDate` | |
| `employment_type` | JSON-LD `employmentType`, else the Job Type section | |
| `remote` | `IsRemote` (true only) | `IndeedRemoteType` is undocumented and not used |
| `salary` | JSON-LD `baseSalary` | Rare; usually in the text only |

Internal postings (`IsInternal`) are skipped.

## Sample (2026-11-21, two database runs each)

| Company | Jobs | Requests, first / second run | Employment type |
| --- | --- | --- | --- |
| Healthy Kids Programs | 593 | 594 / 1 | 100% |
| Ignite Medical Resorts | 193 | 194 / 1 | 77% |
| Mittera Group | 70 (+1 invalid) | 72 / 2 | 41% |
| Infinity Sales Group | 2 | 3 / 1 | 100% |

Mittera's invalid job hides its location. Second runs unchanged. `indexer seed-candidates` tried 55 companies to find 50; the seeds were picked before the page-section fallback, which would have admitted two more.

## Known gaps

- **Hidden locations** make a job invalid rather than guessed.
- **First runs cost a page per job.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/paylocity.yaml` (50)
- [x] Recorded fixtures (Infinity Sales Group's page and a job, a job page without JSON-LD) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
