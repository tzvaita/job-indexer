# jobBoardHQ

| | |
| --- | --- |
| Platform slug | `jobboardhq` |
| Family | Structured data (planned: [jsonld-boards.md](jsonld-boards.md)) |
| Status | **Boards found, not built** (checked 2026-11-22) |

About 20 hosted boards (`afdwjobs.jobboardhq.com`, military family boards) and six on their own domains (jobs.macslist.org, njschooljobs.com, …) were found. Their job pages (`/job/{code}/{slug}/{city}/{state}`) carry full `JobPosting` JSON-LD, but the boards have **no sitemap**, an **empty Atom feed**, and a search page that shows 20 of "500 jobs" without paging links (it is an ASP.NET WebForms page, `ScriptResource.axd`: paging is a form postback carrying the page's view state, which the fetch layer doesn't send yet; `?page=2` and path variants return page 1). Most listings republish federal USAJobs postings. A connector needs that paging first.

**How boards were looked for:** search-engine queries for the platform's footer credit and customers; vendor pages (showcase, customers, home page links); fingerprinting the 590 boards in the awesome-job-boards list and 804 hosts from other lists; certificate-transparency logs for the vendor's hosted subdomains (Cert Spotter; crt.sh was down); the Common Crawl URL index (504 on 2026-11-22).

## Done checklist

- [ ] At least three boards in `seeds/jobboardhq.yaml`
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built yet)
