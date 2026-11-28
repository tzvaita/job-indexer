# Paradox

| | |
| --- | --- |
| Platform slug | `paradox` |
| Status | **Region-locked** (checked 2026-11-28): McHire found; descriptions need a US address |

Career sites built with Paradox run on employers' own domains behind a chat assistant; no board with readable job listings was identified.

**How boards were looked for:** search-engine queries for the platform's careers-page URLs and footer credit (the search engine ignores `site:`); OpenPostings' 61,610-employer list (none of these platforms appear in it); certificate-transparency logs for the vendor's subdomains (Cert Spotter: these vendors use wildcard certificates, so customers' boards don't appear); the Common Crawl index (504 on 2026-11-22).

**Tried again 2026-11-28:** `careers.paradox.ai` now redirects to Workday's careers (Workday bought Paradox in October 2025). Large employers using Paradox (Chipotle, 7-Eleven) only embed its chat assistant, Olivia (`olivia.paradox.ai`); their job lists run on other software. A Paradox-built career site found by search (`jobs.vancopayments.com`) has a certificate for another host. No readable Paradox job list found.

**Found later on 2026-11-28: McHire (McDonald's) runs on Paradox's career-site platform.** `jobs.mchire.com/jobs` (plain HTTP, 200) embeds `window.__PRELOAD_STATE__` with 10 jobs a page out of 54,912 (`/jobs/page/N`), each with title, franchise organisation (`/co/McDonalds4680`), place and apply URL (`companyID: paradox-api.mchire.com-…`, ids `PDX_MC_…`), and `jobs.mchire.com/sitemap.xml` lists one sitemap per franchise organisation (900 English ones). **The list has no descriptions.** Job pages (`www.mchire.com/co/{org}/Job?job_id=…`) answer an AWS WAF challenge to plain clients; in the headless browser the check passes but the page says **"This job is not allowed to be viewed in your location!"**: a region lock (this machine isn't in the US). So the description, a required field, needs a US address: rung 3 (a US datacenter proxy, which needs Tenny's approval) or running the indexer on a US-hosted server. Not built until one of those is decided.

## Done checklist

- [ ] At least three sources from different employers
- [ ] Recorded fixtures and tests
- [ ] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (why it isn't built)
