# WeRecruit

| | |
| --- | --- |
| Platform slug | `werecruit` |
| Family | Structured data (list page + JSON-LD) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per host |
| Code | `indexer/connectors/werecruit.py` |
| Status | **Building** (2026-11-28): 50 companies seeded; dry runs valid; scheduled runs started 2026-11-28 |

## How it was reached

`careers.werecruit.io/{company}` was known on 2026-11-22 but the paths tried were wrong (`/fr/` is needed). The Common Crawl index showed the shape, and **`careers.werecruit.io/sitemap.xml`** lists every company and offer on the platform (1,220 companies with offers, 20,435 offers on 2026-11-28).

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `GET https://careers.werecruit.io/fr/{company}/site-map` | "Plan du site": links every open offer (Armor Lux: 81, against 80 in the global sitemap). |
| One job | `/fr/{company}/offres/{slug}-{6 hex id}` | `JobPosting` JSON-LD: place, employment type, posting date. |
| Not found | either | HTTP 404 |

## Field mapping

All from JSON-LD. The "candidature spontanée" (open application) link on every site is skipped.

## Known gaps

- Companies with only an English site (`/en/`, 37 URLs in the sitemap) aren't handled.
- Seeded with companies of 5–150 offers; the largest (Walter Learning, 3,029) are left out for now.

## Done checklist

- [x] At least three sources from different employers or boards (`seeds/werecruit.yaml`)
- [x] Recorded fixtures and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
