# Jobboardly

| | |
| --- | --- |
| Platform slug | `jobboardly` |
| Family | Structured data: see [jsonld-boards.md](jsonld-boards.md) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per board domain |
| Code | `indexer/connectors/jobboardly.py` |
| Status | **Building**: 4 boards seeded, refreshed every 12 hours by the worker. Not yet two scheduled runs per board |

**Job pages:** `/jobs/{slug}-{8 hex}`. Everything else (sitemaps, JSON-LD, closures, field mapping) is the shared reader's: [jsonld-boards.md](jsonld-boards.md).

**Boards:** Chirorecruit, plus BestPMJobs, LibraryJobsHQ and ParlayJobs from the awesome-job-boards list; each kept only when its pages carry the platform's markup.

## Done checklist

- [x] At least three boards in `seeds/jobboardly.yaml` (4)
- [x] Recorded fixtures and tests (shared reader: `tests/connectors/test_jsonld_boards.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
