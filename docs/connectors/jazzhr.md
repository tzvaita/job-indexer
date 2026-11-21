# JazzHR

| | |
| --- | --- |
| Platform slug | `jazzhr` |
| Family | Templated HTML |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second for `applytojob.com` (every company's subdomain shares it) |
| Code | `indexer/connectors/jazzhr.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/jazzhr`). Not yet two scheduled runs per company |

## Pages (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Job list | `GET https://{company}.applytojob.com/apply/jobs/` | One server-rendered page with every job; no paging. Each job link appears twice (table and mobile layout) and is de-duplicated by id. Title, department and location per row. |
| Job page | `GET …/apply/jobs/details/{id}` | Usually a `JobPosting` JSON-LD block (description, date, employment type, location, employer, sometimes salary). Some pages (Mazer) carry only an `Organization` block; then the description comes from `#job_description_wrapper .job_description`. New and changed jobs only. |
| Unknown company | the list | `302` to `www.jazzhr.com` |
| Closed account | the list | `200` with the title "JazzHR - Inactive Career Page": treated as not found |

The ats-scrapers JazzHR notes report some companies behind Cloudflare answering 403 to plain clients; none did here.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | id in the job link | e.g. `Q3cSIR2TOC` |
| `title` | JSON-LD `title`, else the list | |
| `company` | JSON-LD `hiringOrganization`, else the source row | |
| `description_html` | JSON-LD `description`, else the page block | |
| `location`, `locations` | the list row, plus JSON-LD `jobLocation` | |
| `source_url`, `apply_url` | JSON-LD `url` (`/apply/{id}/{slug}`) | The form is on the page |
| `posted_at` | JSON-LD `datePosted` | |
| `employment_type` | JSON-LD `employmentType` | |
| `salary` | JSON-LD `baseSalary` | When given |
| `remote` | JSON-LD `jobLocationType`, or remote in the location | |

## Sample (2026-11-21, two database runs each)

| Company | Jobs | First run requests |
| --- | --- | --- |
| aoglobelifebrittmarieyarian | 330 | 331 |
| fitspr | 112 | 113 |
| foxconnggroup | 104 | 107 |
| childrenshomehealthcare | 84 | 85 |
| mazer | 2 (no JSON-LD) | 3 |

No invalid jobs. `indexer seed-candidates` tried 54 companies to find 50 (3 inactive, 1 empty). Before the page fallback, 21 of 76 candidates failed because their pages had no JobPosting JSON-LD.

## Known gaps

- **First runs cost a page per job**, all on one domain at 2/s (330 jobs: under 3 minutes).
- **No requisition IDs**, and salary only when the employer sets it in JSON-LD.
- **The page fallback depends on JazzHR's markup** (`job_description`).
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/jazzhr.yaml` (50)
- [x] Recorded fixtures (City of Leadville list and pages, Mazer without JSON-LD, an inactive page) and tests
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
