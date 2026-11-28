# Operating costs

Measured on the development machine on 2026-11-22 with the index as it stood: **2,094 active sources** across 55 connectors, **79,531 postings** (79,516 jobs), refreshed every 12 hours (a few large boards every 72).

## What it uses

| Resource | Measured | Notes |
| --- | --- | --- |
| Memory | about 700 MB (db 460 MB, worker 160 MB, app 80 MB) | |
| Database | 1.2 GB (postings 757 MB, jobs 430 MB) | About 15 KB per posting including its raw payload and search index; grows with postings, and closed postings are kept |
| CPU | under one core in steady state | First runs are network-bound (per-host rate limits), not CPU-bound |
| Traffic, steady state | about 12,000 requests and 1.6 GB a day | A refresh with nothing new averaged 2.9 requests and 0.4 MB (752 runs measured); a few single-feed sites are large (GXO's feed: 14 MB) |
| Traffic, first runs | the first day: 3,186 runs, 46,496 requests, 3.2 GB | First runs fetch a page or call per job; later runs only for new and changed jobs |

So steady state is about **50 GB of outbound traffic a month** at today's size, plus new-job pages.

## What it would cost

- **Hosting:** one small VPS (2 vCPUs, 4 GB memory, 40 GB disk) covers this size with room to grow. Small VPS plans of that size are commonly priced in the low tens of US dollars a month, usually with enough included traffic for 50 GB; **check current prices** before choosing (not verified here).
- **Paid services:** none. No proxies, no scraper APIs, no paid data. Sentry (optional, CLAUDE.md section 4) is not set up.
- **Domain and TLS:** a domain name if wanted; TLS certificates can be free.

## What would raise it

| Change | Effect |
| --- | --- |
| More sources | Linear in requests and traffic; storage grows with postings. The per-host rate limits mean a platform's refresh time grows too: (sources × requests per source) ÷ allowed requests per second must stay below its interval (CLAUDE.md section 8) |
| Rung 5 (Playwright, headless Chromium) | Approved and built 2026-11-28; no service cost. About 200 MB of memory per browser run (`INDEXER_BROWSER_CONCURRENCY`, default 1) and a 1.4 GB worker image. A browser run makes the same page requests but skips images, fonts and media |
| Rung 2 (`curl_cffi`) for blocked sites | Approved and built 2026-11-22; no service cost (a library). Used for Workday. Same requests and traffic as rung 1 |
| Rung 3–4 (proxies) | Paid by traffic (residential proxies especially). Not used; needs Tenny's approval |
| Rung 5 (headless browser) | Much more CPU and memory per request; would reach the sites that still challenge at rung 2 (Polymer, JobBoardFire, some Avature portals). Not built |
| Very large boards | A first read of a 140,000-listing board (usa.jobs) takes about 39 hours at 1 request a second; those are left out of the seeds |
