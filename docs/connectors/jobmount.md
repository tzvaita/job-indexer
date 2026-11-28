# JobMount

| | |
| --- | --- |
| Platform slug | `jobmount` |
| Family | Structured data (planned: [jsonld-boards.md](jsonld-boards.md)) |
| Status | **No live boards found** (checked 2026-11-22 and 2026-11-28) |

The vendor's client page (`jobboardmount.com/clients/`) lists no reachable boards. Aspen Technology Labs also runs CareerSiteCloud (see careersitecloud.md); they may share an engine, as the platform list says.

**How boards were looked for:** search-engine queries for the platform's footer credit and customers; vendor pages (showcase, customers, home page links); fingerprinting the 590 boards in the awesome-job-boards list and 804 hosts from other lists; certificate-transparency logs for the vendor's hosted subdomains (Cert Spotter; crt.sh was down); the Common Crawl URL index (504 on 2026-11-22).

**Tried again 2026-11-28:** The vendor's sites (jobboardmount.com, careersitecloud.com) answer HTTP 403 to every client, a normal browser user agent included. Web searches found no board crediting JobMount. Same vendor as CareerSiteCloud, which has one readable site (see careersitecloud.md).

## Done checklist

- [ ] At least three boards in `seeds/jobmount.yaml`
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built yet)
