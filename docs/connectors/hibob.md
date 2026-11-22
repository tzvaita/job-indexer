# HiBob

| | |
| --- | --- |
| Platform slug | `hibob` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/hibob.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Job ads | `GET https://{company}.careers.hibob.com/api/job-ad` with header `companyIdentifier: {company}` | Every ad with its full text (description, responsibilities, requirements, benefits), site and country, workspace type, employment type, pay-transparency fields, published date. Without the header: `401`. |

**Identifier:** the careers subdomain. The endpoint lead came from OpenPostings (facts only); the header is the one the careers page itself sends. Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | `id` |
| `title` | `title` |
| `company` | the source row |
| `description_html` | description + responsibilities + requirements + benefits |
| `location` | `site`, `country`, `postingLocations` |
| `source_url / apply_url` | `{company}.careers.hibob.com/jobs/{id}` |
| `salary` | `payTransparency*` fields |
| `employment_type` | `employmentType` |
| `remote` | `workspaceTypeId` |
| `posted_at` | `publishedAt` |

## Known gaps

- **Unknown or private companies** answer 401; both are read as not found.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/hibob.yaml` (50)
- [x] Recorded fixtures (Bjarke Ingels Group's 25 ads) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
