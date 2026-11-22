# Eightfold AI

| | |
| --- | --- |
| Platform slug | `eightfold` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP); many tenants need rung 2 (see gaps) |
| Rate limit | 2 requests/second for `eightfold.ai` (every tenant shares it) |
| Code | `indexer/connectors/eightfold.py` |
| Status | **Building**: tenants seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/eightfold`). Not yet two scheduled runs per tenant |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Search | `GET https://{tenant}.eightfold.ai/api/pcsx/search?domain={company domain}&query=&start={n}&sort_by=timestamp` | Ten rows a page (the server's cap); `data.count` is the number of rows. Title, locations, posted time, workplace option, requisition number. |
| Details | `GET …/api/pcsx/position_details?position_id={id}&domain=…&hl=en` | Description, public URL, salary text. New and changed jobs only. |
| Careers page | `GET …/careers` | Only when the company domain isn't known: read from a `domain=` link or the page's (HTML-escaped) config block, `"domain": "dolby.com"`. |
| Unknown tenant | the search | `404`, or `422` without a domain |

**Identifier:** `{tenant}.eightfold.ai[/{company domain}]`, e.g. `aarp.eightfold.ai/aarp.org`. The search was learned from the MIT-licensed ats-scrapers Eightfold scraper and confirmed live.

**Completeness:** the count is of **rows**, and a job can fill more than one: Morgan Stanley served 1,137 rows holding 1,124 jobs, the same under any sort. The run fails unless the rows served reach the count.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | `id` | |
| `title` | `name` | |
| `company` | the source row, else the domain | |
| `description_html` | `jobDescription` (details) | |
| `location`, `locations` | `standardizedLocations` ("New York, NY, US"), else `locations` | Entries that are only the tail of another ("CA,US") are dropped |
| `source_url` | `publicUrl` (often the employer's own domain) | |
| `apply_url` | the tenant's job page | |
| `posted_at` | `postedTs` (Unix seconds) | |
| `remote` | `workLocationOption`: onsite, hybrid, remote | |
| `requisition_id` | `displayJobId` | |
| `salary` | `efcustomTextSalary`, parsed | Rare |

## Sample (2026-11-22, two database runs each)

| Tenant | Jobs | Requests, first / second run |
| --- | --- | --- |
| morganstanley.eightfold.ai | 1,135 | 1,250 / 117 |
| dolby.eightfold.ai (domain read from the page) | 80 | 89 / 9 |
| aarp.eightfold.ai/aarp.org | 59 | 65 / 6 |

All `ok`, none invalid. Morgan Stanley's second run had 2 new jobs and 3 missing; the missing stay open after one miss. `indexer seed-candidates` tried 89 tenants and kept 56 (after fixing the domain lookup and the row count); most of the rest are blocked by Cloudflare.

## Known gaps

- **Cloudflare blocks plain clients on many tenants** (about 28 of 89 in the list: Albemarle, Bayer, LG CNS, ...): they answer 403 and are now recorded as blocked. Reaching them needs rung 2 (`curl_cffi`), which needs Tenny's approval.
- **Over 10,000 rows** fails the run at once (Starbucks: 21,513); the search serves nothing past that, and splitting the query isn't built.
- **Tenants on their own domain** (`apply.houstonisd.org`) aren't recognised by `detect` and may not name their company domain.
- **First runs cost a details call per job**, at 2/s shared by every tenant (Infineon, 1,324 jobs: about 12 minutes).
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/eightfold.yaml`
- [x] Recorded fixtures (AARP's six search pages and a position) and tests, including repeated rows and the domain lookup
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
