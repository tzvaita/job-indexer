# JobBoardFire

| | |
| --- | --- |
| Platform slug | `jobboardfire` |
| Family | Structured data (planned: [jsonld-boards.md](jsonld-boards.md)) |
| Status | **Blocked** (checked 2026-11-22) |

The one hosted board found (`pridejobboard.jobboardfire.com`) and the vendor's site answer a **Cloudflare JavaScript challenge** (HTTP 403). No other board found. Needs rung 2 or 5.

**Rung 2, tried 2026-11-22:** still the Cloudflare challenge (HTTP 403). Only rung 5 (a headless browser, not built) is left.

**How boards were looked for:** search-engine queries for the platform's footer credit and customers; vendor pages (showcase, customers, home page links); fingerprinting the 590 boards in the awesome-job-boards list and 804 hosts from other lists; certificate-transparency logs for the vendor's hosted subdomains (Cert Spotter; crt.sh was down); the Common Crawl URL index (504 on 2026-11-22).

## Done checklist

- [ ] At least three boards in `seeds/jobboardfire.yaml`
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built yet)
