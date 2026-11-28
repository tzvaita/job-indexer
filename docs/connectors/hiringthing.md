# HiringThing

| | |
| --- | --- |
| Platform slug | `hiringthing` |
| Family | Structured data (RSS listing + JSON-LD) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per host |
| Code | `indexer/connectors/hiringthing.py` |
| Status | **Building** (2026-11-28): 23 employers seeded; dry runs valid; scheduled runs started 2026-11-28 |

## How it was reached

White-label, so footers don't help, and certificate logs show only a wildcard. Web searches for `hiringthing.com` career sites on 2026-11-28 gave 24 subdomains; 23 had open jobs.

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `GET https://{company}.hiringthing.com/api/rss.xml` | One item per open job with place and full description; same jobs as the home page (checked on three sites). |
| One job | `/job/{id}/{slug}` | `JobPosting` JSON-LD: place, posting date. |
| Not found | unknown subdomain | Cloudflare challenge (a blocked run, so not read as "no jobs"); removed job: 404 |

## Field mapping

From JSON-LD; the feed's place when the page gives none. No employment type or salary.

## Known gaps

- Partner sites on their own domains (white-label) can be added by host but none were found.
- jonesboro.hiringthing.com answered a Cloudflare challenge.

## Done checklist

- [x] At least three sources from different employers or boards (`seeds/hiringthing.yaml`)
- [x] Recorded fixtures and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
