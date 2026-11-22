# SmartJobBoard

| | |
| --- | --- |
| Platform slug | `smartjobboard` |
| Family | Structured data, with its own job list: see [jsonld-boards.md](jsonld-boards.md) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per board domain |
| Code | `indexer/connectors/smartjobboard.py` |
| Status | **Building**: 10 boards seeded, refreshed by the worker. Not yet two scheduled runs per board |

## Listing jobs (verified live 2026-11-22)

SmartJobBoard's sitemaps list category, city and state pages, **not jobs**, and its RSS feed (`/rss/`) stops at 50. The job list says how many there are ("68 jobs found"), 20 a page:

| Request | Notes |
| --- | --- |
| `GET {board}/jobs/` | The count, and the first 20 |
| `GET {board}/jobs/?p={pages}` | The "load more" view: the first N pages at once, so one request reads the whole list |
| `GET {board}/jobs/?page={n}` | Read one by one when the "load more" view is capped (ApartmentJobs: 20 of 15,546) |

The run fails unless the job links found reach the count. Job pages are `/job/{id}/{slug}/`, read like any board's ([jsonld-boards.md](jsonld-boards.md)). robots.txt on these boards disallows `/jobs/?` to Bing only, and `/application-redirect/` to all (not used).

## Boards

From SmartJobBoard's customer page, kept when their pages carry SmartJobBoard's markup: 10 of 11 had jobs. ApartmentJobs (15,546 listings) has `refresh_hours: 72`.

## Done checklist

- [x] At least three boards in `seeds/smartjobboard.yaml` (10)
- [x] Recorded fixtures (the Association for Psychological Science board's list, load-more view and a job) and tests, including a capped list
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
