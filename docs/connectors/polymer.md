# Polymer

| | |
| --- | --- |
| Platform slug | `polymer` |
| Status | **Blocked** (checked 2026-11-22) |

`jobs.polymer.co/{company}` answers a **Cloudflare JavaScript challenge** ("Just a moment...", HTTP 403) to plain clients. Needs rung 2 (`curl_cffi`) or 5 (a browser), which need Tenny's approval.

**How boards were looked for:** search-engine queries for the platform's careers-page URLs and footer credit (the search engine ignores `site:`); OpenPostings' 61,610-employer list (none of these platforms appear in it); certificate-transparency logs for the vendor's subdomains (Cert Spotter: these vendors use wildcard certificates, so customers' boards don't appear); the Common Crawl index (504 on 2026-11-22).

## Done checklist

- [ ] At least three sources from different employers
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built)
