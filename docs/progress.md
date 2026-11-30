# Build progress

A short note per session: what changed and what is unverified (CLAUDE.md rule 7). The step numbers are from CLAUDE.md section 11.

## Current state

- **Done:** build steps 0 to 10 (deploy deferred by Tenny, 2026-11-21; CI never run, see open items). Step 11, handoff: the documents are written (README, deployment, operating costs, dependencies, API, coverage, a page per connector); a clean clone installed from the README alone on this machine (see `docs/deployment.md`); **not done:** an install on a different machine.
- **Coverage** (`docs/coverage.md`, exported by `indexer export-checklist` on 2026-11-22; not re-exported since, see session 2026-11-26): 55 connectors (56 with jobBoardHQ, 2026-11-26) over the 78 platforms; 48 platforms with three or more sources that had a successful run, 2 with one or two; 2,198 active sources, about 91,700 open jobs. The other platforms each have a docs page saying why (blocked, or no live boards found).
- **Transport:** rung 1 everywhere except Workday, which runs on rung 2 (`curl_cffi`, approved by Tenny and built 2026-11-22; set in `seeds/workday.yaml`). Rung 5 (Playwright headless Chromium) approved and built 2026-11-28; no source uses it yet. Rungs 3–4 (proxies) not built and not approved.
- **Needs Tenny:** the open items below, above all the dashboard login and API keys before anything is public, a real user-agent contact, and whether the OpenPostings employer list may be used.
- **Git:** everything committed on `main`; working tree clean. No remote.
- **Running:** `docker compose up -d` starts a worker that refreshes every active source on its interval (12 hours by default); the scheduler (manager) has its own worker slot. Rebuild app and worker together after code changes. App and worker were rebuilt on the committed code on 2026-11-26. All three services now restart with Docker (`restart: unless-stopped`); before 2026-11-26 only the worker did.

## Where to pick up (as of 2026-11-26)

1. **Check the first full day of runs** on the dashboard (`/dashboard/`, alerts and runs pages). Nothing ran from 2026-11-22 19:00 to 2026-11-26 06:40 UTC (see session 2026-11-26), so most Group A2, B and D sources had their **first** scheduled run on 2026-11-26: Workday at rung 2 (any 429s or `Blocked`?), Eightfold, BrassRing, the 141 sources seeded that day (Avature, CareerPlug, talentReef, …) and jobBoardHQ. Then `indexer export-checklist` and commit `docs/coverage.md`.
2. **Backlog and throughput:** confirm the backlog drained (about 9 hours from 07:55 UTC, 2026-11-26) and runs keep near 230 an hour with 8 slots on different hosts (`select lock, count(*) from procrastinate_jobs where status='doing' group by 1`). Expect about 16 `StalledRun` failures from today's worker restarts.
3. **Connector checklists:** most connectors still need "two successful scheduled runs" confirmed per source on the dashboard. The 2 platforms with only one or two working sources (see `docs/coverage.md`) need more sources.
4. **Workday's large employers** (over 500 jobs; the 2,000-cap facet split has never run live) once the small sites run cleanly at rung 2.
5. **Platforms still not readable:** JobBoard.io (passes at rung 2, but no live customer board is known: find some), Polymer, JobBoardFire, jobBoardHQ's capped boards (7; splitting by filters untried), challenged Avature portals (rung 5 only, not approved), and the Group C and D platforms documented as having no live boards.
6. **Tenny's decisions** (open items below): dashboard login, API keys, user-agent contact, the OpenPostings list, a GitHub remote and CI, and deploy (deferred).

## Open items to confirm

- **OpenPostings employer list:** the Group B seeds' candidates come from OpenPostings' `jobs.db` (no licence file). Only career-page URLs (facts) are used, each checked live; no code is copied. Confirm this is acceptable, or the seeds can be rebuilt from other sources.

- **Custom-domain detection (CLAUDE.md section 6):** `detect` recognises platform hosts only. Sites on an employer's own domain (most SuccessFactors sites, some Eightfold and Phenom ones) can't be added by URL through `POST /v1/sources`; they're added by host with `indexer add`. Recognising them by page markup is not built.

Tenny chose on 2026-11-21 to move on to step 3 and confirm these later. Tick them off here.

**Blocking step 0 (needs Tenny):**
- [ ] Create a GitHub repo (public or private), add it as `origin`, push. Public also gives the user agent a contact URL.
- [ ] First CI run passes. The workflow has never run; expect small fixes (it pins uv 0.12.9 and action versions that are untested).
- [ ] Install from a fresh clone: done on this machine as a separate Compose project on 2026-11-22 (`docs/deployment.md`); not yet on a different machine.

**Before step 5 (public demo):**
- [x] Dashboard login (CLAUDE.md section 10): built 2026-11-28.
- [ ] Real contact in the user agent (`INDEXER_USER_AGENT`); still `+contact-pending`.
- [ ] Terms of use and robots rules for Greenhouse and Lever (and each later platform).
- [x] API keys and rate limits on the public API: built 2026-11-28.
- [ ] An HTML sanitiser (a new dependency, e.g. nh3) if the job page should show formatted descriptions; it shows plain text now. The API returns the raw HTML, documented as unsanitised.
- [ ] A real `INDEXER_ADMIN_TOKEN` in the deployed environment.

**Smaller, any time:**
- [ ] CLAUDE.md section 1 still says "nothing built". Tenny's file; change only with Tenny's OK.
- [ ] Dashboard in dark mode and at phone width: not looked at.
- [ ] Greenhouse sources stripe, gitlab and airbnb have never been run.
- [ ] Real 429/503 responses, EU-hosted Greenhouse and Lever, custom-domain career pages (from step 1, still unverified).
- [ ] Connector checklists: two *scheduled* runs each for Greenhouse and Lever. The worker now schedules them; check the dashboard after a day.
- [ ] Search result quality on real queries: ranking looks right on spot checks, but `ts_rank` scores bunch near 1.0 on long descriptions. Tune the weights or normalisation if ordering looks off.
- [ ] Company names: "A/S" and similar slash forms split into separate words in `company_key`; revisit with the deduplication test set (step 6).
- [x] Workday: re-seeded at rung 2 (56 sites). Large employers (over 500 jobs) still left out until the small ones have run for a while.
- [ ] Deploy should rebuild app and worker together, always (a stale worker silently skipped new platforms here).
- [ ] Spot-check the deduplication labels (200 pairs, by Claude) and, ideally, label a second set for a fair measure.
- [ ] `docs/dependencies.md` is a draft (packages, services, the ats-scrapers employer lists); complete it at handoff.

