# JOIN.com

| | |
| --- | --- |
| Platform slug | `join` |
| Family | Hidden JSON (the site's own GraphQL API) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `join.com` (shared by every company; JOIN is reported to rate-limit per IP at about 2/s) |
| Code | `indexer/connectors/join.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/join`). Not yet two scheduled runs per company |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Company page | `GET https://join.com/companies/{company}` | HTML with Next.js page data. The company object `"company":{"id":…,"name":…,"domain":…}` gives the numeric id. The `domain` must equal the slug: JOIN has served a placeholder page of another tenant for new companies, so a mismatch fails the run instead of indexing someone else's jobs. |
| List jobs | `POST https://join.com/candidate-api/graphql`, query `publicJobs(input: {companyId, paginationPage: {page, pageSize: 100}, sort})` | The query the company page itself uses. `pageInfo.pageCount` and `rowCount`; the run fails if fewer jobs come back than `rowCount`. Null items (stale index entries) are skipped. Header `content-language: en-us` gives English labels. |
| Job page | `GET https://join.com/companies/{company}/{idParam}` | `JobPosting` JSON-LD: description, employment type, salary, employer name. New and changed jobs only. |
| Unknown company | the company page | `HTTP 404`; a deleted company answers `410` |

The GraphQL query, its paging and the domain check were learned from the MIT-licensed ats-scrapers JOIN scraper and confirmed live; no code was copied. Its notes say JOIN's REST endpoint (`/api/public/companies/{id}/jobs`) caps page size at 5, so it isn't used.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | GraphQL `id` | |
| `title` | `title` | |
| `company` | JSON-LD `hiringOrganization.name`, else the company page's name | |
| `description_html` | JSON-LD `description` | |
| `location` | `city.cityName`, `city.countryName` | One city per job |
| `source_url`, `apply_url` | `https://join.com/companies/{company}/{idParam}` | Applications start on the job page |
| `posted_at` | `createdAt` | |
| `employment_type` | JSON-LD `employmentType`, else the list's label | The list's "Employee" says nothing about hours and is left unknown |
| `remote` | `workplaceType` | `ONSITE`, `HYBRID`, `REMOTE` |
| `salary` | JSON-LD `baseSalary` | When published |
| `requisition_id` | not provided | |

## Sample (2026-11-21, two database runs each)

| Company | Jobs | Requests, first / second run | Salary |
| --- | --- | --- | --- |
| exzellentejobs | 18 | 20 / 2 | 6% |
| instantservice | 15 | 17 / 2 | 0% |
| felstechnik | 13 | 15 / 2 | 0% |
| aawid | 13 | 15 / 2 | 92% |
| lodige | 9 | 11 / 2 | 0% |

Employment type and remote filled on 100%; no invalid jobs; second runs unchanged with only the company page and one GraphQL page. `indexer seed-candidates` tried 162 companies to find 50: 109 had no open jobs and 3 were gone. JOIN's list has many inactive companies.

## Known gaps

- **Depends on page internals:** the company id comes from embedded page data, and the GraphQL query is JOIN's internal one. Either can change without notice.
- **Every run costs two requests at least** (company page + GraphQL), all on one host for every company.
- **One location** per job.
- **Terms of use and robots rules:** not checked yet. This one matters more than for documented feeds, because it uses an internal API.

## Done checklist

- [x] At least three sources from different employers in `seeds/join.yaml` (50)
- [x] Recorded response fixtures (MOVESELL: company page, GraphQL list, job page) and tests that check normalised output, paging, the count check and the domain check
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for five companies so far.
- [x] This page
