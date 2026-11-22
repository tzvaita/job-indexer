# GoHire

| | |
| --- | --- |
| Platform slug | `gohire` |
| Family | Structured data: a careers page of job links, each job page carrying `JobPosting` JSON-LD (`ListPageJsonLdConnector` in `indexer/connectors/families/jsonld.py`) |
| Transport rung | 1 (plain HTTP) |
| Code | `indexer/connectors/gohire.py` |
| Status | **Works, short of employers**: verified live on one board, GoHire's own board (3 jobs). The target is three |

**Careers page:** `jobs.gohire.io/{company}` (redirects to the company's board, e.g. `careers.gohire.io`). **Job pages:** `/{slug}-{id}/`. Fields come from the JSON-LD, read and closed as for job boards ([jsonld-boards.md](jsonld-boards.md)): a job page answering 404 or 410, without its `JobPosting`, or past its `validThrough` counts as gone.

**Why only one board:** no list of this platform's customers was found. Tried: search-engine queries for the platform's careers-page URLs and footer credit (the search engine ignores `site:`); OpenPostings' 61,610-employer list (none of these platforms appear in it); certificate-transparency logs for the vendor's subdomains (Cert Spotter: these vendors use wildcard certificates, so customers' boards don't appear); the Common Crawl index (504 on 2026-11-22).

## Done checklist

- [ ] At least three sources from different employers in `seeds/gohire.yaml` (1)
- [x] Recorded fixtures and tests (`tests/connectors/test_list_page_jsonld.py` for Kula and FirstStage; GoHire and HireHive share the code)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
