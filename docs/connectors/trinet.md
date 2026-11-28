# TriNet Hire

| | |
| --- | --- |
| Platform slug | `trinet` |
| Family | Templated HTML |
| Transport rung | 5 (headless browser) |
| Rate limit | 0.5 requests/second; browser queue |
| Code | `indexer/connectors/trinet.py` |
| Status | **Building** (2026-11-28): 15 companies seeded; dry runs valid; scheduled runs started 2026-11-28 |

## How it was reached

No careers-page pattern was known on 2026-11-22. A web search found **`app.trinethire.com/companies/{id}-{slug}/jobs`**. Plain clients and rung 2 get a Cloudflare JavaScript check; in the headless browser (rung 5, our own user agent, nothing disguised) the check passes by itself.

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `GET /companies/{id}-{slug}/jobs` | All open jobs on one page, grouped by state (Summit Technologies: 50). |
| One job | `/companies/{company}/jobs/{id}-{slug}` | No JSON-LD: `h3.job-name`, `ul.job-meta` (place with a pin icon, Category, Type, Salary), `div.job-descr`. |
| Not found | either | HTTP 404 |

## Field mapping

Title, company (the logo's alt text), place, employment type, salary ("$" read as USD; TriNet is US-only), description.

## Known gaps

- No posting date on the page.
- Companies were found by web search only (18 tried, 15 with jobs).

## Done checklist

- [x] At least three sources from different employers or boards (`seeds/trinet.yaml`)
- [x] Recorded fixtures and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
