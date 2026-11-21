# SmartRecruiters

| | |
| --- | --- |
| Platform slug | `smartrecruiters` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second per host (our own choice; none published for this API) |
| Code | `indexer/connectors/smartrecruiters.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/smartrecruiters`). Not yet two scheduled runs per company |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| List postings | `GET https://api.smartrecruiters.com/v1/companies/{company}/postings?limit=100&offset=N` | 100 per page at most (asking for more returns 100). `totalFound` gives the total; the run fails if fewer postings come back. No description, no URLs. |
| One posting | `GET https://api.smartrecruiters.com/v1/companies/{company}/postings/{id}` (the list's `ref`) | Description sections, `postingUrl`, `applyUrl`. About 8 KB. Fetched only for new postings and postings whose list entry changed. |
| Unknown company | the list call | `HTTP 200` with `totalFound: 0`. **Indistinguishable from a company with no open jobs**, so a mistyped source never fails; it just lists nothing. |
| Unknown posting | the posting call | `HTTP 404`, `{"code": "RESOURCE_NOT_FOUND", ...}` |

Company identifiers are case-insensitive (`RobertBosch`, `robertbosch`), so they are stored lower-case.

## Field mapping

| Record field | SmartRecruiters field | Notes |
| --- | --- | --- |
| `external_id` | `id` | Numeric string |
| `title` | `name` | |
| `company` | `company.name` | Falls back to the source row |
| `description_html` | detail `jobAd.sections` | `companyDescription`, `jobDescription`, `qualifications`, `additionalInformation`, each under an `<h3>` with its title. Empty sections are left out. |
| `description_text` | from `description_html` | Shared `html_to_text` |
| `location` | `location.fullLocation` | e.g. "Lisboa, Lisboa, Portugal"; else city, region, country |
| `source_url` | detail `postingUrl` | `https://jobs.smartrecruiters.com/{Company}/{id}-{slug}` |
| `apply_url` | detail `applyUrl` | The posting URL with `?oga=true` |
| `posted_at` | `releasedDate` | |
| `employment_type` | `typeOfEmployment.id` | `permanent` → full time, `part-time`, `intern`, `contract` |
| `remote` | `location.remote`, `location.hybrid` | Remote if `remote`, hybrid if `hybrid`, on site when both are explicitly false |
| `requisition_id` | `refNumber` | |
| `salary` | not provided | The public posting API has no compensation fields |

Postings with `visibility` other than `PUBLIC` are skipped (none seen).

## Sample (2026-11-21, database runs)

| Company | Jobs listed | Valid | Requests, first run | Requests, second run |
| --- | --- | --- | --- | --- |
| bosch-homecomfort | 163 | 162 | 165 | 3 |
| asml1 | 17 | 4 | 18 | n/a |
| robertbosch | 7 | 7 | 8 | 1 |
| mcdonaldscorporation | 3 | 3 | 4 | n/a |

Remote, employment type and requisition ID were filled on 99–100% of postings. Second runs reported every posting unchanged and made no detail requests except for postings that had failed validation (no stored detail to reuse). `indexer seed-candidates` tried 56 companies to find 50 with jobs and a valid sample of three.

## Known gaps

- **Link-out postings have no description.** ASML's postings send applicants to its own site; their four sections are empty in the API and on the public page (13 of 17). They fail validation, so they are counted as invalid and not indexed. Reading ASML's own career site would need its own source.
- **First run cost:** one detail request per posting. Devoteam (987) and Equinox (776) take about 8 and 7 minutes at 2 requests/second; later runs only fetch new or changed postings.
- **No salary** in this API.
- **Unknown companies look empty** (see above). The step 3 zero-results check only fires for sources that had postings before.
- **Custom domains:** only `careers.`, `jobs.` and `api.smartrecruiters.com` URLs are detected.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/smartrecruiters.yaml` (50)
- [x] Recorded response fixtures (Devoteam, Equinox) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples of three for all 50; full runs above, except ASML's link-out postings)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for robertbosch and bosch-homecomfort so far.
- [x] This page
