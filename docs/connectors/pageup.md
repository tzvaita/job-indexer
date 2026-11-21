# PageUp

| | |
| --- | --- |
| Platform slug | `pageup` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `pageuppeople.com` |
| Code | `indexer/connectors/pageup.py` |
| Status | **Building**: 50 sites seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/pageup`). Not yet two scheduled runs per site |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Job feed | `GET https://careers.pageuppeople.com/{client}/{channel}/{locale}/latest_jobs.rss` | RSS with a `job:` namespace (`http://pageuppeople.com/`): full HTML description, posting date, reference number, apply link, closing date, location, work type. Every open job, despite the name: Adelaide University's feed and HTML listing both have 28. One request per run; large sites are big (408 jobs: 5 MB). |
| HTML listing | `…/listing/?page=1&page-items=1000` | Not used: some sites hide it behind a JavaScript challenge |
| Unknown site | the feed | `HTTP 404` |

The identifier is `{client}/{channel}/{locale}`, e.g. `1220/cw/en`. The feed was learned from the MIT-licensed ats-scrapers PageUp scraper and confirmed live.

The plain RSS `<description>` is just "." and shares its local name with `job:description`, so the feed is read with namespaces, not with them stripped.

## Field mapping

| Record field | Feed field | Notes |
| --- | --- | --- |
| `external_id`, `requisition_id` | `job:refNo` | |
| `title` | `title` | |
| `company` | from the source row | The feed has no company name |
| `description_html` | `job:description` | |
| `location`, `locations` | `job:location` | Levels joined with "\|", values with "," (a comma followed by a space is part of a value). "England\|Newcastle Upon Tyne" → "Newcastle Upon Tyne, England"; a first level that is a label ("Work Location/s (Visible)") is dropped |
| `source_url` | `link` | |
| `apply_url` | `job:applyLink` | |
| `posted_at` | `pubDate` | |
| `employment_type` | `job:workType` | "Permanent - Full Time", "Contract", "Continuing - Full-time" |
| `salary` | not provided | Often in the description text only |

`job:closingDate` is read but not used yet; it could close postings early (CLAUDE.md section 8, rule 4).

## Sample (2026-11-21, two database runs each)

| Site | Jobs | Bytes |
| --- | --- | --- |
| 889/cw/en | 408 | 5.0 MB |
| 1152/cw/en-us | 94 | 0.4 MB |
| 1220/cw/en | 28 | 0.3 MB |
| 1058/cw/en | 7 | 0.1 MB |

Employment type and reference number filled on 100%; no invalid jobs; second runs unchanged. `indexer seed-candidates` tried 51 sites to find 50.

## Known gaps

- **No salary field.**
- **Feeds are large** for big employers; every run downloads the whole thing.
- **Job pages sit behind a JavaScript challenge**, so a closed job can't be checked directly.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/pageup.yaml` (50)
- [x] Recorded feeds (Enerveo, Adelaide University) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
