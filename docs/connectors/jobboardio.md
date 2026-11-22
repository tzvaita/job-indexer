# JobBoard.io

| | |
| --- | --- |
| Platform slug | `jobboardio` |
| Family | Structured data (planned: [jsonld-boards.md](jsonld-boards.md)) |
| Status | **No live boards found** (checked 2026-11-22; reachable at rung 2) |

Hosted boards found in certificate logs (`southwestanimalhospital.jobboard.io`, `modusfocus.jobboard.io`) answer a **Cloudflare JavaScript challenge** (`Just a moment...`, HTTP 403) to plain clients, and so does the vendor's site. No board on its own domain was found. Reading them needs rung 2 (`curl_cffi`) or 5 (a browser), which need Tenny's approval. Owned by ZipRecruiter; boards backfill ZipRecruiter jobs.

**How boards were looked for:** search-engine queries for the platform's footer credit and customers; vendor pages (showcase, customers, home page links); fingerprinting the 590 boards in the awesome-job-boards list and 804 hosts from other lists; certificate-transparency logs for the vendor's hosted subdomains (Cert Spotter; crt.sh was down); the Common Crawl URL index (504 on 2026-11-22).

## Done checklist

- [ ] At least three boards in `seeds/jobboardio.yaml`
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built yet)


**Rung 2, tried 2026-11-22:** `curl_cffi` gets past Cloudflare (HTTP 200, no challenge), so the platform is readable. But `southwestanimalhospital.jobboard.io` now serves JobBoard.io's own marketing pages (no job links, no sitemap), and `modusfocus.jobboard.io` loops on redirects. A connector needs real customer boards to test against; none are known yet.
