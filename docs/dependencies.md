# External dependencies

Complete as of 2026-11-22 (build step 11).

## Runtime packages (Python)

| Package | Used for | Approved |
| --- | --- | --- |
| httpx | All HTTP requests (through the shared fetch layer) | 2026-11-13 |
| parsel | HTML and XML parsing (`html_to_text`, HTML connectors, sitemaps, RSS) | 2026-11-13 |
| pydantic | `JobRecord` validation, API models | 2026-11-13 |
| sqlalchemy, alembic | Tables and migrations | 2026-11-13 |
| psycopg[binary] | Postgres driver | 2026-11-13 |
| fastapi, uvicorn, jinja2 | API, dashboard and search pages | 2026-11-13 |
| pyyaml | Seed files | 2026-11-13 |
| typer | `indexer` command line | 2026-11-13 |
| procrastinate | Job queue and scheduler on Postgres. Brings in psycopg-pool, python-dateutil and tzdata | 2026-11-21 |
| playwright | Rung 5: a headless Chromium for pages that need JavaScript or a JavaScript check (`indexer/transport/browser.py`, wrapped as an httpx transport; our own user agent is sent, no stealth, no captcha solving). Brings in greenlet and pyee. The Docker image installs Chromium's headless shell and its system libraries (`playwright install --with-deps --only-shell chromium`), about 1 GB of the image | 2026-11-28 |
| curl-cffi | Rung 2: a browser's TLS fingerprint for sites that refuse plain clients (`indexer/transport/fingerprint.py`, wrapped as an httpx transport; our own user agent is still sent). Brings in cffi, pycparser and certifi. Uses a bundled curl-impersonate build | 2026-11-22 |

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
| [Common Crawl URL index](https://index.commoncrawl.org/) | Free public data | Polymer board candidates (`jobs.polymer.co/*`), each checked live before it was kept (2026-11-28) |
| [awesome-job-boards](https://github.com/emredurukn/awesome-job-boards) | see repo | Board hosts fingerprinted to find Group D boards. |

## Found by hand, not used at runtime

| Source | Used for |
| --- | --- |
| Vendors' showcase and customer pages | Candidate boards for Group D, kept only when their pages carry the platform's markup |
| [Cert Spotter](https://sslmate.com/certspotter/) certificate-transparency API (free, no key) | Vendors' hosted subdomains (jobBoardHQ, JobBoard.io, JobBoardFire) |
| [fantastic.jobs](https://fantastic.jobs/job-board) | Benchmark of what's reachable (CLAUDE.md section 14) |
| Endpoint facts read from ats-scrapers (MIT) and OpenPostings (no licence) | Each connector page says which; every endpoint was confirmed live and no code was copied |
