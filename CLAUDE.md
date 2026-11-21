# CLAUDE.md — Job Board Indexer

Instructions for any model or developer working in this repository. Read this whole file before writing code.

## 1. What this project is

A job indexer that pulls listings from 58 applicant tracking systems (ATS) and 20 job board platforms into one searchable, continuously updated index.

- It is a side project built at the owner's (Tenny's) pace. It doubles as a portfolio piece.
- It follows the brief of Vaya's "Build a Job Board Indexer" challenge. Vaya's terms are checked only if every requirement is met.
- Status when this file was written (12 Nov 2026): planning finished, nothing built.

### Requirements from the brief

1. **Coverage:** all 78 platforms (section 12), each working across several different employers or boards, with a checklist of live examples and successful runs.
2. **Job records:** title, company, description, location, source URL, application URL. Keep salary, employment type, remote status and original posting date when provided. Track first seen and last checked.
3. **Updates:** scheduled refreshes, change detection, closed listings removed or marked. A failed request is recorded as a fetch failure, never as proof that jobs closed.
4. **Deduplication:** recognise the same opening across sources, keep all its source links, keep distinct roles separate.
5. **Search:** a search interface and a documented API with pagination and keyword, company and location filters.
6. **Handoff:** source code, deployment instructions, connector documentation, operating costs, external dependencies.

## 2. Decisions already made (do not reopen without asking Tenny)

- **All connectors are written natively.** No runtime dependency on any third-party scraper library.
- **One connector per platform.** Each employer or board is a row in `sources`, not a file.
- **Every refresh is a recorded run** with status `ok`, `partial` or `failed`. Only `ok` and complete runs may close listings.
- **The dashboard is built second**, straight after the first two connectors.
- **Postgres does storage, queueing and search** at the start.
- **One language, one deploy.** Python only; Docker Compose.

## 3. Working rules

