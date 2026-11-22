# Paycom

| | |
| --- | --- |
| Platform slug | `paycom` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `paycomonline.net` |
| Code | `indexer/connectors/paycom.py` |
| Status | **Building**: 50 portals seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/paycom`). Not yet two scheduled runs per portal |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Portal page | `GET https://www.paycomonline.net/v4/ats/web.php/portal/{token}/career-page` | Its `configsFromHost` block holds an **anonymous session token** (every visitor gets one; no login) and the API host (`portal-applicant-tracking.us-cent.paycomonline.net`). Only a `*.paycomonline.net` host is accepted. |
| Search | `POST {api}/api/ats/job-posting-previews/search` | 100 a page by `skip`; `jobPostingPreviewsCount`. |
| Job posting | `GET {api}/api/ats/job-postings/{id}` | Description, qualifications, pay text, position type, and a Google Jobs JSON-LD block (place, salary, employer, date). New and changed jobs only. |
| Retired portal | the portal page | "Job board does not exist": treated as not found |

**Identifier:** the portal's 32-character token. **Changing lists:** a job posted or closed mid-read shifts the count or moves a row between pages; then the whole list is read again, up to three times, else the run fails. The flow was learned from the MIT-licensed ats-scrapers Paycom scraper and confirmed live.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | `jobId` | |
| `title` | `jobTitle` | |
| `company` | Google JSON-LD `hiringOrganization` | |
| `description_html` | `description` + `qualifications` (under its own heading) | |
| `location`, `locations` | Google JSON-LD `jobLocation`, else the preview's location text | Some employers give none; those jobs are invalid |
| `source_url`, `apply_url` | `…/portal/{token}/jobs/{id}` | |
| `salary` | Google JSON-LD `baseSalary`, else `salaryRange` ("$120,000.00 - $150,000.00 Salary") | |
| `employment_type` | `positionType`, else JSON-LD `employmentType` | |
| `posted_at` | JSON-LD `datePosted` | |
| `remote` | `remoteType`, or the place | Rarely filled |

## Sample (2026-11-22, two database runs each)

| Portal | Employer | Jobs | Invalid | Requests, first / second run | Salary |
| --- | --- | --- | --- | --- | --- |
| eb82070c… | Priority Waste Resources | 90 | 1 | 93 / 3 | 0% |
| 09dcd3da… | Gonzaba Medical Group | 28 | 0 | 30 / 2 | 0% |
| a3c72653… | Grossenburg Implement | 14 | 0 | 16 / 2 | 0% |
| 75495c4c… | Children's Health of Northern CA | 6 | 0 | 8 / 2 | 100% |

All `ok`; second runs unchanged. The invalid job has no place; being invalid, it isn't stored, so each run fetches it again (the third request on second runs). Employment type filled on 100%. `indexer seed-candidates` tried 51 portals to find 50.

## Known gaps

- **Jobs without any place** are invalid (one portal's 29 had none).
- **First runs cost a call per job.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/paycom.yaml` (50)
- [x] Recorded fixtures (Network Doctor's portal, search and a posting; session token masked) and tests, including a list that keeps changing
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
