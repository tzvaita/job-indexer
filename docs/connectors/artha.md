# Artha (Knovator)

| | |
| --- | --- |
| Platform slug | `artha` |
| Family | Structured data (planned: [jsonld-boards.md](jsonld-boards.md)) |
| Status | **No live boards found** (checked 2026-11-22 and 2026-11-28) |

No board carrying its markup was found.

**How boards were looked for:** search-engine queries for the platform's footer credit and customers; vendor pages (showcase, customers, home page links); fingerprinting the 590 boards in the awesome-job-boards list and 804 hosts from other lists; certificate-transparency logs for the vendor's hosted subdomains (Cert Spotter; crt.sh was down); the Common Crawl URL index (504 on 2026-11-22).

**Tried again 2026-11-28:** Web searches for Artha's footer and for Knovator's clients found only review-directory listings (G2, Capterra), no live board. knovator.com answers a Cloudflare challenge; `arthajobboard.com` has a certificate for another host.

## Done checklist

- [ ] At least three boards in `seeds/artha.yaml`
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built yet)
