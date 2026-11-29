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

- **Hosting:** DigitalOcean, Basic Regular droplet, 4 vCPUs, 8 GB, 160 GB disk, 5 TB traffic: **$48 a month**, billed by the second (chosen by Tenny on 2026-11-29). Measured on 2026-11-29 the stack needed more than on 2026-11-22: a 6.4 GB database (353,649 postings), about 3.2 GB of memory (the worker 2.3 GB with headless Chromium) and 11 GB of traffic a day while the 204 newest sources had their first runs. 4 GB of memory would leave nothing for Postgres's cache.
- **Paid services:** none. No proxies, no scraper APIs, no paid data. Sentry (optional, CLAUDE.md section 4) is not set up.
- **Domain and TLS:** a domain name if wanted; TLS certificates can be free.

## What would raise it

| Change | Effect |
| --- | --- |
| More sources | Linear in requests and traffic; storage grows with postings. The per-host rate limits mean a platform's refresh time grows too: (sources × requests per source) ÷ allowed requests per second must stay below its interval (CLAUDE.md section 8) |
| Rung 5 (Playwright, headless Chromium) | Approved and built 2026-11-28; no service cost. About 200 MB of memory per browser run (`INDEXER_BROWSER_CONCURRENCY`, default 1) and a 1.4 GB worker image. A browser run makes the same page requests but skips images, fonts and media |
| Rung 2 (`curl_cffi`) for blocked sites | Approved and built 2026-11-22; no service cost (a library). Used for Workday. Same requests and traffic as rung 1 |
| Rung 3–4 (proxies) | Paid by traffic (residential proxies especially). Not used; needs Tenny's approval |
| Very large boards | A first read of a 140,000-listing board (usa.jobs) takes about 39 hours at 1 request a second; those are left out of the seeds |

## Hosting options compared (2026-11-29)

Prices as shown on the providers' pages that day (Hetzner in euros, excluding VAT); third-party figures marked.

| Provider | Plan | Price a month | Notes |
| --- | --- | --- | --- |
| **DigitalOcean** (chosen) | Basic: 4 vCPU, 8 GB, 160 GB, 5 TB | $48 | US regions include New York, San Francisco, Atlanta; per-second billing |
| OVHcloud US | VPS-3: 6 vCores, 12 GB, 100 GB, unlimited traffic | from $12.32 | Cheapest; US datacenters only through a separate us.ovhcloud.com account, and approval for a customer outside the US was uncertain before the deadline |
| Vultr | 4 vCPU, 8 GB | about $48 (third-party) | Pricing page refused our fetch |
| Contabo | 6 cores, 12 GB, US Central | about $7 plus location and setup fees (third-party) | Not verified |
| Hetzner | US CPX31: 4 vCPU, 8 GB | €62.99 | Every US plan showed "currently unavailable"; prices rose twice in 2026 |
| Oracle Cloud free tier | Ampere A1, 2 OCPUs, 12 GB | free | Halved in 2026; reports of capacity limits and disabled instances |
