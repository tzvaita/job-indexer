# Wiley Madgex

| | |
| --- | --- |
| Platform slug | `madgex` |
| Family | Structured data: see [jsonld-boards.md](jsonld-boards.md) |
| Transport rung | 1 (plain HTTP); some boards answer 403 (see gaps) |
| Rate limit | 1 request/second per board domain |
| Code | `indexer/connectors/madgex.py` |
| Status | **Building, short of boards**: 2 boards seeded (the target is three), refreshed by the worker. Not yet two scheduled runs per board |

**Job pages:** `/job/{id}/{slug}/`, from `sitemapindex.xml`. Everything else (sitemaps, JSON-LD, closures, field mapping) is the shared reader's: [jsonld-boards.md](jsonld-boards.md).

## Boards (checked 2026-11-22)

| Board | Listings | Notes |
| --- | --- | --- |
| jobs.sciencecareers.org | 511 | |
| jobs.chronicle.com | 28,693 | `refresh_hours: 72` in the seeds: a first read takes about 8 hours at 1/s, more than the default 12-hour interval allows for |

Found by fingerprinting publisher and association boards for Madgex's markup. **Closed since the platform list was written:** Guardian Jobs, New Scientist Jobs and PharmiWeb.Jobs (each now shows a closing notice); no platform-wide closure was found. Times Higher Education's board is Madgex but its job pages use another path (`/unijobs/listing/…`), not handled. Nature Careers is Madgex under a path on `www.nature.com`, which the host-only identifier can't express. ICAEW and RSC boards answer 403 (from S3); The Economist's answers 403.

## Done checklist

- [ ] At least three boards in `seeds/madgex.yaml` (2)
- [x] Recorded fixtures and tests (shared reader: `tests/connectors/test_jsonld_boards.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
