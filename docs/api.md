# API

Base URL: `http://localhost:8001` locally. Interactive OpenAPI docs at `/docs`, schema at `/openapi.json`. All responses are JSON. Times are ISO 8601 in UTC.

The public API has **no keys or rate limits yet**. Both are needed before it is exposed publicly (CLAUDE.md section 10).

## Paging

List endpoints take `limit` and return `next_cursor`. Pass it back as `cursor` with the same filters to get the next page; it is `null` on the last page. Cursors are opaque, and a cursor used with different filters is refused with `400`. Paging is keyset-based, so a page never repeats or skips a job when new ones arrive between requests.

```bash
curl 'localhost:8001/v1/jobs?q=backend+engineer&limit=20'
curl 'localhost:8001/v1/jobs?q=backend+engineer&limit=20&cursor=eyJtIjoi...'
```

## `GET /v1/jobs`: search

| Parameter | Meaning |
| --- | --- |
| `q` | Full-text search over title, company, locations and description. Words are ANDed; `"quoted phrase"`, `or` and `-exclude` work (Postgres `websearch_to_tsquery`). English stemming: `engineers` finds `engineer`. |
| `company` | Company name contains this, ignoring case, punctuation and legal suffixes (`ACME, Inc.` finds `Acme`) |
| `location` | Any of the job's locations contains this, ignoring case |
| `remote` | `remote`, `hybrid` or `onsite` (only jobs whose platform says so) |
| `employment_type` | `full_time`, `part_time`, `contract`, `temporary`, `internship`, `other` |
| `platform` | Platform slug, e.g. `greenhouse`: jobs with at least one posting there |
| `posted_after` | `YYYY-MM-DD`, inclusive. Jobs without a posted date are left out |
| `status` | `open` (default), `closed` or `all` |
| `limit` | 1–100, default 20 |
| `cursor` | From the previous page |

Order: by relevance (`score`) when `q` is given, otherwise newest first by posted date (or first-seen date when the platform gives none).

Response shape (values illustrative):

```json
{
  "items": [
    {
      "id": 1234,
      "title": "Senior Backend Engineer",
      "company": {"id": 5, "name": "GitLab"},
      "location": "Remote, United Kingdom",
      "locations": ["Remote, United Kingdom", "Remote, Ireland"],
      "remote": "remote",
      "employment_type": null,
      "salary": {"min": 152800.0, "max": 259200.0, "currency": "USD", "period": null},
      "posted_at": "2026-08-06T00:00:00Z",
      "first_seen_at": "2026-11-21T12:44:06Z",
      "status": "open",
      "closed_at": null,
      "source_url": "https://job-boards.greenhouse.io/gitlab/jobs/8012345002",
      "apply_url": "https://job-boards.greenhouse.io/gitlab/jobs/8012345002",
      "platform": "greenhouse",
      "score": 0.999817
    }
  ],
  "next_cursor": "eyJtIjoicmFuayIs..."
}
```

`salary` is `null` when the platform publishes none. `source_url`, `apply_url` and `platform` come from the job's primary posting; a job can be listed in several places (see below).

## `GET /v1/jobs/{id}`

The fields above, plus `description_text`, `description_html` (as the employer published it, **not sanitised**: clean it before rendering), `requisition_id`, and `sources`: every posting of the job, primary first, each with `platform`, `source`, `source_url`, `apply_url`, `status`, `first_seen_at`, `last_seen_at` and `closed_at`. `404` if there is no such job.

Until deduplication (build step 6), each job has exactly one posting.

## `GET /v1/companies`

Companies by name with `open_jobs` counts. Filter with `q` (name contains). Paged like jobs.

## `GET /v1/platforms`

All 78 platforms: `slug`, `name`, `kind` (`ats` or `board`), `family`, `build_status` (`planned`, `building`, `live`, `blocked`), `provides` (optional fields the connector can fill) and the number of `sources`. Not paged.

## `GET /v1/sources`

Employers and boards being indexed, ordered by id: platform, identifier, company name, URL, `next_run_at`, `consecutive_failures`, `open_postings`, `last_run_status` and `last_run_at`. Filter with `platform`. Paged, default `limit` 50.

## `POST /v1/sources`

Adds a career page or job board by URL. The platform is detected from the URL; the URL itself is not fetched. The new source runs within a minute if the worker is up.

Needs `Authorization: Bearer <INDEXER_ADMIN_TOKEN>`. Without that environment variable set, the endpoint is disabled (`403`).

```bash
curl -X POST localhost:8001/v1/sources \
  -H "Authorization: Bearer $INDEXER_ADMIN_TOKEN" -H 'Content-Type: application/json' \
  -d '{"url": "https://jobs.lever.co/spotify", "company_name": "Spotify"}'
```

`201` with `{"created": true, "source": {...}}` for a new source, `200` with `"created": false` if it already exists, `422` if no connector recognises the URL, `401` for a missing or wrong token.

## `GET /v1/stats`

Totals: `platforms`, `sources`, `open_postings`, `open_jobs`, `companies`, `runs_24h`.

## Errors

`400` for a bad cursor, `404` for an unknown id, `422` for invalid parameters (FastAPI's standard error body with `detail`).
