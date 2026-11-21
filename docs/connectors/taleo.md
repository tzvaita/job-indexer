# Taleo (Business Edition)

| | |
| --- | --- |
| Platform slug | `taleo` |
| Family | Templated HTML |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `taleo.net` (every shard shares it) |
| Code | `indexer/connectors/taleo.py` |
| Status | **Building**: 50 sites seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/taleo`). Not yet two scheduled runs per site |

Taleo **Enterprise** sites (`*.taleo.net/careersection/...`) are a different product, now under Oracle Recruiting Cloud; they aren't handled here.

## Pages (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Search | `GET https://{shard}.tbe.taleo.net/{instance}/ats/careers/v2/searchResults?org={ORG}&cws={N}[&rowFrom=10]` | Ten rows a page (`a.viewJobLink` with title and `rid`). While more remain, the page links to `searchResults?next&rowFrom=N`; that link needs the visitor's session, but `?org=&cws=&rowFrom=N` serves the same rows without one. The last page has no such link; a linked page with no rows fails the run. |
| Job page | `GET …/viewRequisition?org={ORG}&cws={N}&rid={rid}` | No JSON-LD. The description is in `div[name=cwsJobDescription]` or, on the older layout, unnamed in the main column; the sidebar (`.oracletaleocwsv2-job-description`) holds label/value fields the employer names. New and changed jobs only. |
| Apply | `…/applyRequisition?org=&cws=&rid=` | The page's own link; answers 200 |
| Unknown org | the search | `302` away from `searchResults`: treated as not found |

**Identifier:** `{instance}/{org}/{cws}` lower-case, e.g. `phh02/amerinc/52`. The shard is the instance's letters (`phh02` → `phh`); shards seen: `phe`, `phf`, `phg`, `phh`, `tre`, `lde`. The paging was learned from the MIT-licensed ats-scrapers Taleo scraper and confirmed live.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | `rid` | |
| `title` | the search row | |
| `company` | the source row | The pages don't name the employer |
| `description_html` | the job page | |
| `location`, `locations` | sidebar fields whose label mentions a location, state, city or campus ("Location", "Primary Location", "Localisation", "Home Campus (Location)") | A plain "Location" leads; "Location Type" is not a place |
| `source_url` | `viewRequisition` | |
| `apply_url` | `applyRequisition` | |
| `salary` | a pay, salary or wage field ("Pay Rates", "Target Salary") | Parsed from text; the currency stays unset when only "$" is given |
| `employment_type` | "Employment Type", "Classification", "Worker Category" | |
| `remote` | the place or a "Location Type" / "Work Arrangement" field | |
| `requisition_id` | the employer's own "Req #", "Req ID" or "Job ID" field, else the `rid` | |
| `posted_at` | not provided | |

## Sample (2026-11-21, two database runs each)

| Site | Employer | Jobs | Requests, first / second run |
| --- | --- | --- | --- |
| phe01/tillclot/118 | Tillys | 415 | 461 / 43 |
| phf03/graybarcanada/42 | Graybar Canada | 38 | 42 / 4 |
| phg04/osource/1 | OUTSOURCE Consulting Services | 11 | 13 / 2 |
| phe02/infogateways/1 | Information Gateways | 5 | 6 / 1 |

Tillys' first run was **partial**: one of 415 job pages failed, that job was saved without its page and counted invalid, and nothing could close. The second run fetched just that job (43 requests: 42 search pages and one job page) and was `ok`. None of these four sites has pay or employment-type fields. `indexer seed-candidates` tried 86 sites to find 50.

## Known gaps

- **Some sites give no place at all** (City of Richmond shows only department and job number); their jobs fail validation and count as invalid, and such sites weren't seeded. 19 of the 86 candidates tried failed this way before the keyword labels; the seeds were picked before that fix.
- **No posted date.**
- **First runs cost a page per job.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/taleo.yaml` (50)
- [x] Recorded fixtures (AmeriHealth Caritas's two search pages and jobs, ICANN, ICI Services, a City Hall posting with pay) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
