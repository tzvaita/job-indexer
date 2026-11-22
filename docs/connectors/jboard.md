# JBoard.io

| | |
| --- | --- |
| Platform slug | `jboard` |
| Family | Structured data: see [jsonld-boards.md](jsonld-boards.md) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per board domain |
| Code | `indexer/connectors/jboard.py` |
| Status | **Building**: 20 boards seeded, refreshed every 12 hours by the worker. Not yet two scheduled runs per board |

**Job pages:** `/jobs/{id}-{slug}`, from the index's `sitemap-jobs-N.xml` files only. Everything else (sitemaps, JSON-LD, closures, field mapping) is the shared reader's: [jsonld-boards.md](jsonld-boards.md).

**Boards** came from JBoard's showcase page (jboard.io/showcase), kept only when their pages carry JBoard.io's markup.

## Done checklist

- [x] At least three boards in `seeds/jboard.yaml` (20)
- [x] Recorded fixtures and tests (shared reader: `tests/connectors/test_jsonld_boards.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
