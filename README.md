# Job Indexer

Pulls job listings from applicant tracking systems and job board platforms into one searchable, continuously updated index. See `CLAUDE.md` for the plan and build order.

**Status:** build steps 0 to 2 are done. Greenhouse and Lever sources can be added and refreshed from the CLI. Each run is recorded, and new, changed and unchanged postings are detected, with a change row for each changed field. The dashboard shows the 78 platforms, field coverage, runs and sample records. Next is step 3: scheduling, closures and alerts.

## Run it

Needs Docker with Compose v2.

```bash
cp .env.example .env          # optional; defaults work
docker compose up -d --build
```

- Dashboard: http://localhost:8001/ (no login yet; do not expose it publicly)
- API docs (OpenAPI): http://localhost:8001/docs
- Health: http://localhost:8001/health

The app container runs database migrations when it starts. Postgres is published on `127.0.0.1:5433` and the app on `127.0.0.1:8001`. Change these with `INDEXER_DB_PORT` and `INDEXER_PORT`.

## Develop

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12.

```bash
uv sync
docker compose up -d db
export DATABASE_URL=postgresql+psycopg://indexer:indexer@localhost:5433/indexer
uv run alembic upgrade head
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

Postings missing from a run are counted but stay open. Closure rules arrive in build step 3.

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

Colour rules: a required field below 100% is red. An optional field is shaded blue by share when the platform provides it, amber when it provides it but none are filled, and grey when the platform does not provide it.

`indexer seed` also adds every platform from `indexer/catalogue.py` (the 78 in CLAUDE.md section 12) as `planned`, so the overview grid is complete before connectors exist.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://indexer:indexer@localhost:5433/indexer` | Postgres connection |
| `INDEXER_USER_AGENT` | `JobIndexerBot/0.1 (+contact-pending)` | Sent with every request. **Set a real contact before scheduled runs.** |
| `INDEXER_REQUEST_TIMEOUT` | `30` | Seconds per request |

## Layout

```text
indexer/
  connectors/   base.py, families/, one file per platform
  transport/    shared fetch layer (rate limits, retries, failure log)
  normalise/    shared text, URL, location and salary normalisers
  records.py    JobRecord (Pydantic)
  models.py     SQLAlchemy tables
  pipeline.py   run loop: collect, then apply (diff and save)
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
