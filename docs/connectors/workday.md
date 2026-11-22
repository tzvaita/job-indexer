# Workday

| | |
| --- | --- |
| Platform slug | `workday` |
| Family | Hidden JSON (the career site's own search API) |
| Transport rung | **2** (`curl_cffi`, a browser's TLS fingerprint), set for the platform in `seeds/workday.yaml` (`transport: {client: fingerprint}`) since 2026-11-22 |
| Rate limit | 0.25 requests/second (one every 4 s) for the whole `myworkdayjobs.com` domain, shared by every tenant |
| Code | `indexer/connectors/workday.py` |
| Status | **Building**: 56 sites seeded; runs show on the dashboard (`/dashboard/platforms/workday`). Not yet two scheduled runs per site |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Search | `POST https://{company}.{wdN}.myworkdayjobs.com/wday/cxs/{company}/{site}/jobs`, body `{"appliedFacets": {}, "limit": 20, "offset": N, "searchText": ""}` | 20 per page at most. **`total` is only on the first page** (later pages say 0). The reported total stops at 2,000. Each result: title, `externalPath`, `locationsText`, a relative `postedOn` ("Posted 3 Days Ago"), `bulletFields` (usually the requisition id). `facets` carries true counts per value. |
| One job | `GET …/wday/cxs/{company}/{site}{externalPath}` | `jobPostingInfo`: `jobDescription`, `startDate` (the posting date), `timeType`, `remoteType`, `jobReqId`, `location`, `additionalLocations`, `externalUrl`; plus `hiringOrganization.name`. New and changed jobs only. |
| Unknown site | the search | `HTTP 404` or `422` |

The identifier is `{company}.{wdN}/{site}`, lower-case (sites are case-insensitive). Endpoint behaviour (page size, the 2,000 cap, facet splitting, Cloudflare) was learned from the MIT-licensed ats-scrapers Workday scraper and confirmed live.

## Sites over 2,000 jobs

The search can't page past 2,000 results (it loops back to the start). When the first page reports 2,000, the search is repeated once per value of a facet (job family first, then country, location, time type, then any other), recursing on any part that is still capped. Every uncapped part is paged in full and must return as many postings as it reported. Afterwards the collected total is checked against the time-type facet's counts, which cover every job; if fewer were found, the run fails, so a split that misses jobs can never close postings.

This is tested against Accenture's real facet layout (39,942 jobs) with simulated parts. **It has not been run live:** a site that size needs about 2,000 search pages and 40,000 detail calls, about two days at the current rate. Large sites were left out of the seeds on purpose (see below).

## Rate limiting

Cloudflare fronts every tenant. 84 tenants answered a plain client normally at first; after about 300 requests in 15 minutes across tenants (roughly 1 per second), searches started answering `HTTP 429` and recovered a few minutes later. The limit is evidently per client address across all of `myworkdayjobs.com`, so the shared rate limit now applies per **domain** for every platform (`rate_key` in `indexer/transport/http.py`), and Workday's is 0.25/s.

Even at 0.25/s, some tenants (ILB) answered every search with 429, while others (Future Fund) were fine. That matches the ats-scrapers note that Cloudflare's decision depends on the client's TLS fingerprint as well as the rate. **Rung 1 is not enough for every Workday tenant.**

**Rung 2 (2026-11-22).** Tenny approved `curl_cffi`. Dry runs of three tenants that were blocked at rung 1 (American, Kodiak Gas, Northeastern London) listed all their jobs at rung 2, so the platform was set to rung 2 (by hand, after those blocks: `indexer transport set workday fingerprint`, now also in the seed file). The worker's first seven scheduled runs at rung 2 were all `ok` and complete, 115 requests and **no 429s**, including ILB, which had failed every run at rung 1. The rate stays at one request every 4 seconds.

## Field mapping

| Record field | Workday field | Notes |
| --- | --- | --- |
| `external_id` | `externalPath` | e.g. `/job/Johannesburg/Sales-Account-Manager_JR2458` |
| `title` | `title` | |
| `company` | the source's name, else `hiringOrganization.name` | The latter is often a legal entity (3M Mexico: "MEX Aearo Technologies De Baja S.A. de C. V.") |
| `description_html` | detail `jobDescription` | |
| `location`, `locations` | detail `location` + `additionalLocations`, else `locationsText` | |
| `source_url` | detail `externalUrl` | |
| `apply_url` | `externalUrl` + `/apply` | |
| `posted_at` | detail `startDate` | The list's relative `postedOn` is dropped: it changes daily and would make every job look changed |
| `employment_type` | detail `timeType` | "Full time", "Part time" |
| `remote` | `remoteType` | "On-site", "Hybrid", "Remote" when the tenant uses it |
| `requisition_id` | detail `jobReqId`, else `bulletFields[0]` | |
| `salary` | not provided | Some tenants put pay in the description only |

## Sample (2026-11-21, two database runs each)

| Site | Jobs | Run 1 | Run 2 | Notes |
| --- | --- | --- | --- | --- |
| csiweb.wd1/csi_careers | 34 | partial: 51 requests, 6 details answered 429 (saved without description → invalid) | ok: 10 requests, 4 of the 6 recovered, 2 still invalid | posted date, remote, type and requisition 100% |
| futurefund.wd105/future_fund | 2 | ok, 3 requests | ok, 1 request, unchanged | |
| ilb.wd103/ilb_karriere | 10 | failed: search 429 | failed: search 429 | 429 at one request per 4 s too. **At rung 2 (2026-11-22): ok, complete, 8 requests** |

27 requests in these runs were answered 429 and are in `fetch_failures`. Failed and partial runs closed nothing, as designed.

## Seeding

`indexer seed-candidates` pages through each candidate's whole listing, so a 40,000-job tenant would cost thousands of requests just to be checked. Candidates were therefore screened first with one search request each (84 tenants), keeping the 70 under 500 jobs. Seeding those then hit Cloudflare's 429s: 15 sites made it into `seeds/workday.yaml`, 54 failed with 429 and 1 had no valid sample. **Re-seeded at rung 2 on 2026-11-22:** of 54 more candidates from the same list, 50 had jobs and passed the sample check (2 sites no longer exist, 1 failed mid-listing, 1 had no jobs), so 41 new sites were added: 56 in all. None was blocked. Large employers (3M: 811, Labcorp: 1,717, PwC: 2,889 jobs) are left for after the scheduler has run the small ones for a while.

## Known gaps

- **Cloudflare at rung 2 is only lightly tested:** seven scheduled runs and the seeding of 54 candidates (none blocked). If 429s come back, the dashboard's alerts show them; the next rungs (proxies) need Tenny's approval.
- **The facet split is untested live.**
- **First runs are slow:** one detail call per job at one request per 4 seconds across all tenants.
- **No salary field.**
- **Terms of use and robots rules:** not checked yet; an internal API behind bot protection, so this matters.

## Done checklist

- [x] At least three sources from different employers in `seeds/workday.yaml` (15)
- [x] Recorded response fixtures (Temenos pages and details, 3M detail, Accenture's facets) and tests that check normalised output, paging, the facet split and its count check
- [ ] A dry run that passes validation on all required fields: Future Fund yes; CSI 2 of 34 invalid after 429s; ILB blocked
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
