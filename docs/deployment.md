# Deployment

The whole system is three containers on one machine: `db` (Postgres 16), `app` (API, dashboard and search pages; runs migrations on start) and `worker` (the scheduler and source refreshes). Everything is in `docker-compose.yml`.

**Hosting chosen 2026-11-29 (DigitalOcean, see "Hosting" below); not deployed yet.** These instructions are tested locally only (see "What has been tested" below).

## Requirements

- A Linux machine with Docker Engine and the Compose v2 plugin. Measured use (2026-11-22, about 2,100 sources and 80,000 postings): about 700 MB of memory across the three containers, a 1.2 GB database, well under one CPU in steady state. A machine with 2 vCPUs, 4 GB of memory and 40 GB of disk leaves room for growth. See [operating-costs.md](operating-costs.md).
- Outbound HTTPS to the job sites. No inbound ports other than the web port you choose to publish.

## First install

```bash
git clone <repo> job-indexer && cd job-indexer
cp .env.example .env
```

Edit `.env`:

| Variable | Set to |
| --- | --- |
| `POSTGRES_PASSWORD` | A long random password (also change it inside `DATABASE_URL` if you use the CLI on the host) |
| `INDEXER_USER_AGENT` | `JobIndexerBot/0.1 (+<public contact>)`: a real public contact (the repo's URL or a dedicated email). **Required before scheduled runs against third-party sites** (CLAUDE.md rule 6) |
| `INDEXER_ADMIN_TOKEN` | A long random token, to allow `POST /v1/sources`; leave empty to disable writes over the API |
| `INDEXER_DASHBOARD_PASSWORD` | A long random password for `/dashboard/`. **Empty: the dashboard refuses every request** |
| `INDEXER_SECRET_KEY` | A long random string that signs login cookies. Empty: a random key per app start, so logins end on restart |
| `INDEXER_API_ANON_PER_MINUTE` | `/v1` requests a minute per client IP without an API key (default 30); `0` requires a key |
| `INDEXER_PORT`, `INDEXER_DB_PORT` | Host ports (both bind to `127.0.0.1` only) |
| `INDEXER_WORKER_CONCURRENCY` | Parallel refreshes (default 8). Per-host rate limits are shared in Postgres, so more workers don't hit one site harder, and runs at one host take turns (a lock per host), so extra slots go to other hosts |

Then:

```bash
docker compose up -d --build          # db, app (runs migrations), worker
docker compose exec app indexer seed   # load seeds/*.yaml: platforms and about 2,100 sources
```

New sources get a first run spread over 12 hours, so the first full index builds up over the first day. Watch it on the dashboard (`/dashboard/`): the overview, runs and alerts pages. `indexer export-checklist` writes [coverage.md](coverage.md) from the live index.

## Exposing it

The app listens on `127.0.0.1:${INDEXER_PORT}`. Put a reverse proxy with TLS in front of it on the public port.

- **Public:** the search page `/`, job pages `/jobs/…`, and the API `/v1/…` with its docs at `/docs`.
- **Behind a login:** `/dashboard/…` needs `INDEXER_DASHBOARD_PASSWORD`. Sessions last 7 days (an HttpOnly cookie, marked Secure over HTTPS); failed logins are limited to 10 per IP per 15 minutes.
- **Rate limited:** `/v1/…` per API key or per client IP ([api.md](api.md#keys-and-rate-limits)). Make keys with `docker compose exec app indexer api-keys create <name>`.
- **Client addresses behind the proxy:** the limits count by client IP, so uvicorn must trust the proxy's `X-Forwarded-For`. Set `FORWARDED_ALLOW_IPS` on the `app` service to the proxy's address (uvicorn reads it; proxy headers are on by default). Otherwise every visitor shares the proxy's address and one limit, and cookies aren't marked Secure.

The repo includes one: **Caddy** (approved by Tenny on 2026-11-29), as the `caddy` service in `docker-compose.yml` under the `public` profile, configured by [`deploy/Caddyfile`](../deploy/Caddyfile). It gets a Let's Encrypt certificate for `INDEXER_DOMAIN` and renews it by itself. Set in `.env`:

```bash
INDEXER_DOMAIN=jobs.example.com     # a DNS A record pointing at the server; or <ip-with-dashes>.sslip.io
FORWARDED_ALLOW_IPS=*               # trust Caddy's X-Forwarded-For (the app port is 127.0.0.1-only)
```

and start everything with `docker compose --profile public up -d --build`. `FORWARDED_ALLOW_IPS=*` is safe here because the app's port binds to `127.0.0.1` and Caddy replaces any client-sent `X-Forwarded-For` with the real address.

## Hosting

Chosen by Tenny on 2026-11-29: **DigitalOcean**, a Basic Regular droplet with 4 vCPUs, 8 GB of memory, 160 GB of disk and 5 TB of traffic ($48 a month, billed by the second), in New York. A US address matters: Paradox's McHire job pages are region-locked ([connectors/paradox.md](connectors/paradox.md)). Prices compared on 2026-11-29 are in [operating-costs.md](operating-costs.md#hosting-options-compared-2026-11-29).

### Setting up a new server

1. Create the droplet (Ubuntu 24.04, SSH key login).
2. As root: `git clone <repo> /opt/job-indexer && /opt/job-indexer/deploy/setup-server.sh` (Docker Engine and Compose, 4 GB swap, a firewall allowing only SSH, 80 and 443).
3. `cd /opt/job-indexer && cp .env.example .env` and fill it in (table above, plus `INDEXER_DOMAIN` and `FORWARDED_ALLOW_IPS`).
4. **Smoke test before moving anything.** A server's address is a datacenter one; some sites treat those differently from a home connection. On the old machine: `indexer smoke-export targets.jsonl` (two sources per platform whose latest run was ok, with their transports). Copy the file over, then on the new server: `docker compose build && docker compose run --rm --no-deps -v "$PWD/targets.jsonl:/tmp/targets.jsonl:ro" worker indexer smoke /tmp/targets.jsonl > smoke.tsv`. It dry-runs each source for three postings and writes nothing; the last lines list the platforms where no source passed. Run the same on the old machine (`--shared-limits` there, to share per-host limits with its worker) to separate new failures from old ones.
5. **Move the database** (keeps the history, first-seen dates and closures). On the old machine: `docker compose stop worker` (so two workers never read the same sites), then `docker compose exec -T db pg_dump -U indexer -Fc indexer > indexer.dump`, and copy the file across. On the new server: `docker compose up -d db`, then `docker compose exec -T db pg_restore -U indexer -d indexer --clean --if-exists --no-owner < indexer.dump`.
6. `docker compose --profile public up -d --build`, then check `https://$INDEXER_DOMAIN/health` and the dashboard. Runs that were in flight on the old machine show as `StalledRun` after two hours; re-queue `NoConnector` sources if any (`docs/progress.md`, "After a restart").
7. Leave the old machine's worker stopped.

## Updating

```bash
git pull
docker compose up -d --build app worker   # rebuild both: the worker imports the connectors
docker compose exec app indexer seed       # if seeds/*.yaml changed (adds new sources, keeps old)
```

Rebuild the **worker** after any connector change: a stale worker records `NoConnector` failed runs for platforms it doesn't know. Re-queue those sources afterwards (see `docs/progress.md`, "After a restart").

## Backups

The database is the only state. A nightly dump is enough:

```bash
docker compose exec -T db pg_dump -U indexer -Fc indexer > backup-$(date +%F).dump
# restore: docker compose exec -T db pg_restore -U indexer -d indexer --clean < backup.dump
```

Postings keep their latest raw payload (compressed), so normaliser fixes can be replayed with `indexer reindex-jobs` without re-fetching.

## Operating it

| Look at | Where |
| --- | --- |
| Is it refreshing? | Dashboard overview: runs in the last 24 hours, failure rate, stale sources |
| Problems | Dashboard alerts: zero results, listing drops (closures held), coverage drops, repeated failures, stalled runs |
| Closures held by a safety check | `indexer alerts release <id>` once you've checked the source |
| A blocked source (error class `Blocked`) | Its platform's docs page. Try rung 2 without changing anything: `indexer run --dry-run platform:identifier --client fingerprint`. If that works, `indexer transport set platform:identifier fingerprint` (one source) or `indexer transport set platform fingerprint` (all of it); `default` undoes it, `indexer transport show` lists what's set. A person decides; nothing escalates automatically |
| One source by hand | `docker compose exec app indexer run platform:identifier` (or `--dry-run`) |

## What has been tested

- `docker compose up -d --build` on the development machine (Linux, Docker 27), repeatedly, with migrations, seeding, the worker's scheduled runs and the dashboard.
- **A clean clone, on 2026-11-22:** `git clone`, `cp .env.example .env` (ports changed to 5544 and 8011), `docker compose -p freshtest up -d --build`, `indexer seed`, following the README only: the image built, migrations ran, every page answered 200 (search, dashboard, checklist, API docs, health, `/v1/platforms`), 2,234 sources loaded and a dry run read Greenhouse. Then torn down. This was on the same machine (Docker and its image cache were already there), so it stands in for, but isn't, a fresh machine.
- **Caddy:** the image (`caddy:2.10.2-alpine`) and `deploy/Caddyfile` validate (`caddy validate`); not yet run with a real domain and certificate.
- **Not tested:** a different machine, `deploy/setup-server.sh`, TLS and a proxy in front, backups and restores, and running for weeks.
