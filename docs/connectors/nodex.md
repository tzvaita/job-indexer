# Nodex

| | |
| --- | --- |
| Platform slug | `nodex` |
| Family | Structured data (sitemap + JSON-LD) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per host |
| Code | `indexer/connectors/nodex.py` |
| Status | **Building** (2026-11-28): 2 sites; fewer than three sources |

## How it was reached

Nodex's own site (case studies, portfolio) answers a Cloudflare challenge at every rung. Clients named in its testimonials and press were checked for the footer **"Recruitment website by Nodex"**: Emotiv Tech and Antella Recruitment carry it.

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| Sitemap | `/sitemap.xml` | Lists every job page. |
| One job | `/job/{slug}/{id}` | `JobPosting` JSON-LD (place, salary text, employment type). |

## Field mapping

All from JSON-LD. A region repeated in the locality ("South Darenth, Kent" + "Kent") is dropped by the shared reader.

## Known gaps

- Two sites. Other named clients (Trident Search, Sheridan Ward) no longer run Nodex; Uteach, Big Ant and TDM refuse us or have broken certificates.

## Done checklist

- [ ] At least three sources from different employers or boards (`seeds/nodex.yaml`)
- [x] Recorded fixtures and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
