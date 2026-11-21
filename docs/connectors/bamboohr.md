# BambooHR

| | |
| --- | --- |
| Platform slug | `bamboohr` |
| Family | Hidden JSON (the careers page's own JSON) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second for `bamboohr.com` (every company's subdomain shares it) |
| Code | `indexer/connectors/bamboohr.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/bamboohr`). Not yet two scheduled runs per company |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `GET https://{company}.bamboohr.com/careers/list` | `{"meta": …, "result": [...]}`: id, title, department, employment status, location, `atsLocation`, `locationType`. No description, no paging. |
| One job | `GET https://{company}.bamboohr.com/careers/{id}/detail` | `result.jobOpening`: `description`, `datePosted`, `compensation` (text), `location` with `addressCountry`, `jobOpeningShareUrl`. New and changed jobs only. |
| Unknown company | the list | `302` to `www.bamboohr.com`; detected by the final host |
| Private careers page | the list | `401`; treated as not found |

The ats-scrapers notes say `/careers/list` was retired in 2024 in favour of the `/jobs/embed2.php` HTML widget (with a JSON variant since October 2026). Every company checked here answered `/careers/list` with JSON, so it is used. If it goes away, the widget is the fallback to build.

## Field mapping

| Record field | BambooHR field | Notes |
| --- | --- | --- |
| `external_id` | `id` | |
| `title` | `jobOpeningName` | Trimmed |
| `company` | from the source row | The API has no company name |
| `description_html` | detail `description` | |
| `location`, `locations` | detail `location` (city, state, country) and `atsLocation` | Remote jobs have no office: "Remote (Portland, Oregon, United States)" |
| `source_url`, `apply_url` | detail `jobOpeningShareUrl` | The form is on the job page |
| `posted_at` | detail `datePosted` | |
| `employment_type` | `employmentStatusLabel` | Employer-defined labels ("Permanent Full-Time", "Full Time Non-Exempt") |
| `remote` | `locationType` | `0` → on site, `1` → remote, `2` → hybrid. **Inferred from data**, not documented: type 1 jobs have no office address, only a region; types 0 and 2 have one (80 jobs at 20 companies). `isRemote` was always null. |
| `salary` | detail `compensation` | Free text ("$19-22 hourly DOE", "37,600 to 47,000") through `parse_salary_text`; `$` is USD for US jobs. Text with extra numbers (a year) keeps only the raw text. |
| `requisition_id` | not provided | |

## Sample (2026-11-21, two database runs each)

| Company | Jobs | Requests, first / second run | Salary | Remote |
| --- | --- | --- | --- | --- |
| swoyfc | 32 | 33 / 1 | 100% | 100% |
| rclc | 19 | 20 / 1 | 79% | 100% |
| seeds | 15 | 16 / 1 | 67% | 100% |
| hartwell | 13 | 14 / 1 | 85% | 100% |
| mcorp | 12 | 13 / 1 | 8% | 100% |
| netvendor | 6 | 7 / 1 | 50% | 100% (all three types) |

No invalid jobs; second runs unchanged with no detail calls. `indexer seed-candidates` tried 64 companies to find 50: 10 empty, 2 gone, 2 private (401).

## Known gaps

- **`locationType` meaning is inferred.**
- **The list endpoint may be retired** (see above).
- **Custom domains** are not detected.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/bamboohr.yaml` (50)
- [x] Recorded response fixtures (NetVendor: list and three job details) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
