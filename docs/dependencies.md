# External dependencies

Draft, kept up to date as the build goes; completed at handoff (build step 11).

## Runtime packages (Python)

| Package | Used for | Approved |
| --- | --- | --- |
| httpx | All HTTP requests (through the shared fetch layer) | 2026-11-13 |
| parsel | HTML parsing (`html_to_text`; HTML connectors later) | 2026-11-13 |
| pydantic | `JobRecord` validation, API models | 2026-11-13 |
| sqlalchemy, alembic | Tables and migrations | 2026-11-13 |
| psycopg[binary] | Postgres driver | 2026-11-13 |
| fastapi, uvicorn, jinja2 | API, dashboard and search pages | 2026-11-13 |
| pyyaml | Seed files | 2026-11-13 |
| typer | `indexer` command line | 2026-11-13 |
| procrastinate | Job queue and scheduler on Postgres. Brings in psycopg-pool, python-dateutil and tzdata | 2026-11-21 |

Development only: pytest, pytest-asyncio, ruff. Package manager: uv.

## Services

| Service | Used for |
| --- | --- |
| Postgres 16 (`pg_trgm` extension) | Storage, queue, search |
| Docker Compose | Running db, app and worker |

No paid services, proxies or third-party scraper libraries.

## Data sources

| Source | Licence | Used for |
| --- | --- | --- |
| [ats-scrapers](https://github.com/kalil0321/ats-scrapers) employer lists (`ats-companies/*.csv`) | MIT | Candidate employers for `seeds/*.yaml`, checked live with `indexer seed-candidates` before use. Not a runtime dependency; no code copied. |
| [OpenPostings](https://github.com/Masterjx9/OpenPostings) employer list (`jobs.db`, table `companies`: name, career-page URL, ATS) | **No licence file** | Candidate employers for the Group B seeds, used as leads only: each URL is checked live with `indexer seed-candidates` before it is kept. Career-page URLs are facts; no code was copied (CLAUDE.md rule 4). **Open item:** Tenny to confirm this use is acceptable. |
| [awesome-job-boards](https://github.com/emredurukn/awesome-job-boards) | see repo | Board hosts fingerprinted to find Group D boards. |
