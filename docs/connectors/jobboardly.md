# Jobboardly

| | |
| --- | --- |
| Platform slug | `jobboardly` |
| Family | Structured data: see [jsonld-boards.md](jsonld-boards.md) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per board domain |
| Code | `indexer/connectors/jobboardly.py` |
| Status | **Building, short of boards**: 1 verified board so far (the target is three), refreshed every 12 hours by the worker. Not yet two scheduled runs per board |

**Job pages:** `/jobs/{slug}-{8 hex}`. Everything else (sitemaps, JSON-LD, closures, field mapping) is the shared reader's: [jsonld-boards.md](jsonld-boards.md).

**Boards** came from a board whose assets load from `assets.jobboardly.com` (Chirorecruit; Jobboardly's white-label plan hides its credit, so boards are hard to find), kept only when their pages carry Jobboardly's markup.

## Done checklist

- [ ] At least three boards in `seeds/jobboardly.yaml` (1)
- [x] Recorded fixtures and tests (shared reader: `tests/connectors/test_jsonld_boards.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
