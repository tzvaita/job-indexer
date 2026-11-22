# Recooty

| | |
| --- | --- |
| Platform slug | `recooty` |
| Status | **No live boards found** (checked 2026-11-22) |

Guessed hosts (`{company}.recooty.com`, `careers.recooty.com/{company}`) didn't resolve; certificate logs show only the vendor's own hosts (`jobwidget.recooty.com`, `portal.recooty.com`).

**How boards were looked for:** search-engine queries for the platform's careers-page URLs and footer credit (the search engine ignores `site:`); OpenPostings' 61,610-employer list (none of these platforms appear in it); certificate-transparency logs for the vendor's subdomains (Cert Spotter: these vendors use wildcard certificates, so customers' boards don't appear); the Common Crawl index (504 on 2026-11-22).

## Done checklist

- [ ] At least three sources from different employers
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built)
