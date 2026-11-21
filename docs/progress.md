# Build progress

A short note per session: what changed and what is unverified (CLAUDE.md rule 7). The step numbers are from CLAUDE.md section 11.

## Current state

- **Done:** step 1 (spine, Greenhouse, Lever) and step 2 (dashboard v1). Step 0 is done except CI (see open items).
- **In progress:** step 3, refresh rules: scheduler, run statuses, fetch failures, closures, safety checks, alerts. Done when a simulated outage closes nothing and a removed job closes after two clean runs.
- **Git:** steps 0–2 committed on `main`. No remote.

## Open items to confirm

Tenny chose on 2026-11-21 to move on to step 3 and confirm these later. Tick them off here.

**Blocking step 0 (needs Tenny):**
- [ ] Create a GitHub repo (public or private), add it as `origin`, push. Public also gives the user agent a contact URL.
- [ ] First CI run passes. The workflow has never run; expect small fixes (it pins uv 0.12.9 and action versions that are untested).
- [ ] Install from a fresh clone: `docker compose up --build` on an empty database serves the empty API and dashboard. So far only checked from the working folder, whose database was already set up.

**Before step 5 (public demo):**
- [ ] Dashboard login (CLAUDE.md section 10). Today the dashboard is open to anyone who can reach the port; Compose binds it to 127.0.0.1 only.
- [ ] Real contact in the user agent (`INDEXER_USER_AGENT`); still `+contact-pending`.
- [ ] Terms of use and robots rules for Greenhouse and Lever (and each later platform).
- [ ] API keys and rate limits on the public API.

**Smaller, any time:**
- [ ] CLAUDE.md section 1 still says "nothing built". Tenny's file; change only with Tenny's OK.
- [ ] Dashboard in dark mode and at phone width: not looked at.
- [ ] Greenhouse sources stripe, gitlab and airbnb have never been run.
- [ ] Real 429/503 responses, EU-hosted Greenhouse and Lever, custom-domain career pages (from step 1, still unverified).
- [ ] Connector checklists: two *scheduled* runs each for Greenhouse and Lever (possible once step 3's scheduler runs).

## Decisions made with Tenny (2026-11-13)

- **Packages approved:** httpx, parsel, pydantic, sqlalchemy, alembic, psycopg[binary], fastapi, uvicorn, jinja2, pyyaml, typer, plus pytest, pytest-asyncio and ruff for development. `uv` is the package manager. Any other package still needs asking first (rule 5).
- **Project root** is this folder, with no `job-indexer/` subfolder.
- **CI** is GitHub Actions (`.github/workflows/ci.yml`). It has never run, because there is no remote.
- **User agent** is `JobIndexerBot/0.1 (+contact-pending)` from `INDEXER_USER_AGENT`. Never use "Vaya" in it. Set a real contact (public repo URL or a dedicated public email) before step 5's scheduled runs.

## Decisions made while building

- **Remote status:** `remote` is `remote`, `hybrid`, `onsite` or unknown, not a yes/no. Lever reports hybrid.
- **Lever company names:** Lever's API has no company name. It comes from the source row (seed files set it).
- **Run phases:** a run first collects from the platform with no database transaction open, then applies everything in one transaction.
- **Detail fetches:** Greenhouse salary needs one request per job. It is fetched only when a posting is new, its listing payload changed, or no detail is stored yet; otherwise the stored detail is reused.
- **Missing postings** are counted on `runs.missing_count` and left open. Closing them is step 3.
- **Tables:** only the tables in use exist so far (platforms, sources, runs, postings, posting_changes). The others in section 5 come with the steps that use them.
- **Platform catalogue:** `indexer/catalogue.py` lists the 78 platforms with their group (A1, A2, B, C, D) and a guessed family. `indexer seed` inserts the missing ones as `planned`. A platform with a connector moves from `planned` to `building`; `live` and `blocked` are set by hand and never overwritten. The group lives only in the catalogue, not in a column.
- **Dashboard has no JavaScript yet.** Step 2 needed none, so HTMX and Chart.js are not loaded. They come in with the source page sparkline.
- **Dashboard has no login yet.** CLAUDE.md wants one before the demo goes live (step 5). Compose only publishes on 127.0.0.1.
- **Stale source:** active, and no `ok` or `partial` run within twice its refresh interval (or none ever).
- **Coverage against the previous run** compares only sources that have both runs, weighted by postings seen, so adding a source doesn't show up as a coverage change.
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

## After a restart

```bash
cd /home/tenny/Desktop/vaya
docker compose up -d          # database data persists in the pgdata volume
export DATABASE_URL=postgresql+psycopg://indexer:indexer@localhost:5433/indexer
uv run pytest -q              # should be 56 passed
uv run indexer runs           # 24 runs: 16 from 2026-11-13, 8 from 2026-11-21
# dashboard: http://localhost:8001/ (rebuild after code changes: docker compose up -d --build app)
```