## Decisions made with Tenny (2026-11-13)

- **Packages approved:** httpx, parsel, pydantic, sqlalchemy, alembic, psycopg[binary], fastapi, uvicorn, jinja2, pyyaml, typer, plus pytest, pytest-asyncio and ruff for development. `uv` is the package manager. Any other package still needs asking first (rule 5).
- **Project root** is this folder, with no `job-indexer/` subfolder.
- **CI** is GitHub Actions (`.github/workflows/ci.yml`). It has never run, because there is no remote.
- **User agent** is `JobIndexerBot/0.1 (+contact-pending)` from `INDEXER_USER_AGENT`. Never use "Vaya" in it. Set a real contact (public repo URL or a dedicated public email) before step 5's scheduled runs.

## Decisions made with Tenny (2026-11-21)

- **Queue:** Procrastinate approved (over an own Postgres loop, and over Celery + Redis).
- **Open items** above are to be confirmed later; build continues meanwhile.

## Decisions made with Tenny (2026-11-21, later)

- **Deploy deferred.** Step 5's public demo waits until it's worth it; the build goes on locally with step 6 (deduplication) and the remaining platform groups. This changes CLAUDE.md's build order ("don't start a step until the previous one meets its done-when") with Tenny's approval. Hosting, login, user-agent contact and API keys stay on the open-items list.

## Decisions made while building

- **Remote status:** `remote` is `remote`, `hybrid`, `onsite` or unknown, not a yes/no. Lever reports hybrid.
- **Lever company names:** Lever's API has no company name. It comes from the source row (seed files set it).
- **Run phases:** a run first collects from the platform with no database transaction open, then applies everything in one transaction.
- **Detail fetches:** Greenhouse salary needs one request per job. It is fetched only when a posting is new, its listing payload changed, or no detail is stored yet; otherwise the stored detail is reused.
- **Missing postings** are counted on `runs.missing_count` and left open. Closing them is step 3.
- **Tables:** only the tables in use exist so far (platforms, sources, runs, postings, posting_changes). The others in section 5 come with the steps that use them.
- **Platform catalogue:** `indexer/catalogue.py` lists the 78 platforms with their group (A1, A2, B, C, D) and a guessed family. `indexer seed` inserts the missing ones as `planned`. A platform with a connector moves from `planned` to `building`; `live` and `blocked` are set by hand and never overwritten. The group lives only in the catalogue, not in a column.
- **Dashboard has no JavaScript yet.** Step 2 needed none, so HTMX and Chart.js are not loaded. They come in with the source page sparkline.
- **Dashboard login (2026-11-28):** one password (`INDEXER_DASHBOARD_PASSWORD`), a signed HttpOnly cookie for 7 days; no password set means the dashboard refuses everything. See `indexer/auth.py`.
- **Stale source:** active, and no `ok` or `partial` run within twice its refresh interval (or none ever).
- **Coverage against the previous run** compares only sources that have both runs, weighted by postings seen, so adding a source doesn't show up as a coverage change.
- **Closures (step 3):** misses are counted only on ok, complete runs; failed runs in between don't reset the count, partial runs don't add to it. Exactly 40% missing is not held; more than 40% is. While closures are held, `missed_runs` keeps counting; `indexer alerts release` closes every open posting with a miss, and only if the alert is about the source's latest complete run.
- **Backoff:** 15 minutes after the first failed run, doubling to a cap of 24 hours. An alert after 3 failures in a row; it resolves itself on the next success.
- **Coverage alert:** a required field below 100% after 100%, or an optional field down more than 20 points, with at least 10 postings in both runs. Compared per source against its previous ok or partial run.
- **Stalled runs:** `running` for over 2 hours is failed by the manager (`StalledRun`), counted as a failure and alerted. Procrastinate jobs whose worker stopped heartbeating are marked failed so their source lock frees.
- **Manager lease:** when the manager queues a source it moves `next_run_at` one interval ahead, so a lost job comes due again; the finished run then sets the real time.
- **One alert per type and source** while unresolved (unique index); repeats bump `count` and replace details.
- **Dashboard alerts are read-only** until the dashboard has a login. Alerts are handled from the CLI.
- **Migrations:** Procrastinate ships its own Alembic branch, loaded through `version_locations`. Upgrade with `alembic upgrade heads`. Its revisions can't be downgraded; ours carry the branch label `indexer` (`alembic downgrade indexer@base`). Autogenerate refuses while Procrastinate's branch is unapplied, so the step 3 migration was written by hand.
- **Not built in step 3:** closure rule 3 (close early on a 404 detail page), rule 4 (JSON-LD `validThrough`, step 8), the block detector (section 7), `source_daily_stats`, and a check that each host's full refresh fits in the interval (section 8). The worker calls the database synchronously inside async tasks, which blocks other tasks briefly; fine at 4 concurrent runs.
- **Search returns jobs, not postings (step 4).** `jobs` and `companies` exist now so API ids stay stable when deduplication merges postings in step 6. Each posting gets its own job today. Fields come from the primary posting: open first, ATS before job board, most recently seen.
- **URLs:** the dashboard moved to `/dashboard/...`, so the login can guard one prefix. `/` is the public search, `/jobs/{id}` a job page.
- **Search:** Postgres full text with English stemming. Title and company weigh most, then locations, then the first 20,000 description characters. `company` and `location` are substring filters on trigram-indexed columns (`pg_trgm`, installed in `public` so test schemas see it). Relevance ignores `-excluded` terms, because `ts_rank` scores any query with a NOT as about zero.
- **Paging:** keyset cursors (sort key + id), refused with 400 when reused with other filters. Applies to jobs, companies and sources.
- **`POST /v1/sources`** needs `Authorization: Bearer $INDEXER_ADMIN_TOKEN`; disabled when unset. It never fetches the URL (detection is by pattern), so the internal-address block and redirect limit become necessary only when custom-domain detection fetches pages.
- **Job page shows plain text,** escaped, because rendering employer HTML needs a sanitiser (not approved yet).
- **Local ports:** 5432 and 8000 are taken on Tenny's machine (local Postgres and another project's container). Compose publishes Postgres on 5433 and the app on 8001.

## Session log

### 2026-11-13: step 0 and Greenhouse dry run

- Compose (Postgres 16 and the app), Dockerfile, Alembic, FastAPI with `/health`, `/v1/platforms`, `/v1/sources`, `/v1/stats` and `/docs`, and a dashboard overview shell.
- Connector base, the shared fetch layer (rate limit per host, retries, failure list) and shared normalisers.
- Greenhouse connector, verified live on 5 boards with 1,420 jobs, all valid.

