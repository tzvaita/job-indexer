# Job Indexer

Pulls job listings from applicant tracking systems and job board platforms into one searchable, continuously updated index. See `CLAUDE.md` for the plan and build order.

**Status:** build steps 0 to 10 are done and step 11's handoff documents are written; a public deployment is deferred. 55 connectors cover the 78 platforms: 34 platforms have three or more working sources and 15 more have one or two; every other platform has a page in `docs/connectors/` saying why (blocked by a bot challenge, or no live boards found). About 2,100 sources and 80,000 open jobs, refreshed on a schedule. Each run is recorded; new, changed and unchanged postings are detected; postings missing from two clean runs in a row are closed (listed-but-expired board listings count as missing); a failed or partial run closes nothing. Jobs are searchable on a public page and through a documented API (`docs/api.md`); the same opening on several sources becomes one job (`docs/dedupe.md`). The dashboard shows the platforms, field coverage, runs, alerts and a coverage checklist. Start with [docs/coverage.md](docs/coverage.md), [docs/deployment.md](docs/deployment.md), [docs/operating-costs.md](docs/operating-costs.md), [docs/dependencies.md](docs/dependencies.md) and, for what's left, `docs/progress.md`.

## Run it

Needs Docker with Compose v2.

```bash
cp .env.example .env          # optional; defaults work
docker compose up -d --build
```

- Job search: http://localhost:8001/
- Dashboard: http://localhost:8001/dashboard/ (password: `INDEXER_DASHBOARD_PASSWORD` in `.env`; without it the dashboard refuses every request)
- API docs (OpenAPI): http://localhost:8001/docs; guide in `docs/api.md`
- Health: http://localhost:8001/health

Three containers: `db`, `app` (API and dashboard; runs database migrations when it starts) and `worker` (the scheduler and source refreshes). Postgres is published on `127.0.0.1:5433` and the app on `127.0.0.1:8001`. Change these with `INDEXER_DB_PORT` and `INDEXER_PORT`.

