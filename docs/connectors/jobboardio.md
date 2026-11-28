# JobBoard.io

| | |
| --- | --- |
| Platform slug | `jobboardio` |
| Family | Structured data (sitemap + JSON-LD) |
| Transport rung | 2 (browser-like TLS) |
| Rate limit | 1 request/second per host |
| Code | `indexer/connectors/jobboardio.py` |
| Status | **Building** (2026-11-28): 6 boards seeded; dry runs valid; scheduled runs started 2026-11-28 |

## How it was reached

Rung 2 got past Cloudflare on 2026-11-22, but no customer boards were known then. On 2026-11-28 the **Common Crawl URL index** (`*.jobboard.io`, crawls 2025-51 to 2026-47) gave 32 hosts: 7 live boards, the rest redirect to `jobboard.io/currently-unavailable/`.

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| Sitemaps | `robots.txt` → `/sitemap.xml` (index) → `/sitemaps/jobs/job_sitemap_details.xml?…` | Only the jobs sitemap is read (`job_sitemap`). Rung 1 works here. |
| One job | `/jobs/{id}-{slug}` | Full `JobPosting` JSON-LD: place, salary, employment type, `validThrough`. Plain clients get a Cloudflare challenge; rung 2 passes. |
| Closed board | any path | redirects to `jobboard.io/currently-unavailable/` → `SourceNotFound` |

## Field mapping

All from the job page's JSON-LD (the generic JSON-LD board mapping; see jsonld-boards.md).

## Known gaps

- influencermarketingsociety.com runs JobBoard.io but its sitemap lists 24,621 jobs, mostly old; not seeded.
- Two boards have one job each.

## Done checklist

- [x] At least three sources from different employers or boards (`seeds/jobboardio.yaml`)
- [x] Recorded fixtures and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