### 2026-11-13: step 1

- Run loop with change detection, a `posting_changes` row per changed field, and run statuses ok, partial and failed.
- CLI: `add`, `run`, `run --platform`, `run --dry-run`, `runs`, `seed`, `platforms`.
- Lever connector, verified live on 6 employers with 744 jobs, all valid.
- Live check: 8 sources run twice. First run all new (912); second run all unchanged. Figma's second run took 1 request instead of 144.
- 47 tests.

**Unverified:**
- ~~A *changed* posting in live data.~~ Seen live on 2026-11-21.
- Real 429 or 503 responses. Retries are tested only against mocks.
- EU-hosted Greenhouse and Lever sites.
- Career pages on custom domains (fingerprinting not built).
- Terms of use and robots rules for both platforms.
- The CI workflow.

### 2026-11-21: step 2

- Platform catalogue (78 rows) synced by `indexer seed`; `/v1/platforms` now returns all 78.
- Dashboard pages: overview (`/`), field coverage heatmap (`/coverage`), platform (`/platforms/{slug}`, with `?missing=<field>` sample filter), runs (`/runs`, filters and keyset paging). Queries live in `indexer/web/dashboard.py`.
- Live refresh of the 8 sources run on 13 Nov: all `ok`, 88 new, 40 changed, 60 missing. **First real changed postings**: Outreach rewrote its company blurb on 14 of 17 postings; other changes were titles, locations, remote and one employment type. That clears the "changed posting in live data" item.
- Checked in headless Chrome: all four pages render with live data; Greenhouse salary 70% and Lever salary 35% coverage; missing-salary samples highlighted.
- 56 tests (9 new). Ruff clean.

**Unverified:**
- Dark mode and phone-width layout (only checked at 1280px, light).
- The coverage-drop display on real drops bigger than a point or two; tested with fixtures only.
- Everything in the step 1 list below, except live changed postings.

### 2026-11-21: step 3

- Procrastinate added (approved). `indexer worker` runs a manager task every minute that queues due sources, fails stalled runs and stalled jobs; `refresh_source` runs one source with a per-source lock. Compose has a `worker` service.
- Closure rules 1, 2, 5 and 6, the zero-result and 40%-drop safety checks with `indexer alerts release`, failure backoff, and `fetch_failures` rows for every failed request (`indexer/closures.py`, `indexer/pipeline.py`).
- Alerts table and `indexer alerts` commands; alert types zero_results, listing_drop, coverage_drop, repeated_failures, stalled_run. Dashboard `/alerts` (read-only) and an open-alerts tile.
- Per-host rate limit shared through Postgres (`host_rate_limits`) for the worker and `indexer run`.
- Seeding spreads new sources' first runs over 12 hours.
- **Done-when tests:** `test_simulated_outage_closes_nothing` and `test_removed_job_closes_after_two_clean_runs_and_reopens` in `tests/test_closure_rules.py`. 71 tests in all, ruff clean.
- **Live:** the worker container ran stripe, gitlab and airbnb (never run before) on its own: all `ok`, 1,226 new postings, no fetch failures. The three ran at once and made 1,229 requests in 632 s, 1.94 per second, so the shared 2/s limit for `boards-api.greenhouse.io` held.

**Unverified:**
- A closure, a held drop or an alert from live data: so far only from fixtures. The first scheduled runs of the other 8 sources are due around 23:55 UTC today; their 60 missing postings from today's runs should close then if still absent.
- Two workers at once (the limiter and claim queries are built for it; only one worker has run).
- Stalled-job recovery after killing a worker mid-run.
- The worker over a long period (memory, connection pool).

### 2026-11-21: step 4

- `companies` and `jobs` tables with a weighted `tsvector`, `pg_trgm` indexes and `postings.job_id`. `indexer/jobs.py` keeps jobs in step with postings from the pipeline and closures; `indexer reindex-jobs` rebuilds them all.
- `indexer/search.py`: full-text search, company/location/remote/type/platform/date/status filters, keyset cursors. Shared by `GET /v1/jobs` and the public search page.
- API: `GET /v1/jobs`, `/v1/jobs/{id}` (every source and apply link), `/v1/companies`, paged `/v1/sources` with last run, `POST /v1/sources` (admin token), `/v1/stats` with jobs and companies. Guide in `docs/api.md`.
- Public pages: `/` search and `/jobs/{id}`. Dashboard moved to `/dashboard/`.
- Company-name normaliser `indexer/normalise/company.py`.
- **Done-when tests:** `tests/test_search.py`: keyword (stemming, phrases, exclusions, ranking), company and location filters, combined filters, and paging with limits 1–3 returning every result once in order. 87 tests in all, ruff clean.
- **Live:** reindexed 2,226 postings into 2,226 jobs and 11 companies in 2.8 s. Searches take 10–40 ms. Spot checks: "backend engineer" ranks title matches first; "machine learning" + London; Stripe + Dublin; "product designer" as a phrase. Found and fixed: exclusions flattened every score to zero. Checked the search page at desktop width and the job page at phone width in headless Chrome.

**Unverified:**
- Search speed at scale: 2,226 jobs is tiny. The indexes are in place but untested at 100,000+.
- Ranking quality beyond spot checks.
- The API under concurrent load.

### 2026-11-21: step 5, connectors (in progress)

Group A1 connectors, one commit each. Process per platform: probe the endpoint live, save trimmed fixtures, write the connector and tests, `indexer seed-candidates` to find ~50 boards with jobs from the ats-scrapers list, run a few through the database twice, write `docs/connectors/<platform>.md`.

