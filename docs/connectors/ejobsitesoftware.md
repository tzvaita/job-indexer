# ejobsitesoftware.com

| | |
| --- | --- |
| Platform slug | `ejobsitesoftware` |
| Family | Structured data (planned: [jsonld-boards.md](jsonld-boards.md)) |
| Status | **Boards found, not built** (checked 2026-11-22) |

Self-hosted PHP. Boards linked from the vendor's site (connectagri.com, eyetasticjobs.com, jobqlick.com, …) publish sitemaps that list the **vendor's demo install** (`ejobsitesoftware.com/jobsite_demo/…`), not their own jobs; their own job URLs weren't found.

**How boards were looked for:** search-engine queries for the platform's footer credit and customers; vendor pages (showcase, customers, home page links); fingerprinting the 590 boards in the awesome-job-boards list and 804 hosts from other lists; certificate-transparency logs for the vendor's hosted subdomains (Cert Spotter; crt.sh was down); the Common Crawl URL index (504 on 2026-11-22).

## Done checklist

- [ ] At least three boards in `seeds/ejobsitesoftware.yaml`
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built yet)
