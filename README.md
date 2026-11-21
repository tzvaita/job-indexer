# Job Indexer

Pulls job listings from applicant tracking systems and job board platforms into one searchable, continuously updated index. See `CLAUDE.md` for the plan and build order.

**Status:** build steps 0 to 3 are done (step 0's CI has not run yet; see `docs/progress.md`). Greenhouse and Lever sources refresh on a schedule. Each run is recorded; new, changed and unchanged postings are detected, with a change row per changed field; postings missing from two clean runs in a row are closed. The dashboard shows the 78 platforms, field coverage, runs, sample records and alerts. Next is step 4: search and the API.

## Run it

Needs Docker with Compose v2.

```bash
cp .env.example .env          # optional; defaults work
docker compose up -d --build
```

- Dashboard: http://localhost:8001/ (no login yet; do not expose it publicly)
- API docs (OpenAPI): http://localhost:8001/docs
- Health: http://localhost:8001/health

Three containers: `db`, `app` (API and dashboard; runs database migrations when it starts) and `worker` (the scheduler and source refreshes). Postgres is published on `127.0.0.1:5433` and the app on `127.0.0.1:8001`. Change these with `INDEXER_DB_PORT` and `INDEXER_PORT`.

## Develop

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
uv sync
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

### Dashboard

| Page | Shows |
| --- | --- |
| `/` | Open postings, active sources, runs and failure rate in the last 24 hours, stale sources, and all 78 platforms by build status |
| `/coverage` | Heatmap of platforms × fields: share of open postings with each field filled. Each cell links to the postings missing that field |
| `/platforms/{slug}` | One platform: coverage now, on the latest run and on the run before; sources; recent runs; sample records with empty fields highlighted (`?missing=salary` filters) |
| `/runs` | Every run, newest first, filterable by `status`, `platform` and `source` |
| `/alerts` | Alerts by status. Read-only until the dashboard has a login; handle them with `indexer alerts` |

Colour rules: a required field below 100% is red. An optional field is shaded blue by share when the platform provides it, amber when it provides it but none are filled, and grey when the platform does not provide it.

`indexer seed` also adds every platform from `indexer/catalogue.py` (the 78 in CLAUDE.md section 12) as `planned`, so the overview grid is complete before connectors exist.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://indexer:indexer@localhost:5433/indexer` | Postgres connection |
| `INDEXER_USER_AGENT` | `JobIndexerBot/0.1 (+contact-pending)` | Sent with every request. **Set a real contact before scheduled runs.** |
| `INDEXER_REQUEST_TIMEOUT` | `30` | Seconds per request |
| `INDEXER_WORKER_CONCURRENCY` | `4` | Source runs at once in the worker container |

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
  scheduler.py  Procrastinate app: manager and refresh tasks
  alerts.py     raise and resolve alerts
  diff.py       content hashing and per-field change detection
  sources.py    platform and source upserts
  api/          /v1 routes
  web/          dashboard: queries (dashboard.py), routes, templates
  catalogue.py  the 78 platforms, their groups and planned family
  cli.py        `indexer` command
seeds/          one YAML of sources per platform
migrations/     Alembic
docs/connectors one page per connector
```
