# JobBoard.com (HotLizard)

| | |
| --- | --- |
| Platform slug | `jobboardcom` |
| Family | Structured data (sitemap + JSON-LD) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per host |
| Code | `indexer/connectors/jobboardcom.py` |
| Status | **Building** (2026-11-28): 1 board; fewer than three sources |

## How it was reached

HotLizard's press releases name client boards. Of those checked on 2026-11-28, **Supply Chain Online** runs JobBoard.com (footer link, HotLizard markup) and lists its own jobs. Find My CV also runs it, but its jobs come from the JobBoard.com network and aren't in its sitemap. Telegraph Jobs (402) and FT Adviser (403) refuse us; others are gone.

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| Sitemaps | `robots.txt` → `/sitemap.xml` (index) → `/xml-sitemaps/N.xml` | |
| One job | `/jobs/{slug}/{id}-{n}/` | `JobPosting` JSON-LD with place, salary, employment type, `validThrough`; the description is HTML-escaped twice (undone by the family). |

## Field mapping

All from JSON-LD. Jobs the board posts itself have an empty employer; the source's name (the board) is used.

## Known gaps

- One board with 8 jobs.
- Network boards (Find My CV) would need the search pages; not built.

## Done checklist

- [ ] At least three sources from different employers or boards (`seeds/jobboardcom.yaml`)
- [x] Recorded fixtures and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
