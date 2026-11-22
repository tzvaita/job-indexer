# Eightfold AI

| | |
| --- | --- |
| Platform slug | `eightfold` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP). Rung 2 makes no difference (tried 2026-11-22) |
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
| Older jobs API, list | `GET …/api/apply/v2/jobs?domain=…&start={n}&num=10` | For tenants whose search answers `403 {"message": "PCSX is not enabled for this user."}`. Ten a page whatever `num` asks; `count` is the number of jobs. Title, locations, created time, workplace option, requisition number; no description |
| Older jobs API, one job | `GET …/api/apply/v2/jobs/{id}?domain=…` | `job_description` and `canonicalPositionUrl`. New and changed jobs only |

**Identifier:** `{tenant}.eightfold.ai[/{company domain}]`, e.g. `aarp.eightfold.ai/aarp.org`. The search was learned from the MIT-licensed ats-scrapers Eightfold scraper and confirmed live.

**Which API:** the newer search first; on a 403 at the first page, the older jobs API for the whole run, its fields mapped onto the newer names so one `normalise` reads both. The older API's count is of jobs, and the run fails unless that many unique jobs are served.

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
| albemarle.eightfold.ai/albemarle.com (older jobs API, 2026-11-22) | 60 | 67 / 7 |

All `ok`, none invalid. Morgan Stanley's second run had 2 new jobs and 3 missing; the missing stay open after one miss. `indexer seed-candidates` tried 89 tenants and kept 56 (after fixing the domain lookup and the row count); most of the rest answered 403.

**Correction (2026-11-22):** those 403s were not Cloudflare. The body says the newer search isn't enabled for the tenant, and rung 2 gets the same answer. The older jobs API serves those tenants (Albemarle: 60 jobs, full descriptions), and the connector now falls back to it. A re-seed of all 89 hit a real block partway through: an AWS WAF captcha (HTTP 405) for every tenant after the 20th, the worker's own Eightfold runs included, lifted within minutes: `seed-candidates` kept its own rate limit and ran alongside the worker, about 4 requests a second to one host. It now shares the worker's limit through Postgres. Re-trying the 67 tenants that hit the captcha, at the shared rate: 59 had jobs and passed the sample check, 6 no longer exist, and 2 failed (Starbucks is over the 10,000-row window; Houston ISD's own domain isn't handled). None was blocked. **78 tenants are seeded** (22 new, among them Albemarle and LG CNS, which only the older API serves).

## Known gaps

- **AWS WAF rate-limits `eightfold.ai` as a whole** (a captcha with HTTP 405, recorded as `Blocked`) when requests across tenants run at about 4 a second. 2 a second, shared, has been fine.
- **The older jobs API's ordering under change is untested:** paging by offset while jobs are added could skip one; the job-count check then fails the run rather than closing anything.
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
