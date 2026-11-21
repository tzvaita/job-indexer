# Jobvite

| | |
| --- | --- |
| Platform slug | `jobvite` |
| Family | Templated HTML |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `jobvite.com` |
| Code | `indexer/connectors/jobvite.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/jobvite`). Not yet two scheduled runs per company |

## Pages (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Search | `GET https://jobs.jobvite.com/{company}/search?p={page}` | 50 rows a page, each page stating its range ("51-100 of 232"). The plain `/{company}/jobs` page is incomplete (Nutanix: 130 of 232) and isn't used. |
| Job page | `GET https://jobs.jobvite.com/{company}/job/{id}` | `JobPosting` JSON-LD on most; some (Tyler Technologies) have none, and the description, locations and salary come from `.jv-job-detail-description` and the meta line ("Sales \| Chicago, Illinois \| Troy, Michigan … Salary: USD 70000.00 - 90000.00 Annually"). |
| Apply | `{job page}/apply` | Answers 200 |
| Unknown company | the search | `200` with Jobvite's "Job Seeker FAQs and Support" page: treated as not found |

**Checks on the list:** each page must start where the last ended, have as many rows as its range, and the total must not change. The list is sorted without a tie-breaker, so at a page boundary inside a run of equal titles one job can show twice while another shows on neither; boundary pages are re-read (up to 3 times) until every job is found, else the run fails. The paging behaviour was learned from the MIT-licensed ats-scrapers Jobvite scraper and confirmed live.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | id in the job link | e.g. `oQXFAfwM` |
| `title` | JSON-LD, else the list | |
| `company` | JSON-LD `hiringOrganization` (a plain string here) | |
| `description_html` | JSON-LD, else the page | |
| `location`, `locations` | JSON-LD `jobLocation`, the meta line, the list row | The list's "4 Locations" placeholder is ignored |
| `source_url` | the job page | |
| `apply_url` | `{job page}/apply` | |
| `posted_at` | JSON-LD `datePosted` | Missing on pages without JSON-LD |
| `employment_type` | JSON-LD `employmentType` | |
| `salary` | JSON-LD `baseSalary` (often present but empty), else the meta line | |

## Sample (2026-11-21, two database runs each)

| Company | Jobs | Requests, first / second run | Employment type | Several locations |
| --- | --- | --- | --- | --- |
| cristaministries | 50 | 51 / 1 | 68% | 66% |
| cyberbatinc | 42 | 43 / 1 | 17% | 100%* |
| forescout | 28 | 29 / 1 | 100% | 54% |
| jacobyandmeyerscareers | 23 | 24 / 1 | 100% | 100%* |

\* Mostly the same place spelt with and without the country, before the shared location normaliser was changed to merge those.

No invalid jobs; second runs unchanged. `indexer seed-candidates` tried 53 companies to find 50 (two had pages without JSON-LD and locations, fixed since).

## Known gaps

- **Pages without JSON-LD have no posted date.**
- **Remote** only when a location says so.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/jobvite.yaml` (50)
- [x] Recorded fixtures (Nutanix's five search pages, Natixis, Tyler Technologies) and tests, including boundary re-reads and range gaps
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
