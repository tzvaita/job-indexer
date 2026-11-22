# Cornerstone OnDemand (CSOD)

| | |
| --- | --- |
| Platform slug | `csod` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `csod.com` (every company and API region shares it) |
| Code | `indexer/connectors/csod.py` |
| Status | **Building**: 50 sites seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/csod`). Not yet two scheduled runs per site |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Careers page | `GET https://{company}.csod.com/ux/ats/careersite/{site}/home?c={company}` | Its `csod.context` block holds an **anonymous visitor token** (a JWT every visitor gets; no login), the regional API host (`uk.api.csod.com`, `eu-fra.api.csod.com`, ...) and the site's culture (`"cultureID":2,"cultureName":"en-GB"`). |
| Job search | `POST {api}/rec-job-search/external/jobs` with `Authorization: Bearer {token}` | 25 a page by `pageNumber`; `totalCount` rows; each requisition carries its title, dates, structured locations and the **full advert text**. No detail calls. |
| Unknown company | the careers page | redirects away from `careersite`: treated as not found |

**Identifier:** `{company}/{site}`, e.g. `blmgroup/4`. The two-step flow was learned from the MIT-licensed ats-scrapers Cornerstone scraper and confirmed live.

**Cultures:** the search answers in one culture. Where the recruiter wrote nothing for that culture, the form's default text is left (`<<ENTER DISPLAY JOB TITLE>>`, `<<INTERNAL JOB DESCRIPTION>>`). Such text counts as blank; if any advert has it and the site isn't US English, the list is read once more in US English and blanks are filled from there. If still blank, the advert is invalid.

**Token refused:** McDonald's (5,348 adverts) once answered 401 on page 3 of a run; the next two runs were fine. A 401 now fetches a fresh token and reads the list again, once; a second refusal fails the run (nothing closes).

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id`, `requisition_id` | `requisitionId` | |
| `title` | `displayJobTitle` | |
| `company` | the source row | The search doesn't name the employer |
| `description_html` | `externalDescription` | Arrives HTML-escaped |
| `location`, `locations` | `locations[]` (city, state, country) | |
| `source_url`, `apply_url` | `…/careersite/{site}/home/requisition/{id}?c={company}` | |
| `posted_at` | `postingEffectiveDate` | Written in the site's culture: `11/10/2026` is 10 November in en-US, `19/11/2026` is 19 November in en-GB |
| `salary`, `employment_type` | not provided | |

## Sample (2026-11-21, database runs)

| Site | Adverts | Requests per run | Runs |
| --- | --- | --- | --- |
| mcdonalds/1 | 5,348 | 215 | ok, failed (401 on page 3), ok |
| celtic-manor/4 | 96 | 5 | ok, ok (unchanged) |
| three-ireland/5 | 20 | 2 | ok, ok (unchanged) |

McDonald's third run found 4 new adverts and 4 missing; the missing ones stay open after one miss (closure rule 1). The failed run in between changed nothing. BLM Group (65 adverts, one an open application with no place, so invalid) was checked by dry run.

`indexer seed-candidates` tried 70 sites to find 50; 18 had no adverts and 2 had only unfilled text.

## Known gaps

- **Unfilled adverts** (eWorkGroup's six) are invalid, not guessed.
- **No salary or employment type** in the search.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/csod.yaml` (50)
- [x] Recorded fixtures (BLM Group's three pages, eWorkGroup in en-GB; tokens masked) and tests, including a refused token
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
