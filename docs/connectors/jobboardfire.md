# JobBoardFire

| | |
| --- | --- |
| Platform slug | `jobboardfire` |
| Family | Structured data (planned: [jsonld-boards.md](jsonld-boards.md)) |
| Status | **Blocked** (checked 2026-11-22 and 2026-11-28) |

The one hosted board found (`pridejobboard.jobboardfire.com`) and the vendor's site answer a **Cloudflare JavaScript challenge** (HTTP 403). No other board found. Needs rung 2 or 5.

**Rung 2, tried 2026-11-22:** still the Cloudflare challenge (HTTP 403). Only rung 5 (a headless browser, not built) is left.

**Rung 5, tried 2026-11-28:** still the Cloudflare challenge (HTTP 403), on the board and the vendor's site, in a headless Chromium sending our own user agent. The check doesn't pass by itself, and getting past it would mean disguising the browser, which rule 6 rules out. **Blocked.**

**How boards were looked for:** search-engine queries for the platform's footer credit and customers; vendor pages (showcase, customers, home page links); fingerprinting the 590 boards in the awesome-job-boards list and 804 hosts from other lists; certificate-transparency logs for the vendor's hosted subdomains (Cert Spotter; crt.sh was down); the Common Crawl URL index (504 on 2026-11-22).

**Tried again 2026-11-28:** Common Crawl's index refused our queries (connections closed) on 2026-11-28, so `*.jobboardfire.com` couldn't be listed. The known board stays behind a Cloudflare check that doesn't pass in the browser either (see above).

## Done checklist

- [ ] At least three boards in `seeds/jobboardfire.yaml`
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built yet)