1. **Verify before you build.** Before writing a connector, fetch the platform's endpoint for a real employer and save the response as a test fixture. Every endpoint note in this file is an unverified lead.
2. **A connector is done only when it passes the checklist in section 6.**
3. **Never close a listing from a failed or partial run.**
4. **Do not copy code** from spidernest, pyspiders (Revagroup's private repos) or OpenPostings (no licence). The ats-scrapers code is MIT and may be read to learn endpoint behaviour; write the connector yourself.
5. **Ask Tenny before adding** any paid service, proxy provider or new dependency.
6. **Scrape politely:** public job pages only, per-host rate limits, one honest user agent, no login walls.
7. **One build step per session.** Finish with passing tests and a short note of what changed and what is unverified.
8. **State what you did not test.** Never report a connector as working unless a live run succeeded.
9. **If a platform cannot be read**, document why in its connector page and move on. Do not fake coverage.

## 4. Stack

| Part | Choice |
| --- | --- |
| Language | Python 3.12 |
| HTTP | `httpx` (async) |
| HTML parsing | `parsel` |
| Records and validation | Pydantic v2 |
| Database | Postgres 16 (`tsvector`, `pg_trgm` for search) |
| ORM and migrations | SQLAlchemy + Alembic |
| Queue and schedule | Procrastinate (Postgres-backed). Its periodic schedules are fixed in code, so use one periodic "manager" task that reads `next_run_at` from the database. Add a check for stalled jobs. Fallback: Celery + Redis |
| API | FastAPI, OpenAPI at `/docs` |
| Dashboard and search UI | FastAPI templates + HTMX + Chart.js |
| Browser fallback | Playwright, off by default |
| Deploy | Docker Compose on one VPS |
| Errors | Sentry, optional |

## 5. Data model

| Table | One row is | Key columns |
| --- | --- | --- |
| `platforms` | One of the 78 platforms | slug, kind (ats/board), family, `provides` (fields it can supply), transport config, build status |
| `sources` | One employer or board on a platform | platform, identifier or URL, company name, refresh interval, `next_run_at`, consecutive failures, transport override (JSON) |
| `runs` | One refresh of one source | status, `complete` flag, counts (seen/new/changed/closed), field coverage (JSON), error class, transport rung, requests, bytes |
| `fetch_failures` | One failed request in a run | URL, HTTP status or error, attempt, time |
| `postings` | One listing on one source | external ID, source URL, apply URL, job fields, `first_seen_at`, `last_seen_at`, `last_checked_at`, status, `missed_runs`, content hash, raw payload |
| `posting_changes` | One field change | posting, run, field, old, new |
| `companies` | One employer | name, normalised name, domain |
| `jobs` | One canonical opening (what search returns) | company, normalised title, location key, merged fields, status, search vector |
| `source_daily_stats` | One source on one day | open count, closed count, coverage |
| `alerts` | One problem to look at | type, source or platform, details, status (open/acknowledged/resolved) |

Details that matter:

- `last_checked_at` moves on every successful run of the source. `last_seen_at` moves only when the posting was present.
- Keep the raw payload (latest version only, compressed) so normaliser fixes can be replayed without re-fetching.
- A posting can have several locations. Some platforms repeat one posting per location; collapse those within the source.
- `runs`, `posting_changes` and `fetch_failures` are time-keyed so monthly partitions can be added later.

### Job record fields

- **Required:** title, company, description (HTML and text), location, source URL, application URL.
- **When provided:** salary (min, max, currency, period, raw text), employment type, remote status, posted date, requisition ID.
- **Tracked by us:** first seen, last seen, last checked, status, closed at.

## 6. Connector framework

```python
class Connector:
    platform = "greenhouse"
    provides = {"salary": False, "posted_at": True, "remote": False}
    transport = Transport(client="http", proxy=None, rate_per_host=2.0)

    def detect(self, url) -> SourceRef | None:
        """Recognise a career-page URL and return the source identifier."""

    async def list_jobs(self, source, ctx) -> AsyncIterator[RawJob]:
        """Yield every open job. Raise IncompleteRun if any listing page fails."""

    async def fetch_detail(self, raw, ctx) -> RawJob:
        """Optional: fetch the full description for one job."""

    def normalise(self, raw) -> JobRecord:
        """Map platform fields to the standard record."""
```

- All HTTP goes through the shared fetch layer (`ctx`), never a raw client. The fetch layer applies rate limits and retries and writes `fetch_failures`.
- `detect` must also work for custom domains (`careers.company.com`): fall back to fingerprinting page markup and headers.
- Fetch detail pages only for new or changed postings.
- Shared normalisers (location, salary, employment type, remote, HTML to text, URL canonicalising) live in `indexer/normalise/`. Do not re-implement them per connector.

### Connector families (one base class each)

| Family | How it reads jobs |
| --- | --- |
| Public feed | One JSON or XML endpoint per employer |
| Hidden JSON | The career site's own background API, with paging and sometimes a token |
| Templated HTML | Same page template for every employer |
| Structured data | Sitemap plus schema.org `JobPosting` JSON-LD on each listing (most job boards) |
| Hard | Sessions, per-customer layouts or bot blocking |

### Done checklist for every connector

- [ ] At least three sources from different employers or boards in `seeds/<platform>.yaml`.
- [ ] Recorded response fixtures and a test that checks normalised output.
- [ ] A dry run that passes validation on all required fields.
- [ ] Two successful scheduled runs visible on the dashboard.
- [ ] A page at `docs/connectors/<platform>.md`: endpoints, limits, transport rung, known gaps.

## 7. Transport and anti-bot

Each platform uses the lowest rung that works. A source can override its platform.

| Rung | Transport | Use when |
| --- | --- | --- |
| 1 | Plain HTTP (`httpx`) | Public JSON and XML feeds |
| 2 | Browser-like TLS fingerprint client (for example `curl_cffi`) | Plain clients are refused; no JavaScript needed |
| 3 | Datacenter proxy | IP rate limits or region locks |
| 4 | Residential proxy | Datacenter addresses blocked (billed by traffic) |
| 5 | Headless browser | JavaScript challenges or session-bound pages |

Rules:

- A shared block detector recognises captcha, challenge and login pages, including ones served with HTTP 200. A blocked run is `failed`.
- Escalation is a config change made by a person after an alert. Never escalate automatically.
- Record rung, request count and bytes on every run.
- Proxy details come from environment variables behind one small interface.
- Browser runs go to a separate queue with a low concurrency cap.

## 8. Refresh, change detection and closures

### Run status

| Status | Meaning | Effect |
| --- | --- | --- |
| `ok`, complete | Every page fetched; count matches the platform's total where given | Save new and changed; apply closure rules to missing postings |
| `partial` | Some pages or detail requests failed | Save new and changed; close nothing |
| `failed` | Source could not be listed | Change nothing; increment consecutive failures |

### Closure rules

1. Missing from one ok, complete run: `missed_runs = 1`, stays open.
2. Missing from a second ok, complete run in a row: mark closed, set `closed_at`.
3. A direct check of the detail URL may close sooner on a clear 404, 410 or "no longer available" page.
4. For JSON-LD sources, a `validThrough` date in the past or removed `JobPosting` markup also signals closure.
5. A closed posting that reappears is reopened and logged.
6. Closed postings are kept and marked. Search hides them by default.

### Safety checks before closing

- A source that had jobs and now returns zero is suspect: raise an alert, close nothing.
- If open jobs drop by more than 40% in one run, hold the closures for review.

### Change detection

- Content hash over normalised fields. Same hash: only timestamps move.
- Different hash: one `posting_changes` row per changed field.
- A byte-identical listing response can skip processing.

### Scheduling

- Per-source interval, default 12 hours. Jitter `next_run_at` when adding sources in bulk.
- Failures back off, then alert after several in a row.
- **Per-host rate limits are shared across all workers** (stored in Postgres or Redis, not in process memory).
- Full refresh time for a host = (sources × requests per source) ÷ allowed requests per second. The interval must be longer than that.

## 9. Deduplication

- **Within a source:** key is source + the platform's own job ID.
- **Across sources**, strongest signal first:
  1. Same application URL after stripping tracking parameters.
  2. Same company and same requisition ID.
  3. Same company, same normalised title, same location, and similar description text.
- **Never merge on title alone.** Same title in two cities is two jobs.
- The canonical job keeps every source and apply link. Field values prefer the employer's ATS over a job board. A job is open while any of its postings is open.
- Keep a labelled test set of 100–200 real pairs and run the matcher against it in CI.
- Company names get their own normaliser (strip Inc/Ltd, fold case and punctuation, use the careers domain where known).

## 10. Search, API and dashboard

### API (`/v1`)

| Endpoint | Purpose |
| --- | --- |
| `GET /v1/jobs` | Search. Filters: `q`, `company`, `location`, `remote`, `employment_type`, `platform`, `posted_after`, `status` |
| `GET /v1/jobs/{id}` | One job with every source and apply link |
| `GET /v1/companies` | Companies with open-job counts |
| `GET /v1/platforms` | The 78 platforms with coverage status |
| `GET /v1/sources` | Sources with last run status |
| `POST /v1/sources` | Add a career page or board by URL (platform detected) |
| `GET /v1/stats` | Totals |

- Cursor pagination (`limit`, `next_cursor`).
- `POST /v1/sources` fetches a user-supplied URL: block internal addresses and limit redirects.
- Public API needs keys and rate limits before the demo goes live.

### Dashboard pages

| Page | Shows |
| --- | --- |
| Overview | Open jobs, sources, runs in 24h, failure rate, stale sources, open alerts, grid of 78 platforms by status |
| Field coverage | Heatmap: platforms × fields, share of open postings with the field filled |
| Platform | Sources, latest runs, coverage per field against the previous run, sample records with empty fields highlighted |
| Source | Run history, 14-day sparkline, fetch failures, recent changes |
| Runs | Every run with status, counts, duration, error |
| Data browser | Postings with "missing X" filters; raw and normalised side by side |
| Duplicates | Merged groups and near misses |
| Alerts | Zero-result runs, listing drops, coverage drops, repeated failures |
| Coverage checklist | Per platform: status, live examples, last successful run, jobs indexed. Exportable to Markdown |

Missing-field rules: required fields below 100% are red. Optional fields are judged against the platform's `provides`. A drop against the previous run raises an alert. Every cell links to the records behind it.

Dashboard sits behind a login; the search page is public.

## 11. Build order

Work top to bottom. Do not start a step until the previous one meets its "done when".

| Step | Work | Done when |
| --- | --- | --- |
| 0 | Setup: repo, Compose, CI, migrations | `docker compose up` serves an empty API and dashboard |
| 1 | Spine: data model, connector base class, run loop, diffing, CLI, Greenhouse and Lever | Two runs in a row report new, changed and unchanged correctly |
| 2 | Dashboard v1: overview, platform page, field coverage, runs | Coverage and a sample record with a missing field are visible |
| 3 | Refresh rules: scheduler, run statuses, fetch failures, closures, safety checks, alerts | A simulated outage closes nothing; a removed job closes after two clean runs |
| 4 | Search and API | Keyword, company and location search returns correct paged results |
| 5 | Group A1, then deploy | Public demo with 16 platforms |
| 6 | Deduplication | The labelled test set passes |
| 7 | Group A2 | Each connector meets the checklist |
| 8 | Group D: generic JSON-LD + sitemap connector, then the 20 job boards | Three live boards per platform |
| 9 | Group B | Each connector meets the checklist |
| 10 | Group C | Each works, or is documented as blocked with the reason |
| 11 | Handoff documents | A fresh machine installs from the README alone |

**First task:** step 0, then the Greenhouse connector end to end: repo and Compose, the `platforms`, `sources`, `runs` and `postings` tables, the connector base class, and `indexer run --dry-run` printing normalised jobs for one Greenhouse employer.

Seed each new platform with about 50 employers first. Add more once its runs are stable.

## 12. The 78 platforms and endpoint leads

All notes below are **unverified leads** read from other projects' code and docs on 12 Nov 2026. Confirm each with a live request (rule 1).

### Group A1 — public JSON or feed (16)

| Platform | Lead |
| --- | --- |
| Greenhouse | `boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true` |
| Lever | `api.lever.co/v0/postings/{slug}?mode=json` |
| Ashby | `api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true` |
| SmartRecruiters | `api.smartrecruiters.com/v1/companies/{slug}/postings` (paged); detail call for description |
| Workable | `apply.workable.com/api/v1/widget/accounts/{slug}`; per-job `.md` page for description; reported to rate-limit hard; may repeat a posting per location |
| Recruitee | `{slug}.recruitee.com/api/offers` |
| Personio | `{slug}.jobs.personio.com/search.json`; description from the HTML job page |
| Teamtailor | `{slug}.teamtailor.com/jobs.rss` |
| Pinpoint | `{slug}.pinpointhq.com/postings.json` |
| Breezy HR | `{slug}.breezy.hr/json`; description from the HTML job page |
| Rippling | `/platform/api/ats/v1/board/{slug}/jobs`, then `/jobs/{id}` |
| JOIN.com | `join.com/companies/{slug}` for the company ID, then GraphQL at `join.com/candidate-api/graphql`; JSON-LD on job pages |
| Gem.com | POST `jobs.gem.com/api/public/graphql/batch` |
| Trakstar | `jsapi.recruiterbox.com/v1/openings?client_name={slug}` (Trakstar Hire is the renamed Recruiterbox) |
| Dayforce | Public JSON feed under `jobs.dayforcehcm.com` |
| Workday | POST `{company}.{instance}.myworkdayjobs.com/wday/cxs/{company}/{site}/jobs`; 20 per page, 2,000-result cap per query (split by facets for large employers) |

### Group A2 — HTML or token flows (16)

| Platform | Lead |
| --- | --- |
| BambooHR | `{slug}.bamboohr.com/jobs/embed2.php` HTML widget |
| JazzHR | `{slug}.applytojob.com/apply/jobs` HTML table; JSON-LD on job pages |
| UltiPro (UKG) | `recruiting*.ultipro.com` career sites; JSON loaded by the page |
| Eightfold AI | `{tenant}/api/pcsx/search?domain=...&start=N`, 10 per page |
| Oracle Recruiting | `{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions`; response shape varies by tenant |
| SAP SuccessFactors | RSS at `{host}/sitemal.xml` (spelling as given), or legacy XML job listing |
| CSOD | Read a token from the career site page, then POST `{api_host}/rec-job-search/external/jobs` |
| Phenom People | GET search page for a CSRF cookie, then POST `{base}/widgets` |
| Paycom | Session token from the portal HTML, then JSON under `paycomonline.net/api/ats/` |
| Paylocity | HTML at `recruiting.paylocity.com` |
| ADP | JSON under `workforcenow.adp.com/mascsr/default/careercenter/public/events/staffing/v1` |
| iCIMS | `careers-{slug}.icims.com/jobs/search?ss=1&pr={page}&in_iframe=1` HTML; branded sites expose `/api/jobs` |
| Jobvite | HTML at `jobs.jobvite.com` |
| PageUp | HTML at `careers.pageuppeople.com` |
| Taleo | Business Edition HTML at `*.tbe.taleo.net/.../ats/careers/v2/searchResults?org=&cws=` |
| Avature | `{slug}.avature.net/careers/SearchJobs/` HTML, markup differs per employer; many tenants refuse plain clients (expect rung 2 or 5) |

### Group B — endpoint leads only (15)

| Platform | Lead |
| --- | --- |
| ApplicantPro | `{company}.applicantpro.com` (now branded isolved Talent Acquisition) |
| iSolvedHire | `{company}.isolvedhire.com` (probably the same engine as ApplicantPro) |
| BrassRing | POST `sjobs.brassring.com/TgNewUI/Search/Ajax/MatchedJobs`; needs partner ID and site ID per employer |
| CareerPlug | `{company}.careerplug.com` |
| Comeet | `www.comeet.com/jobs/...` pages (the official API needs each company's token) |
| Dover | `app.dover.com/api/v1/careers-page-slug/{slug}` |
| Freshteam | `{company}.freshteam.com` |
| HiBob | `{company}.careers.hibob.com` |
| HireBridge | `recruit.hirebridge.com/v3/jobs/list.aspx?cid={id}` |
| Hireology | `api.hireology.com/v2/public/careers/...`; `{company}.hireology.careers` |
| Manatal | `www.careers-page.com/api/v1.0/c/{slug}/jobs/` |
| Paycor | `recruitingbypaycor.com/career/CareerHome.action?clientId={id}` |
| Rival | `jobs.silkroad.com/{company}/Careers` (Rival is the renamed SilkRoad) |
| talentReef | `apply.jobappnetwork.com/{company}` with a search API behind it |
| Zoho Recruit | `{company}.zohorecruit.com/jobs/Careers`; job data embedded in the page |

### Group C — no open reference found (11)

Deel, GoHire, HiringThing (white-label; sites may carry partner brands), Kula.ai, Paradox, Polymer, Recooty, TriNet, WeRecruit, FirstStage (`{company}.firststage.co/jobs`), HireHive (`{company}.hirehive.com`).

### Group D — job board platforms (20)

Start with one generic connector: walk the board's sitemap, read `JobPosting` JSON-LD on each listing. Then add per-platform fixes.

| Platform | Note |
| --- | --- |
| Niceboard | Hosted |
| WP Job Manager | WordPress plugin; each board on its own domain; detect by markup |
| JobKit | Hosted |
| Jobboardly | Hosted |
| Jobiqo | Enterprise, for publishers |
| JBoard.io | Hosted; a different product from JobBoard.io |
| JobBoard.io | Hosted; owned by ZipRecruiter |
| JobBoardFire | Hosted |
| SmartJobBoard | Hosted |
| Wiley Madgex | Enterprise; large publishers |
| Talenetic | Managed, UK |
| JobMount | Aspen Tech Labs; may share an engine with CareerSiteCloud |
| CareerSiteCloud | Aspen Technology Labs |
| JobBoard.com | HotLizard, UK |
| Artha | Hosted, by Knovator |
| jobboardsoftware.com | Now Exenzo, Netherlands |
| jobBoardHQ | Hosted |
| Nodex | UK |
| eJobBoard | Reported discontinued in Oct 2026; find live boards or flag to Tenny |
| ejobsitesoftware.com | Self-hosted PHP; each board on its own domain |

### Finding sources for a platform

- The ats-scrapers repo has CSV lists of employers per platform (about 117,000 rows across 49 files). These may seed `sources`; credit the repo in `docs/dependencies.md`.
- Otherwise: search-engine footprints (provider host + path), the Common Crawl URL index, and "powered by" text.
- Keep a candidate only if the live job list returns at least one job.

## 13. Repo layout

```text
job-indexer/
  CLAUDE.md
  docker-compose.yml
  README.md
  indexer/
    connectors/
      base.py            # Connector, RawJob, IncompleteRun
      families/          # public_feed.py, hidden_json.py, html_template.py, jsonld.py
      greenhouse.py
      ...
    transport/           # http client, fingerprint client, browser client, proxy pool, block detector, rate limiter
    normalise/           # location.py, salary.py, employment.py, text.py, urls.py
    models.py            # SQLAlchemy tables
    records.py           # Pydantic JobRecord
    pipeline.py          # run loop, diff, closure rules
    dedupe.py
    scheduler.py
    alerts.py
    api/                 # /v1 routes
    web/                 # dashboard and search templates
    cli.py               # indexer add | run | run --dry-run | seed | export-checklist
  seeds/                 # one YAML per platform
  tests/
    fixtures/<platform>/
    connectors/
    test_closure_rules.py
    test_dedupe.py
  migrations/
  docs/
    deployment.md
    operating-costs.md
    dependencies.md
    api.md
    coverage.md          # exported from the dashboard checklist
    connectors/<platform>.md
```

Write each connector's docs page when the connector is built, not at the end.

## 14. Reference material

- **ats-scrapers** (MIT, Python): https://github.com/kalil0321/ats-scrapers — endpoint behaviour for group A, employer lists in `ats-companies/`, discovery method in `docs/DISCOVERY_RULES.md`. Read; do not depend on.
- **OpenPostings** (JavaScript, no licence file): https://github.com/Masterjx9/OpenPostings — endpoint leads for group B in `server/ats/<platform>/`. Read for facts only; do not copy code.
- **Fantastic.jobs**: https://fantastic.jobs/job-board — the commercial product whose coverage list matches the 78 platforms. Useful as a benchmark of what is reachable.
- **Google job posting guidelines**: https://developers.google.com/search/docs/appearance/structured-data/job-posting — the `JobPosting` fields the JSON-LD connector reads.


## 15. Not yet verified

- No endpoint in section 12 has been tested live.
- Each platform's terms of use and robots rules are unchecked.
- Job board details in group D come mostly from one comparison site run by a competing vendor.
- Procrastinate's fit as the queue has not been tried.
