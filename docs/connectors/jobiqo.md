# Jobiqo

| | |
| --- | --- |
| Platform slug | `jobiqo` |
| Family | Structured data: see [jsonld-boards.md](jsonld-boards.md) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per board domain |
| Code | `indexer/connectors/jobiqo.py` |
| Status | **Building**: 3 boards seeded, refreshed every 12 hours by the worker. Not yet two scheduled runs per board |

**Job pages:** `/job/{slug}-{id}`, from the paged main sitemap; `/search/` sitemaps are skipped (NYT's include one that answers 404). Everything else (sitemaps, JSON-LD, closures, field mapping) is the shared reader's: [jsonld-boards.md](jsonld-boards.md).

**Boards** came from Jobiqo's named customers (NYT Jobs, MiamiJobs, LoveLocalJobs), kept only when their pages carry Jobiqo's markup.

## Done checklist

- [x] At least three boards in `seeds/jobiqo.yaml` (3)
- [x] Recorded fixtures and tests (shared reader: `tests/connectors/test_jsonld_boards.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
