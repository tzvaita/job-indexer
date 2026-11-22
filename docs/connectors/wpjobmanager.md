# WP Job Manager

| | |
| --- | --- |
| Platform slug | `wpjobmanager` |
| Family | Structured data: see [jsonld-boards.md](jsonld-boards.md) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per board domain |
| Code | `indexer/connectors/wpjobmanager.py` |
| Status | **Building, short of boards**: 1 verified board so far (the target is three), refreshed every 12 hours by the worker. Not yet two scheduled runs per board |

**Job pages:** `/job/{slug}/`. Everything else (sitemaps, JSON-LD, closures, field mapping) is the shared reader's: [jsonld-boards.md](jsonld-boards.md).

**Boards** came from a board whose sitemap is Yoast's `job_listing-sitemap.xml` (jobs.ogv.energy; jobs.blog, the plugin's own 16,367-listing showcase, was left out for size), kept only when their pages carry WP Job Manager's markup.

## Done checklist

- [ ] At least three boards in `seeds/wpjobmanager.yaml` (1)
- [x] Recorded fixtures and tests (shared reader: `tests/connectors/test_jsonld_boards.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
