# Build progress

A short note per session: what changed and what is unverified (CLAUDE.md rule 7). The step numbers are from CLAUDE.md section 11.

## Current state

- **Done:** step 0 (setup) and step 1 (spine, Greenhouse, Lever).
- **Next:** step 2, the first dashboard: overview, platform page, field coverage, runs. Done when coverage and a sample record with a missing field are visible.
- **Not committed:** everything so far is in the working tree of a fresh `git init` (branch `main`, no commits, no remote).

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
- A *changed* posting in live data. Only tested with fixtures; re-run the seeded sources a day later to see real changes.
- Real 429 or 503 responses. Retries are tested only against mocks.
- EU-hosted Greenhouse and Lever sites.
- Career pages on custom domains (fingerprinting not built).
- Terms of use and robots rules for both platforms.
- The CI workflow.

## After a restart

```bash
cd /home/tenny/Desktop/vaya
docker compose up -d          # database data persists in the pgdata volume
export DATABASE_URL=postgresql+psycopg://indexer:indexer@localhost:5433/indexer
uv run pytest -q              # should be 47 passed
uv run indexer runs           # the 16 runs from 2026-11-13
```
