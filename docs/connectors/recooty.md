# Recooty

| | |
| --- | --- |
| Platform slug | `recooty` |
| Family | Structured data (list pages + JSON-LD) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 0.5 requests/second (one a second drew a Cloudflare challenge after 8 pages) |
| Code | `indexer/connectors/recooty.py` |
| Status | **Building** (2026-11-28): 50 companies seeded; dry runs valid; scheduled runs started 2026-11-28 |

## How it was reached

Guessed hosts didn't resolve on 2026-11-22. A web search found **`jobs.recooty.com/{company}`**, and `jobs.recooty.com/sitemap.xml` lists every job on the site (1,410 jobs, 87 companies on 2026-11-28).

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `GET https://jobs.recooty.com/{company}?page=N` | 10 a page; read until a page links no next page. |
| One job | `/{company}/{title-slug}-{id}` (id like `da649`) | `JobPosting` JSON-LD, with raw newlines inside its strings (the shared reader now accepts them). |
| Not found | either | HTTP 404 |
| Site feed | `/jobfeed/feed.php` | carries only 225 of ~1,400 jobs; not used |

## Field mapping

All from JSON-LD.

## Known gaps

- Cloudflare challenges some requests even at 0.5/s (3 of 70 candidates were blocked while seeding); those runs fail as `Blocked` and retry on backoff.

## Done checklist

- [x] At least three sources from different employers or boards (`seeds/recooty.yaml`)
- [x] Recorded fixtures and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
