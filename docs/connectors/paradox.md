# Paradox

| | |
| --- | --- |
| Platform slug | `paradox` |
| Status | **No live boards found** (checked 2026-11-22 and 2026-11-28) |

Career sites built with Paradox run on employers' own domains behind a chat assistant; no board with readable job listings was identified.

**How boards were looked for:** search-engine queries for the platform's careers-page URLs and footer credit (the search engine ignores `site:`); OpenPostings' 61,610-employer list (none of these platforms appear in it); certificate-transparency logs for the vendor's subdomains (Cert Spotter: these vendors use wildcard certificates, so customers' boards don't appear); the Common Crawl index (504 on 2026-11-22).

**Tried again 2026-11-28:** `careers.paradox.ai` now redirects to Workday's careers (Workday bought Paradox in October 2025). Large employers using Paradox (Chipotle, 7-Eleven) only embed its chat assistant, Olivia (`olivia.paradox.ai`); their job lists run on other software. A Paradox-built career site found by search (`jobs.vancopayments.com`) has a certificate for another host. No readable Paradox job list found.

## Done checklist

- [ ] At least three sources from different employers
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built)
