# Niceboard

| | |
| --- | --- |
| Platform slug | `niceboard` |
| Family | Structured data: see [jsonld-boards.md](jsonld-boards.md) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per board domain |
| Code | `indexer/connectors/niceboard.py` |
| Status | **Building**: 6 boards seeded, refreshed every 12 hours by the worker. Not yet two scheduled runs per board |

**Job pages:** `/job/{id}-{slug}`. Everything else (sitemaps, JSON-LD, closures, field mapping) is the shared reader's: [jsonld-boards.md](jsonld-boards.md).

**Boards:** four from niceboard.co's own pages, plus DesignerJobs and Diversify Tech from the awesome-job-boards list; each kept only when its pages carry the platform's markup.

## Done checklist

- [x] At least three boards in `seeds/niceboard.yaml` (6)
- [x] Recorded fixtures and tests (shared reader: `tests/connectors/test_jsonld_boards.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
