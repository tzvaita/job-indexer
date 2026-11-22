# JobKit

| | |
| --- | --- |
| Platform slug | `jobkit` |
| Family | Structured data: see [jsonld-boards.md](jsonld-boards.md) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per board domain |
| Code | `indexer/connectors/jobkit.py` |
| Status | **Building, short of boards**: 1 verified board so far (the target is three) |

**Job pages:** `/jobs/{id}-{slug}`. Everything else is the shared reader's: [jsonld-boards.md](jsonld-boards.md).

**Boards:** the official Ruby on Rails job board (`jobs.rubyonrails.org`, 12 listings on 2026-11-22), named as a JobKit customer by a third-party comparison site and carrying JobKit's markup. No other boards found yet; JobKit serves small tech-community boards.

## Done checklist

- [ ] At least three boards in `seeds/jobkit.yaml` (1)
- [x] Recorded fixtures and tests (shared reader: `tests/connectors/test_jsonld_boards.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
