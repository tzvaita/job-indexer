# Phenom

| | |
| --- | --- |
| Platform slug | `phenom` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per employer domain |
| Code | `indexer/connectors/phenom.py` |
| Status | **Building**: 50 sites seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/phenom`). Not yet two scheduled runs per site |

Phenom sites run on the employer's own domain (`careers.king.com`), so `detect` can't recognise them from a URL; they're added as `host/country/lang`.

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Search page | `GET https://{host}/{country}/{lang}/search-results` | Holds a CSRF token and the site code (`refNum`), and sets a session cookie. Its **final address** tells the site's real path: Philips is given as `/us/en` and lands on `/na/en`. |
| Search | `POST https://{host}/widgets` with `x-csrf-token` | `ddoKey: refineSearch`, 100 a page by `from`; `totalHits` rows. Title, locations, posted date, type, requisition number, apply link. |
| Job page | `GET https://{host}/{country}/{lang}/job/{jobId}` | `JobPosting` JSON-LD with the description; on pages without it, the page's data block (`phApp.ddo` → `jobDetail.data.job.description`). New and changed jobs only. |
| Not Phenom | the search page | no token and no Phenom markers: treated as not found |

**Identifier:** `{host}/{country}/{lang}`, e.g. `careers.king.com/us/en`. The flow was learned from the MIT-licensed ats-scrapers Phenom scraper and confirmed live.

**Why the real path matters:** asked with `country=us`, Philips's search returns 782 jobs worldwide, but its North American site can't open the 508 non-American ones (no description). With the path it lands on (`na`), the search returns the 274 the site itself lists.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | `jobId` | |
| `title` | `title` | |
| `company` | JSON-LD `hiringOrganization`, else the source row | |
| `description_html` | JSON-LD `description` | |
| `location`, `locations` | `multi_location`, plus JSON-LD places | |
| `source_url` | the job page | |
| `apply_url` | `applyUrl` when given (King applies through Workday, which lets dedupe match the Workday posting), else the job page | |
| `posted_at` | `postedDate` | |
| `employment_type` | `type` ("Full time", "Regular") | |
| `requisition_id` | `reqId` | |

## Sample (2026-11-22, two database runs each)

| Site | Jobs | Requests, first / second run | Runs |
| --- | --- | --- | --- |
| careers.cadilapharma.com/in/en | 986 | 1,007 / 53 / 49 | partial, ok, ok |
| careers.thedacare.org/us/en | 474 (+4 invalid) | 480 / 10 | ok, ok |
| jobs.centracare.com/us/en | 320 | 325 / 5 | ok, ok |
| careers.king.com/us/en | 12 | 14 / 2 | ok, ok |

Cadila Pharma's first run was **partial** (this machine's DNS failed on some job pages; nothing closed). Its 38 remaining invalid jobs had pages with no `JobPosting` JSON-LD; the description is now read from the page's data block (`phApp.ddo` → jobDetail), and the third run saved all 38. `indexer seed-candidates` tried 61 sites to find 50.

## Known gaps

- **Over 9,900 jobs** fails the run (O'Reilly Auto: 19,273). The search serves nothing past that offset; splitting by facets isn't built.
- **Some sites block plain clients** (WEX: 403).
- **First runs cost a page per job.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/phenom.yaml` (50)
- [x] Recorded fixtures (King's search page, search and a job page; CSRF token masked) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
