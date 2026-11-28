# eJobBoard

| | |
| --- | --- |
| Platform slug | `ejobboard` |
| Family | Structured data (planned: [jsonld-boards.md](jsonld-boards.md)) |
| Status | **No live boards found** (checked 2026-11-22 and 2026-11-28) |

Reported discontinued in October 2026 (CLAUDE.md). Three fingerprint hits were false matches (`clojurejobboard.com` contains the name). **Flag to Tenny:** likely no longer reachable.

**How boards were looked for:** search-engine queries for the platform's footer credit and customers; vendor pages (showcase, customers, home page links); fingerprinting the 590 boards in the awesome-job-boards list and 804 hosts from other lists; certificate-transparency logs for the vendor's hosted subdomains (Cert Spotter; crt.sh was down); the Common Crawl URL index (504 on 2026-11-22).

**Tried again 2026-11-28:** Web searches turned up only comparison-site pages; still no live board. Still flagged as likely discontinued.

## Done checklist

- [ ] At least three boards in `seeds/ejobboard.yaml`
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built yet)