## Develop

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
uv sync
uv run playwright install --only-shell chromium   # rung 5; browser tests skip without it
docker compose up -d db
export DATABASE_URL=postgresql+psycopg://indexer:indexer@localhost:5433/indexer
uv run alembic upgrade heads              # ours and procrastinate's branch
uv run indexer seed                      # load seeds/*.yaml into platforms and sources
uv run pytest                            # database tests skip when DATABASE_URL is unset
uv run ruff check . && uv run ruff format --check .
```

### Add and refresh sources

```bash
uv run indexer seed                                  # every seeds/*.yaml
uv run indexer add https://jobs.lever.co/spotify --company Spotify
uv run indexer run lever:spotify                     # one source; records a run
uv run indexer run --platform greenhouse             # every active source of a platform
uv run indexer runs                                  # recent runs: seen/new/changed/unchanged/missing
```

`indexer run` and the worker share one per-host rate limit, stored in Postgres.

### Scheduling, closures and alerts

```bash
uv run indexer worker                    # what the worker container runs
uv run indexer schedule                  # queue every due source now (needs a worker)
uv run indexer alerts                    # unresolved alerts; --all for every one
uv run indexer alerts ack 12             # seen
uv run indexer alerts resolve 12 --note "fixed upstream"
uv run indexer alerts release 12         # accept a held drop: close what that run missed
```

- **Schedule:** every source has a refresh interval (default 12 hours) and a `next_run_at`. A manager task runs every minute and queues the sources that are due. Seeded sources get a random first run within 12 hours so they don't all start at once.
- **Failures** back off: 15 minutes, then 30, 60 and so on, up to a day. Three failed runs in a row raise an alert, which resolves itself on the next success. Each failed request is stored in `fetch_failures`.
- **Closing:** a posting missing from one ok, complete run stays open with `missed_runs = 1`. Missing from a second in a row, it is closed. Partial and failed runs close nothing. A closed posting that comes back is reopened.
- **Safety checks:** when a source that had postings lists none, or more than 40% of its open postings go missing in one run, nothing closes and an alert is raised. `indexer alerts release` applies the closures once a person has checked.
- **Other alerts:** a field's coverage dropping (any required field below 100%, or an optional one losing more than 20 points with at least 10 postings), and runs stuck in `running` for over 2 hours.

### Dry run a source

Reads one employer's jobs and prints normalised records. It writes nothing.

```bash
uv run indexer run --dry-run https://job-boards.greenhouse.io/discord
uv run indexer run --dry-run greenhouse:stripe --no-details --limit 5
uv run indexer run --dry-run greenhouse:discord --json > discord.jsonl
```

The summary at the end (sent to stderr) shows run status, request count, bytes and field coverage. Any required field below 100% is flagged.

### Search

`/` is a public job search (keywords, company, location, workplace) and `/jobs/{id}` shows one job with every place it is listed. Descriptions are shown as plain text; the employer's HTML is not rendered until there is a sanitiser.

Search returns **jobs**. Each posting belongs to one job; until deduplication (step 6) that is one job per posting. The pipeline keeps jobs in step with their postings. After restoring a database or changing the search index, rebuild them with `uv run indexer reindex-jobs`.

### Dashboard

| Page | Shows |
| --- | --- |
| `/dashboard/` | Open postings, active sources, runs and failure rate in the last 24 hours, stale sources, and all 78 platforms by build status |
| `/dashboard/coverage` | Heatmap of platforms × fields: share of open postings with each field filled. Each cell links to the postings missing that field |
| `/dashboard/platforms/{slug}` | One platform: coverage now, on the latest run and on the run before; sources; recent runs; sample records with empty fields highlighted (`?missing=salary` filters) |
| `/dashboard/runs` | Every run, newest first, filterable by `status`, `platform` and `source` |
| `/dashboard/alerts` | Alerts by status. Read-only; handle them with `indexer alerts` |

Colour rules: a required field below 100% is red. An optional field is shaded blue by share when the platform provides it, amber when it provides it but none are filled, and grey when the platform does not provide it.

`indexer seed` also adds every platform from `indexer/catalogue.py` (the 78 in CLAUDE.md section 12) as `planned`, so the overview grid is complete before connectors exist.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://indexer:indexer@localhost:5433/indexer` | Postgres connection |
| `INDEXER_USER_AGENT` | `JobIndexerBot/0.1 (+contact-pending)` | Sent with every request. **Set a real contact before scheduled runs.** |
| `INDEXER_REQUEST_TIMEOUT` | `30` | Seconds per request |
| `INDEXER_WORKER_CONCURRENCY` | `8` | Source runs at once in the worker container (one at a time per host) |
| `INDEXER_BROWSER_CONCURRENCY` | `1` | Browser (rung 5) runs at once, on their own queue; each holds a headless Chromium |
| `INDEXER_ADMIN_TOKEN` | empty | Bearer token for `POST /v1/sources`; empty disables it. Never rate limited |
| `INDEXER_DASHBOARD_PASSWORD` | empty | Dashboard login; empty: the dashboard refuses every request |
| `INDEXER_SECRET_KEY` | empty | Signs login cookies; empty: a random key per app start |
| `INDEXER_API_ANON_PER_MINUTE` | `30` | `/v1` requests a minute per client IP without an API key; `0` requires a key (`indexer api-keys create`) |

## Layout

```text
indexer/
  connectors/   base.py, families/, one file per platform
  transport/    shared fetch layer (rate limits, retries, failure log)
  normalise/    shared text, URL, location and salary normalisers
  records.py    JobRecord (Pydantic)
  models.py     SQLAlchemy tables
  pipeline.py   run loop: collect, then apply (diff and save)
  closures.py   closure rules and safety checks
  jobs.py       canonical jobs and their search index, kept in step with postings
  search.py     job search and paging, shared by the API and the search page
  scheduler.py  Procrastinate app: manager and refresh tasks
  alerts.py     raise and resolve alerts
  diff.py       content hashing and per-field change detection
  sources.py    platform and source upserts
  api/          /v1 routes
  web/          dashboard (/dashboard: dashboard.py, routes.py), public search (public.py), templates
  catalogue.py  the 78 platforms, their groups and planned family
  cli.py        `indexer` command
seeds/          one YAML of sources per platform
migrations/     Alembic
docs/connectors one page per connector
```
