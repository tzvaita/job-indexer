# ejobsitesoftware.com

| | |
| --- | --- |
| Platform slug | `ejobsitesoftware` |
| Family | Structured data (own RSS listing) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per host (our choice) |
| Code | `indexer/connectors/ejobsitesoftware.py` |
| Status | **Building** (2026-11-28): 6 boards seeded; dry runs valid; scheduled runs started 2026-11-28 |

## How it was reached

Self-hosted PHP; each board is on its own domain. The 2026-11-22 attempt read the boards' sitemaps, which list the **vendor's demo install**, not the board's jobs. Every board also publishes **`/rss/job.php`**: one item per open job with title, company, place, salary and the full description. Boards came from the vendor's client page (`ejobsitesoftware.com/clients/`, 28 sites): 8 still run the software with jobs.

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `GET https://{board}/rss/job.php` | Two layouts: `job:companyName` + `<link>` (Eyetastic) and `companyname` + `<links>` (JobQlick, ConnectAgri). The feed also carries the poster's contact email, which isn't kept. |
| Completeness | `POST https://{board}/job_search.php` with `action=search` | "Page : 1 of N" at 10 a page. The run fails if the feed has fewer than (N-1)×10+1 jobs (Seasonal Jobs NZ: feed 119, search 121–130, so it isn't seeded). |
| One job | `GET https://{board}/{id}/{slug}.html` | `JobPosting` JSON-LD with `datePosted`, `employmentType`, `validThrough`, but no place and the description escaped twice, so only those three fields are taken. The feed sometimes drops the `.html`, which is required. Fetched for new and changed jobs only. |
| Removed job | the job page | redirects to `/error.php` with HTTP 200, read as closed |

## Field mapping

Title, company, description, place (location, state, country) and salary text from the feed; posting date and employment type from the job page's JSON-LD. Source and apply URL: the job page (its Apply button opens the form).

## Known gaps

- JobQlick: 28 of 100 feed items name no place anywhere, so those jobs fail validation.
- Scapejobs and TryHireHub serve a broken feed template; Seasonal Jobs NZ's feed is short. Neither is seeded.
- No `detect`: boards are added by host.

## Done checklist

- [x] At least three sources from different employers or boards (`seeds/ejobsitesoftware.yaml`)
- [x] Recorded fixtures and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
