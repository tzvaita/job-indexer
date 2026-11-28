# Talenetic

| | |
| --- | --- |
| Platform slug | `talenetic` |
| Family | Structured data (planned: [jsonld-boards.md](jsonld-boards.md)) |
| Status | **No live boards found** (checked 2026-11-22 and 2026-11-28) |

Certificate logs show only the vendor's own hosts. No board carrying Talenetic's markup was found; it is a managed, white-label service.

**How boards were looked for:** search-engine queries for the platform's footer credit and customers; vendor pages (showcase, customers, home page links); fingerprinting the 590 boards in the awesome-job-boards list and 804 hosts from other lists; certificate-transparency logs for the vendor's hosted subdomains (Cert Spotter; crt.sh was down); the Common Crawl URL index (504 on 2026-11-22).

**Tried again 2026-11-28:** Press releases name client boards: BritishMedicalJobs.com now redirects to a casino site, TopEngineer.com times out, and the Salus digital-health board couldn't be identified. No board carrying Talenetic's markup was found.

## Done checklist

- [ ] At least three boards in `seeds/talenetic.yaml`
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built yet)
