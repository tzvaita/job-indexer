# WP Job Manager

| | |
| --- | --- |
| Platform slug | `wpjobmanager` |
| Family | Structured data: see [jsonld-boards.md](jsonld-boards.md) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per board domain |
| Code | `indexer/connectors/wpjobmanager.py` |
| Status | **Building**: 4 boards seeded, refreshed every 12 hours by the worker. Not yet two scheduled runs per board |

**Job pages:** `/job/{slug}/`. Everything else (sitemaps, JSON-LD, closures, field mapping) is the shared reader's: [jsonld-boards.md](jsonld-boards.md).

**Boards:** jobs.ogv.energy, plus Jobspresso, Workew and BlockchainJobsBoard from the awesome-job-boards list. Left out: jobs.blog (16,367 listings), Definite Jobs (24,139, sampled listings expired) and Let's Work Remotely (its theme's JSON-LD names no employer); each kept only when its pages carry the platform's markup.

## Done checklist

- [x] At least three boards in `seeds/wpjobmanager.yaml` (4)
- [x] Recorded fixtures and tests (shared reader: `tests/connectors/test_jsonld_boards.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
