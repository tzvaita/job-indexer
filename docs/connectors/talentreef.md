# talentReef

| | |
| --- | --- |
| Platform slug | `talentreef` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/talentreef.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Career page settings | `GET https://prod-kong.internal.talentreef.com/apply/careerPages/alias/{alias}` | The page's clients (legacy ids) and any brand or location filter. |
| Postings | `POST …/apply/proxy-es/search-en-us/posting/_search` | Elasticsearch: our own query (the page's clients and filters, internal-only postings excluded), 100 a page, sorted by created date then `jobId` (`postingUuid` can't be sorted on: 204), until the total is served. Full description, address, contract type, pay. |
| Job page | `https://apply.jobappnetwork.com/apply/…/{title}-{jobId}.html` | A single-page app on S3: deep links answer **403 but still serve the app**, which shows the job |

**Identifier:** the career page alias. The endpoints came from OpenPostings' talentReef module (facts only); the query is ours. The first query sorted on `postingUuid`, which the server rejects with an empty 204; the mocked tests couldn't catch that, a live seeding run did. Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | `postingUuid` |
| `title` | `title` |
| `company` | `brand`, else `clientName` |
| `description_html` | `description` |
| `location` | `address` city, state, country |
| `salary` | min/max compensation and type, only when `pubCompensation` is 1 |
| `employment_type` | `contractType` |
| `posted_at` | `createdDate` |
| `requisition_id` | `jobId` |

## Known gaps

- **Over 10,000 postings** for one page fails the run (none seen).
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/talentreef.yaml` (50)
- [x] Recorded fixtures (AFD Group's IHOP page settings and 100 postings) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
