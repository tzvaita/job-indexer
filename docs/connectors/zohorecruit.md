# Zoho Recruit

| | |
| --- | --- |
| Platform slug | `zohorecruit` |
| Family | Templated HTML (data embedded in the careers page) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/zohorecruit.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Careers page | `GET https://{company}.zohorecruit.com/jobs/Careers` | Every job as JSON in `<input id="jobs">`, with its full description, place, type, date opened. One request per employer (pages are large: 1.9 MB). |
| Job page | `GET …/jobs/Careers/{id}/{Title-Slug}` | Only for jobs whose description the careers page leaves out (some sites do): the page embeds the job as `var jobs = JSON.parse('…')`, an escaped JavaScript string. |
| Other regions | `{company}.zohorecruit.eu`, `.in`, `.com.au`, … | The identifier is then the full host |

**Which jobs count:** those with `Publish` true, and those the employer chose to keep on the career site (`Keep_on_Career_Site`) after their publish status changed (Achieve Test Prep: 17 + 9). **Job pages** are `/jobs/Careers/{id}/{Title-Slug}` (checked live). Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | `id` |
| `title` | `Posting_Title` |
| `company` | `Client_Name` (agencies), else the source row |
| `description_html` | `Job_Description` |
| `location` | City, State, Country ("Outside of United States" and "None" dropped) |
| `employment_type` | `Job_Type` |
| `remote` | `Remote_Job`, or a remote place |
| `posted_at` | `Date_Opened` |
| `salary` | `Salary`, on sites that have it |

## Known gaps

- **Agency sites** list clients' jobs; `Client_Name` is used when present.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/zohorecruit.yaml` (50)
- [x] Recorded fixtures (Achieve Test Prep's careers page, gzipped) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