- **New command** `indexer seed-candidates PLATFORM CSV`: dry-runs candidates (listing only) in a fixed shuffled order and writes those with at least one job to `seeds/<platform>.yaml`, keeping existing entries.
- **Changed run status rule:** a posting that fails validation no longer makes the run `partial`; it is counted in the new `runs.invalid_count` and shown on the runs page. Found on OpenAI's board (one posting with an empty title), which would otherwise never have been able to close anything. Partial now means only failed fetches, as CLAUDE.md defines it.
- **Ashby:** done except two scheduled runs. 50 boards seeded; live runs of 5 boards (1,330 jobs, 1 invalid), second runs unchanged.
- **SmartRecruiters:** done except two scheduled runs. 50 companies seeded; live runs of 4 (180 valid postings), second runs unchanged with no detail requests. ASML posts link-out jobs with empty descriptions (counted invalid). `seed-candidates` now validates a 3-posting sample with details, because detail platforms can't validate from the list alone.
- **Workable:** done except two scheduled runs. 50 accounts seeded; five largest run twice (1,449 jobs, none invalid, second runs unchanged). The widget repeats a job per location (CXG: 1,580 rows, 559 jobs); rows are merged by shortcode. Rate limit 0.5/s; no 429s seen.
- **Recruitee:** done except two scheduled runs. 50 companies seeded; five run twice (245 offers, none invalid, second runs unchanged). Fixed-term full-time offers are classed as temporary.
- **Personio:** done except two scheduled runs. 50 companies seeded; six run twice (125 positions, none invalid). XML feed in the default language, English feed for empty ones, job pages (JSON-LD or the description blocks) when the feed is off. Added a shared JSON-LD reader (`indexer/normalise/jsonld.py`) that the job board connectors can use.
- **Pipeline fix:** a posting whose detail arrives while its record stays the same now has its payload saved, so the detail is reused next run instead of fetched again (seen as repeated detail calls on Personio).
- **Teamtailor:** done except two scheduled runs. 50 companies seeded; five run twice (256 jobs, 3 invalid for having no location). RSS feed, one request; no item cap seen.
- **Pinpoint:** done except two scheduled runs. 50 companies seeded; five run twice (499 postings, none invalid). Posting dates come from each job page's JSON-LD (new/changed postings only). Shared normaliser: fixed-term now maps to temporary on every platform.
- **Breezy HR:** done except two scheduled runs. 50 companies seeded; five run twice (215 positions, none invalid). Descriptions from job pages (JSON-LD, else the page's description block). Added a shared salary-text parser (`parse_salary_text`).
- **Rippling:** done except two scheduled runs. 50 boards seeded; five run twice (250 jobs, none invalid). List plus a detail call per new/changed job, all on api.rippling.com.
- **JOIN.com:** done except two scheduled runs. 50 companies seeded; five run twice (68 jobs, none invalid). Company page for the id (domain-checked), JOIN's internal GraphQL list, job-page JSON-LD. Uses an internal API: terms of use matter more here. The shared fetch layer gained `post_json` (also needed for Gem and Workday).
- **Gem:** done except two scheduled runs. 50 boards seeded; five run twice (475 jobs, none invalid). Gem's internal GraphQL batch endpoint at 1 request/second; unknown boards look empty.
- **Trakstar:** done except two scheduled runs. 50 accounts seeded; five run twice (1,069 openings, none invalid). Paged feed plus one job page per run to catch accounts that left Trakstar (untested against a real one). No posting date exists. The fetch layer gained `allow=` for reading error pages.
- **Dayforce:** done except two scheduled runs. 50 sites seeded (identifier `tenant/board`); five run twice (692 jobs, none invalid). Rows per location merged by reference number. Hiring rates have no period; currency from country for six countries.
- **Workday:** built; 15 sites seeded (not 50). Facet split for sites over the 2,000 cap is tested against Accenture's real facet layout but not run live. Cloudflare answered 429 after ~300 requests in 15 minutes across tenants; even at 0.25/s one tenant (ILB) gets 429 on every search and another (CSI) on some details. **Workday is not done:** rung 1 isn't enough for every tenant, and rung 2 (`curl_cffi`) needs Tenny's approval.
- **Rate limits are now per domain** (`rate_key`): all of `{tenant}.wdN.myworkdayjobs.com` share one budget, likewise every `{company}.recruitee.com` etc. Workday runs at 0.25/s.
- **Found and fixed: the worker was silently failing new platforms.** Its image predated the new connectors, so 54 scheduled refreshes raised "no connector" before a run row existed: nothing on the dashboard, no alert, and the sources' next run pushed 12 hours out. Now a run that can't start is recorded as a failed run (`NoConnector`) with backoff and alerts, and the 54 sources were requeued. **Lesson: rebuild the worker after every connector change** (`docker compose up -d --build`).

### 2026-11-21: step 6

- `indexer/dedupe.py`: apply URL, requisition and content rules; same-platform requisition veto; blocked clustering that never joins two postings of one source. `jobs.py` matches new and changed postings into shared jobs and splits ones that stop matching.
- Labelled set of 200 real pairs (`tests/fixtures/dedupe/pairs.json.gz`) from 135 companies live on 2+ boards; labels by Claude, not yet reviewed by a person. 16/20 found, 0 false merges.
- Live: Alector, SnapMagic, Kalshi and NextRoll added on two boards each; 15 jobs merged.
- Dashboard `/dashboard/duplicates`: merged groups and near misses.
- **Found and fixed while labelling: placeholder jobs in the index.** Unused Pinpoint accounts show Pinpoint's sample jobs in hipster ipsum ("Head of DEI - UK"). Three seeded boards (groupon, ringier, tileshop) were only that: their 15 postings were deleted, the sources deactivated and replaced by three real boards. Now any posting with filler text is invalid on every platform, and a Pinpoint board that is mostly filler fails as `SourceNotFound`.

**Unverified:**
- The labels (Tenny to spot-check `tests/fixtures/dedupe/pairs.json.gz`).
- The matcher has been tuned on its own test set; a second labelled set would measure it fairly.
- Job boards (group D), the main future source of duplicates.

### 2026-11-21: step 7, Group A2 (in progress)

- **BambooHR:** done except two scheduled runs. 50 companies seeded; six run twice (97 jobs, none invalid). `/careers/list` JSON plus a detail call per new/changed job. `locationType` codes inferred from data.
- **JazzHR, iCIMS, Jobvite:** done except two scheduled runs. 50 sources each. JazzHR: list page + job pages (JSON-LD, else the page block; inactive accounts detected). iCIMS: paged search ("Page x of y") + job pages. Jobvite: ranged search pages with boundary re-reads + job pages (meta line when no JSON-LD).
- **Shared:** a shorter spelling of a place ("Laurel, Maryland") now gives way to a fuller one ("Laurel, Maryland, United States") in `unique_locations`; postings whose location lists change record that once on their next run.
- **PageUp:** done except two scheduled runs. 50 sites seeded; RSS feed per site (every job, full descriptions), one request per run.
- **Taleo (Business Edition):** done except two scheduled runs. 50 sites. Search pages by `rowFrom` + job pages; sidebar fields read by keyword (place, pay, type, the employer's own requisition number). Sites that show no place anywhere are left invalid, not guessed. A live partial run (one job page failed) closed nothing and the next run filled it in.
- **Paylocity:** done except two scheduled runs. 50 companies. `window.pageData` JSON on the careers page + job pages (JSON-LD, else the page's labelled sections).
- **Shared:** `indexer seed-candidates` no longer stops on one candidate that raises.
- **SAP SuccessFactors:** done except two scheduled runs. 64 sites. `/sitemal.xml` RSS feed per site. Feeds list a job once per locale; copies are collapsed only where the page language proves it (see the docs page). Legacy `career{N}.successfactors.com` pages not handled.
- **Oracle Recruiting:** done except two scheduled runs. 50 sites. Public REST requisitions (200 a page) + details. Tolerates Oracle counting one job it never serves (1 per 1,000).
- **Cornerstone (CSOD):** done except two scheduled runs. 50 sites. The careers page's anonymous token + regional job search (full advert text in the list); one token renewal on a 401.
- **ADP Workforce Now:** done except two scheduled runs. 50 career centres. Public requisition JSON + per-requisition descriptions; skips by rows served (some centres cap pages at 20).
- **UKG Pro Recruiting (`ultipro`):** done except two scheduled runs. 50 boards. The board's own search (POST, 50 a page) + opportunity pages (embedded detail object). A DNS-failure partial run closed nothing and the next run filled in.
- **Paycom:** done except two scheduled runs. 50 portals. The portal's anonymous session + preview search (re-read up to three times if the list shifts) + job postings with Google Jobs JSON-LD.
- **Phenom:** done except two scheduled runs. 50 sites (all on employers' own domains; added by `host/country/lang`). Search page CSRF + `POST /widgets` (100 a page) + job pages (JSON-LD, else the page data block). Follows the path the site lands on (Philips: `/na/en`).
- **Eightfold AI:** done except two scheduled runs. 56 tenants. PCSX search (10 rows a page; the count is of rows, and jobs can repeat) + position details. About a third of the list is behind Cloudflare (needs rung 2).
- **Avature:** partial. 61 portals (a re-seed with the better label handling added 32). SearchJobs list (25 a page, legend checked) + job pages with per-employer fields matched by keyword. Gaps: WAF-blocked portals (Delta, CBRE, need rung 5), other templates (Deloitte US, Australia Post), JavaScript-only searches.
- **Group A2 complete** (16 of 16 built; Avature partial, Eightfold and Workday-style blocks need rung 2).

### 2026-11-22: step 10, Group C

- **Works on one board each (the vendor's own):** Kula.ai, FirstStage, GoHire, HireHive, on a new `ListPageJsonLdConnector` (careers page links + JSON-LD job pages). No customer lists were found, so each is short of three employers.
- **Blocked:** Polymer (Cloudflare challenge; rung 2 or 5).
- **No live boards found:** Deel, WeRecruit, Recooty, HiringThing (white-label), Paradox, TriNet. Each has a docs page with what was tried.

### 2026-11-22: step 9, Group B

- **Employer candidates** for all 15 platforms come from OpenPostings' `jobs.db` (no licence: URLs only, each checked live; open item for Tenny).
- **Comeet** (50): the careers page's embedded `COMPANY_POSITIONS_DATA`, full text, one request per employer.
- **Dover** (50): careers-page slug → company id → job groups, plus each job's portal resource for its text and pay.
- **HiBob** (50): `/api/job-ad` with the `companyIdentifier` header the page sends; full text, pay fields.
- **Manatal** (50): the public jobs API (paged, full text). **Freshteam** (50): the careers page's links + job pages' JSON-LD. **Hireology** (50): its public careers API.
- **Zoho Recruit** (50): the careers page's embedded jobs; when a site leaves a description out, the job page's escaped `JSON.parse('…')` has it. **Paycor** (50): one careers page per client + job pages' labelled cells. **Rival** (22, all the list had with jobs): paged careers + JSON-LD. **HireBridge** (50): one list page + job pages' labelled blocks. **CareerPlug** (50): paged list + JSON-LD. **talentReef** (50): the career page's settings → our own query on its posting search. **BrassRing** (41): the site's own search request (token, session, settings) + job details for text, place, pay and employer.
- **Database runs (two each, 2026-11-22), all `ok`, second runs unchanged at 1 to 3 requests:** one small employer per platform for Comeet, Dover, HiBob, Manatal, Freshteam, Hireology, ApplicantPro, iSolvedHire (1 job without a place, invalid), Zoho Recruit, Paycor, Rival, HireBridge.
- **ApplicantPro / iSolvedHire** (one engine): careers page `domain_id` → `/core/jobs/{id}` JSON + job pages' JSON-LD; 50 seeded on each.

### 2026-11-22: step 8, Group D job boards (in progress)

- **Shared closure signal (CLAUDE.md section 8, rule 4):** connectors can say a listed job is over (`is_gone`); it then counts as missing, so the usual two-clean-runs rule closes it. The pipeline reports these as `gone`.
- **Sitemap + JSON-LD family** (`families/jsonld.py`, docs/connectors/jsonld-boards.md): robots.txt sitemaps, indexes followed (job-looking ones preferred, platform skips), gzip, every sitemap required; listing pages' `JobPosting`; a 404/410, removed markup or past `validThrough` is gone.
- **Built:** JBoard.io (17 boards), SmartJobBoard (10; its sitemap has no jobs, so its paged list), Niceboard (6), WP Job Manager (4), Jobboardly (4), Jobiqo (3), Wiley Madgex (2), JobKit (1). Madgex and JobKit are short of the three-board target. More boards came from fingerprinting the 590 hosts in the awesome-job-boards list.
- **Very large boards:** JBoard boards that backfill aggregator jobs (usa.jobs 139,774 listings, Hiring Our Heroes 106,881, jobs-in.com 83,079) are left out of the seeds and deactivated: a first read takes a day or more at 1/s. Seed entries can now carry `refresh_hours` (Chronicle Jobs and ApartmentJobs: 72).
- **Finding boards** is the slow part: footers aren't indexed, the Common Crawl index timed out, and vendors' customer lists mix platforms. Boards are kept only when their markup shows the platform.
- **Database runs (two each, 2026-11-22), all `ok`, second runs unchanged:** JBoard privatehouseholdjobs.com (19), charityjobs.ie (41), jobs.cisontario.ca (49); Niceboard jobs.aicad.org (10, plus 1 gone each run), jobs.aiacolorado.org (13, 3 invalid: no place in the JSON-LD), jobs.nonprofittalent.com (63); Jobiqo jobs.nytimes.com (119), miamijobs.com (174); WP Job Manager jobs.ogv.energy (16). Second runs cost 2 to 9 requests (sitemaps only). A gone listing isn't stored, so its page is read again on each run.
- **Madgex boards closed:** Guardian Jobs, New Scientist Jobs and PharmiWeb.Jobs now show closing notices.
- **Not built, each with a docs page saying why:** JobBoard.io and JobBoardFire (boards behind Cloudflare JavaScript challenges: need rung 2 or 5), jobBoardHQ (boards found, JSON-LD on job pages, but no sitemap and script-driven search paging; built 2026-11-26), ejobsitesoftware.com (boards' sitemaps list the vendor's demo), and no live boards found for Talenetic, JobMount, CareerSiteCloud, JobBoard.com, Artha, jobboardsoftware.com, Nodex, eJobBoard (reported discontinued).
- **Shared block detector (CLAUDE.md section 7, missing until now):** `indexer/transport/blocks.py` recognises AWS WAF, Cloudflare, Imperva and Akamai challenge or deny pages, including 2xx ones (Delta's Avature portal answers `202` with an empty body). A blocked response raises `Blocked` (no status, so no connector reads it as "not found"), isn't retried, and the run fails with error class `Blocked`. Escalation stays a person's decision.

## After a restart

```bash
cd /home/tenny/Desktop/vaya
docker compose up -d          # database data persists in the pgdata volume
export DATABASE_URL=postgresql+psycopg://indexer:indexer@localhost:5433/indexer
uv run pytest -q              # should be 410 passed
uv run indexer runs           # recent runs, now scheduled by the worker
uv run indexer alerts         # anything to look at
uv run indexer export-checklist   # refresh docs/coverage.md
docker compose logs -f worker # what the scheduler is doing
# search: http://localhost:8001/  dashboard: http://localhost:8001/dashboard/ (checklist: /dashboard/checklist)
# rebuild after code changes: docker compose up -d --build app worker
```

A worker built before a connector existed records `NoConnector` failed runs. After rebuilding, re-queue those sources:

```bash
docker compose exec -T db psql -U indexer -d indexer -c "
with latest as (select distinct on (source_id) source_id, error_class from runs order by source_id, id desc)
update sources s set consecutive_failures = 0, next_run_at = now() + random() * interval '30 minutes'
from latest l where l.source_id = s.id and l.error_class = 'NoConnector';"
```

## Session: rung 2 (2026-11-22)

Tenny approved `curl_cffi` for rung 2.

- **Rung 2 built** (`indexer/transport/fingerprint.py`): `curl_cffi` wrapped as an httpx transport, so rate limits, retries, block detection and failure records are unchanged; our own user agent is still sent. A run's transport is the connector's default, then the platform's override, then the source's: `indexer transport set|show`, or `transport:` in a seed file. `--client fingerprint` on a dry run or `seed-candidates` tries it without changing anything. Runs record the rung used.
- **What rung 2 reached:** Workday (blocked tenants list fully; platform set to rung 2; 41 new sites, 56 in all; first seven scheduled runs ok with no 429s). JobBoard.io passes Cloudflare, but no live customer board is known. Polymer, JobBoardFire and the challenged Avature portals still challenge (rung 5 only).
- **Eightfold wasn't blocked:** its 403s say the newer search "is not enabled" for the tenant. The connector now falls back to the older jobs API (`/api/apply/v2/jobs`); Albemarle ran twice in the database (60 jobs; 67 then 7 requests). 78 tenants seeded (22 new).
- **Scheduler bug fixed:** the manager shared the worker's slots with source runs; four long first runs held them for over an hour, so nothing was scheduled and stalled jobs weren't failed. The manager now has its own one-slot worker and a queueing lock.
- **Seeding shared no rate limit with the worker:** re-seeding Eightfold while the worker ran reached about 4 requests a second at `eightfold.ai`, and AWS WAF answered a captcha for every tenant for a few minutes (the worker's runs included; recorded as `Blocked`, nothing closed). `seed-candidates` now uses the shared Postgres limiter.
- **Seed files:** rewriting one (`seed-candidates`) used to drop entries' `refresh_hours`; it now keeps them and the `transport:` override.
- **Not tested:** rung 2 over days (Cloudflare may still rate-limit it); Workday's large employers; the older Eightfold API's paging while jobs change; JobBoard.io boards (none found).

## Session: outage, seeding gaps, jobBoardHQ, scheduler throughput (2026-11-26)

- **Outage, 2026-11-23 13:20 to 2026-11-26 06:40 UTC:** the `db` and `app` containers were gone (not stopped: removed; cause unknown) and the worker, the only service with a restart policy, crash-looped 946 times on `failed to resolve host 'db'`. Before that, nothing ran from 2026-11-22 19:00 to 2026-11-23 13:00 either (the machine was presumably asleep). `docker compose up -d` brought them back on the `pgdata` volume, data intact. All three services now have `restart: unless-stopped`. Nothing closed: closures count clean runs, not time.
- **Seed files ahead of the database:** 11 platforms' seed files had never been loaded (`indexer seed` not run after `seed-candidates`): CareerPlug and talentReef (50 each, 0 in the database), Avature (61, 29), jobboardly, niceboard, wpjobmanager, and the one-board Group C platforms (FirstStage, GoHire, HireHive, Kula, JobKit). Each file was a strict superset of the database rows; seeded, 141 sources added (2,198 → 2,339 before jobBoardHQ).
- **jobBoardHQ built** (`indexer/connectors/jobboardhq.py`, docs page rewritten): the search page's WebForms postbacks (100 rows a page, then `Page` N). New `FetchContext.post_form` (form-encoded POST through the same limits, retries, block detector and failure records). Two findings: ASP.NET leaves the postback script and `__EVENTTARGET` fields out for our user agent, but honours a postback that carries them; and a text input without a value must be sent empty (sending "on" made the board answer "location invalid"). A board showing "only the top N jobs" fails the run. 6 boards seeded from 18 candidates (seven capped at 500 or 1,000, one stale, one duplicate host, three empty). Two database runs of Lyntris: 71 new (73 requests, 76 s), then 71 unchanged (2 requests).
- **Scheduler throughput:** after the restart only 67 runs finished an hour against 2,137 queued jobs (over 30 hours to drain a 12-hour interval). Cause: three Eightfold first runs held 3 of the 4 slots for an hour, sharing one `eightfold.ai` request budget. Each refresh job now locks its host's rate-limit unit (`scheduler.run_lock`: the source URL's `rate_key`, else a host-led identifier, else the platform), so Procrastinate gives free slots to other hosts; default concurrency 4 → 8. The jobs already queued were re-locked in place. Ten minutes later: 39 runs in 10 minutes (about 234 an hour), 8 slots on 8 hosts, backlog 2,077 (about 9 hours to drain).
- **Measured serial refresh per host** (median run × sources, 2026-11-26): Phenom 5.6 h, Eightfold 5.2 h, BrassRing 1.6 h, the rest under 1 h; all inside the 12-hour interval with one run per host at a time.
- **Worker restarts orphan runs:** each rebuild killed the runs in flight (about 16 today); they stay `running` until the reaper fails them after 2 hours (`StalledRun`, counted as a failure). `run_workers` installs no signal handlers, so a stop doesn't wait for runs to finish.
- **Not tested:** jobBoardHQ scheduled runs (queued behind the backlog); the host lock over a full day; whether 8 slots strain the database pool under load (the limiter takes one short connection per request); a capped board split by its filters.

## Session: alert upsert fix (2026-11-28)

- **State on arrival:** stack up (since 2026-11-27 06:53 UTC), 2,345 active sources, about 260,000 open postings. Gaps in runs on 27–28 Nov (10:06–18:36 and 20:18–06:36 UTC) were the machine suspending, not an outage (`journalctl | grep 'PM: suspend'`); 1,657 jobs queued afterwards.
- **Bug fixed:** `raise_alert` failed with `ProgrammingError` ("no unique or exclusion constraint matching the ON CONFLICT specification") from the 11th call on one connection: psycopg prepares the statement after 5 runs, Postgres moves to a generic plan after 5 more, and the bound `status != 'resolved'` predicate can't be matched to the partial index `ux_alerts_unresolved`. The failure took its run down (3 runs: JazzHR, BambooHR, JOIN). The predicate is now literal SQL. Regression test runs it 15 times on one session; fails on the old code, passes now. 435 tests pass. App and worker rebuilt (runs in flight at the rebuild will show as `StalledRun` after 2 hours).
- **Scheduled runs use the placeholder user agent:** the worker has been refreshing third-party sites since 2026-11-21 with `+contact-pending`, though `docs/deployment.md` says a real contact is required before scheduled runs.
- **Not tested:** the fix on the live worker over a day (check that no new `ProgrammingError` runs appear).

## Challenge page check (2026-11-28)

Read the challenge page and Vaya's Terms of Service. Gaps against them, for Tenny to prioritise:

- **Deadline 30 Nov 2026** ("Enter by"; entry or completion is unclear, ask the poster). Submission needs a connected repository and a **working demo**, so the deferred deploy, GitHub remote, dashboard login, API keys and user-agent contact are now on the critical path.
- **Coverage:** the page wants working coverage on *every* platform. Live now: 54 platforms with 3+ sources that ran ok; 6 with 1–2 (firststage, gohire, hirehive, jobkit, kula, madgex); 18 with none (16 "no live boards found", polymer and jobboardfire blocked; ejobsitesoftware has boards but isn't built).
- **"Sites powered by those platforms":** custom-domain detection isn't built.
- **Terms:** AI-generated work must be disclosed (README has no statement yet); the submission must not infringe third-party rights (the OpenPostings employer list).
- The page's platform list matches `indexer/catalogue.py` exactly.

## Session: dashboard login, API keys and rate limits (2026-11-28)

- **Dashboard login** (`indexer/auth.py`, `indexer/web/login.py`): one password from `INDEXER_DASHBOARD_PASSWORD`; a correct one sets an HMAC-signed, HttpOnly, SameSite=Lax cookie (path `/dashboard`, 7 days, Secure over HTTPS) keyed by `INDEXER_SECRET_KEY` and the password, so changing the password ends every session. No password set: every dashboard page answers 503 (fails closed). 10 failed logins per IP per 15 minutes, then 429. After login it returns only to `/dashboard…` paths. The form is parsed by hand, so no multipart package was added. Log out from the header.
- **API keys and limits:** every `/v1` route goes through `api_access`. A key (`indexer api-keys create|list|revoke`, `jik_…`, SHA-256 stored) gets its own per-minute limit (default 600); without a key, `INDEXER_API_ANON_PER_MINUTE` per client IP (default 30; 0 requires a key); the admin token is unlimited. Fixed one-minute windows in a new `rate_counters` table, counted in their own transaction; the manager deletes windows older than a day. `X-RateLimit-*` headers, 429 with `Retry-After`. `/docs` has an Authorize button.
- **Migration** `f3c9a1b7d2e4`: `api_keys`, `rate_counters`.
- **Local `.env`** (gitignored) now holds a generated dashboard password and secret key, so the local dashboard keeps working.
- **Checked live** on the rebuilt stack: dashboard redirects to login, wrong password 401, right password then 200; anonymous `/v1` shows the 30/min headers; a 2/min key gave 200, 200, 429, then 401 after revoking (the test key stays in the table, revoked); public search unaffected; manager jobs succeed with the cleanup.
- 449 tests (14 new in `tests/test_auth.py`; dashboard tests now log in through a `signed_in` fixture).
- **Not done / not tested:** client IPs behind a reverse proxy (`FORWARDED_ALLOW_IPS` must be set at deploy; documented in `docs/deployment.md`); the Secure cookie flag over real HTTPS; no API key self-service (operator issues keys); the public search page itself isn't rate limited.

## Session: rung 5, headless browser (2026-11-28)

Tenny approved Playwright ("approve playwright"). nodriver was recommended against: its purpose is hiding automation from bot checks, against rule 6.

- **Built** `indexer/transport/browser.py`: Playwright Chromium wrapped as an httpx transport, like rung 2, so limits, retries, failure records and the block detector are unchanged. GET renders the page in a fresh tab (raw body for non-HTML); other methods use the browser context's request API, sharing its cookies. Our own user agent; no stealth, no captcha solving; images, fonts and media skipped. A JavaScript check that passes by itself (Cloudflare title, `cf-mitigated` or `x-amzn-waf-action` header) is waited out for up to 15 s; one that stays fails the run as `Blocked`.
- **Block detector:** Cloudflare injects its challenge-platform script into ordinary pages, which a rendered DOM keeps; for pages the browser rendered (`x-indexer-rendered`) only the title and headers count. (Found on a real 404 at `jobs.polymer.co/sitemap.xml`.)
- **Queueing:** sources whose transport is `browser` (`indexer transport set <target> browser`, or `transport:` in a seed file) go to their own `browser` queue, worked by its own worker (`--browser-concurrency`, `INDEXER_BROWSER_CONCURRENCY`, default 1). `--client browser` works for dry runs and `seed-candidates`.
- **Docker:** Chromium's headless shell and system libraries in the image (`libatomic1` first, for Playwright's Node); worker `shm_size: 512mb`. Image 445 MB → 1.43 GB. CI installs Chromium too.
- **Live, 2026-11-28 (a handful of requests):** Polymer (`jobs.polymer.co`) now 200, no challenge, but no employer boards known yet. JobBoardFire: still Cloudflare's challenge in the browser → documented as blocked. Avature Delta: the AWS WAF check passes by itself and the job list loads; a dry run listed 10 jobs, all invalid (no place on Delta's template). Chromium also checked inside the rebuilt worker container (Delta 200).
- 458 tests (9 new in `tests/test_browser.py`, against a local server).
- **Not tested:** a scheduled browser run (no source is set to `browser` yet); memory under several browser runs; Polymer boards (none found); Delta's template fields.

## Session: Polymer, Avature Delta, browser politeness (2026-11-28)

- **Polymer built** (`indexer/connectors/polymer.py`, Group C → working). The boards are behind Cloudflare, but Polymer's documented public job board API (`api.polymer.co/v1/hire/organizations/{slug}/jobs`, then `/jobs/{id}`) answers plain HTTP, so rung 1. `meta.total` counts pages, not jobs. 43 candidates from the Common Crawl URL index → 21 boards with jobs (`seeds/polymer.yaml`, names from the API). Scheduled runs: 16 of 21 ok and complete in the first half hour, 74 open jobs; the rest were due within 20 minutes. Paging past page 1 unseen live (largest board 18 jobs).
- **Avature, Delta's template:** legend in `.pagination__legend`, place only on the list card. Delta seeded at rung 5 (`transport: {client: browser, rate_per_host: 0.25}` on that source; seed entries can now carry their own `transport:`). Scheduled run: ok, complete, 141 jobs, 156 requests.
- **Avature bug (since 2026-11-22):** identifiers are stored lower-case, but portal paths are case-sensitive (`en_US`), so 6 seeded locale portals always failed as `SourceNotFound`. The connector now takes the base URL from the source's `url`, which keeps the case. FM Logistic ok, Leonard Cheshire partial (104 jobs); TQL, Zung Fu, DH Careers then hit the 406 block below and retry on backoff.
- **Avature answered 406 "Request not processed" to every portal** (including CDCN) for a while after Delta's first browser run, then 200 again within the hour. Cause, most likely: a browser page loads its own scripts, stylesheets and third-party trackers (about 40 requests a Delta page) that the fetch layer's rate limit doesn't see. **Fixed in the browser transport:** stylesheets and other sites' requests are skipped (except AWS WAF's and Cloudflare's check services), and the page's own sub-requests are now added to the run's request count. Nothing closed (failed runs close nothing).
- 469 tests.
- **Not tested:** Delta's second scheduled run with the new filters (whether the AWS WAF check still passes with third-party requests limited to the check hosts); sub-requests that finish after a run's last page aren't counted; Polymer paging.

## Session: the 17 platforms with no working source (2026-11-28)

Tenny asked for every possible route to the 17. **10 now have a connector and live sources; 7 are still documented as unreadable.**

| Platform | Sources | How they were found | Rung |
| --- | --- | --- | --- |
| WeRecruit | 50 | `careers.werecruit.io/sitemap.xml` (all 1,220 companies) | 1 |
| Deel | 50 | Common Crawl index, `jobs.deel.com/*` | 1 |
| Recooty | 50 | web search → `jobs.recooty.com/sitemap.xml` | 1 (0.5/s) |
| HiringThing | 23 | web search for `*.hiringthing.com` | 1 |
| TriNet Hire | 15 | web search for `app.trinethire.com/companies/…` | 5 |
| ejobsitesoftware | 6 | the vendor's client page | 1 |
| JobBoard.io | 6 | Common Crawl index, `*.jobboard.io` | 2 |
| Nodex | 2 | testimonials, footer "Recruitment website by Nodex" | 1 |
| CareerSiteCloud | 1 (WPP, 2,129 jobs) | web search | 1 |
| JobBoard.com | 1 | HotLizard press releases | 1 |

- **Still none:** Artha, Talenetic, jobboardsoftware (Exenzo), JobMount, eJobBoard, JobBoardFire, Paradox. What was tried is on each page ("Tried again 2026-11-28"). Paradox: big customers only embed its chat assistant; its own career site now redirects to Workday. JobMount's and CareerSiteCloud's vendor sites answer 403 to every client.
- **Common Crawl's index answered for JobBoard.io, WeRecruit and Deel, then closed every connection** (HiringThing, Recooty, CareerSiteCloud, JobBoardFire queries). Web search found those instead. Retry Common Crawl for JobBoardFire and more CareerSiteCloud/HiringThing hosts.
- **Shared code:** the list-page JSON-LD connector also reads JSON-LD `ItemList` URLs (Deel renders its links with JavaScript) and has a `check_list_page` hook for "not found" pages served with 200. The JSON-LD reader accepts raw newlines in strings (Recooty), drops "-"/"0" address placeholders (CareerSiteCloud, ejobsite) and repeated regions (Nodex); the JSON-LD board family undoes descriptions escaped twice (JobBoard.com).
- **Politeness:** Recooty drew a Cloudflare challenge after 8 pages at 1/s; 0.5/s passed 12 in a row, so the connector paces at 0.5/s. TriNet Hire runs in the browser queue at 0.5/s. ejobsite fixtures had posters' personal emails replaced; the connector doesn't keep them.
- **Seeds loaded 2026-11-28 13:40 UTC** (204 sources); their first runs were pulled forward to within 30 minutes so two scheduled runs land before 30 Nov. App and worker rebuilt together.
- 495 tests (14 in `tests/connectors/test_found_platforms.py`, 8 ejobsite, 4 JobBoard.io).
- **Not tested:** second scheduled runs; WeRecruit companies with only an English site; Recooty's Cloudflare behaviour over a whole run; TriNet's browser runs beyond the seeding sample.

## Session: hosting choice and deploy prep (2026-11-29)

- Compared hosts (prices in `docs/operating-costs.md`). Tenny chose DigitalOcean (8 GB droplet, New York) and approved Caddy for HTTPS. Card payment was then declined by the bank, and Tenny does not want to pay $48 a month: still open between the DigitalOcean $200 / 60-day free trial (needs a working card), OVHcloud US VPS-2 (from $8.50), or serving from this machine through a Cloudflare quick tunnel (free; `cloudflared` not yet approved).
- Added: the `caddy` service (`--profile public`) and `deploy/Caddyfile`; `deploy/setup-server.sh`; `indexer smoke-export` and `indexer smoke` (one short dry run per source, no database); new-server steps in `docs/deployment.md`.
- Baseline smoke test from this machine: 70 of 71 platforms passed. JobBoard.com failed because its newest three jobs have a blank company on the site; CareerPlug `iicrc-careers` timed out; SuccessFactors `jobs.gxo.com` listed 0 jobs (to look at).
