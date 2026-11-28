# CareerSiteCloud

| | |
| --- | --- |
| Platform slug | `careersitecloud` |
| Family | Structured data (sitemap + JSON-LD) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per host |
| Code | `indexer/connectors/careersitecloud.py` |
| Status | **Building** (2026-11-28): 1 site (WPP, 2,129 jobs); fewer than three sources |

## How it was reached

A web search on 2026-11-28 found `wpp.careersitecloud.com`, `contra-costa.careersitecloud.com` and `aspen-technology-labs.careersitecloud.com`. Only WPP's answers: the other two, and the vendor's own sites (careersitecloud.com, jobboardmount.com), answer **403 to every client**, including a normal browser user agent, so it isn't a block on us.

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| Sitemap | `/sitemap.xml` | Lists every job page (WPP: 2,129). |
| One job | `/job-{24 hex id}-{slug}` | `JobPosting` JSON-LD; empty address parts are "-" (dropped by the shared reader). |

## Field mapping

All from JSON-LD.

## Known gaps

- One readable site. WPP's covers many employers (Ogilvy, VML, Burson, GroupM), but it is one source.
- JobMount (same vendor) may share the engine; no JobMount board was found.

## Done checklist

- [ ] At least three sources from different employers or boards (`seeds/careersitecloud.yaml`)
- [x] Recorded fixtures and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
