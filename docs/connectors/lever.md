# Lever

| | |
| --- | --- |
| Platform slug | `lever` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second per host (our own choice; none published) |
| Code | `indexer/connectors/lever.py` |
| Status | **Building**: refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/lever`). Not yet two scheduled runs per source |

## Endpoints (verified live 2026-11-13)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `GET https://api.lever.co/v0/postings/{slug}?mode=json&skip={n}&limit=100` | A plain JSON array with every field; no detail call needed. There's no total count. We page in 100s until a short page. On Palantir, paging returned exactly the same 301 IDs as one unpaged call. |
| One job | `GET https://api.lever.co/v0/postings/{slug}/{id}?mode=json` | Works, but isn't used. |
| Unknown site | Bad slug | `HTTP 404`, body `{"ok":false,"error":"Document not found"}`. The run fails with `SourceNotFound`. |
| Site with no jobs | e.g. `wealthsimple` | `HTTP 200` with `[]`. The run is `ok` with 0 jobs. Step 3's "had jobs, now zero" check handles the risk. |
| EU region | `api.eu.lever.co` | Returned 404 for `spotify`. No EU-hosted employer has been found to test it, so it isn't supported. |

## Field mapping

| Record field | Lever field | Notes |
| --- | --- | --- |
| `external_id` | `id` | UUID |
| `title` | `text` | |
| `company` | the source's `company_name` | **Lever's API has no company name.** Without one, the slug is used. Seed files always set it. |
| `description_html` | `description` + each `lists[]` as `<h3>text</h3><div>content</div>` + `additional` | Lever splits the posting into an intro, titled lists and a closing section. |
| `description_text` | from `description_html` | Shared `html_to_text` |
| `location` | `categories.location` | |
| `locations` | `categories.location` + `categories.allLocations` | De-duplicated |
| `source_url` | `hostedUrl` | `https://jobs.lever.co/{slug}/{id}` |
| `apply_url` | `applyUrl`, canonicalised | `…/{id}/apply` |
| `posted_at` | `createdAt` | Epoch milliseconds, UTC |
| `employment_type` | `categories.commitment` via the shared `employment_type` | Labels are set by each employer: "Full-time", "Permanent", "Internship/Co-op", "Contract", "Fixed-Term". Unrecognised labels become `other`. |
| `remote` | `workplaceType` | `remote`, `hybrid` or `onsite`; present on every job sampled |
| `salary` | `salaryRange` {min, max, currency, interval} | Period from `interval` (`per-year-salary` → year, `per-hour-wage` → hour). Raw text keeps the original values. |
| `requisition_id` | not provided | |

## Sample (2026-11-13, two database runs each)

| Site | Jobs | Requests per run | Salary filled | Notes |
| --- | --- | --- | --- | --- |
| palantir | 301 | 4 | 0% | |
| zoox | 237 | 3 | 89% | Yearly and hourly ranges |
| spotify | 85 | 1 | 0% | Pay appears only in the closing text ("base range … $87,069–$124,385") |
| matchgroup | 68 | 1 | 57% | |
| jumpcloud | 37 | 1 | 0% | |
| outreach | 16 | 1 | 63% | |

All 744 jobs passed validation. The second run of each site reported every job unchanged.

## Known gaps

- **Salary in the description text:** some employers (Spotify, JumpCloud) put pay only in the free text. A shared salary-from-text parser would recover it. Not built.
- **Custom domains:** only `jobs.lever.co` and `api.lever.co` URLs are detected.
- **EU-hosted sites:** unsupported until a real EU employer is found to test against.
- **Lists that shift between pages:** if jobs are added while we page, a job could be skipped for one run. Closing a job needs two clean runs in a row (step 3), so a one-run gap closes nothing. Duplicate IDs across pages are dropped.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/lever.yaml` (six)
- [x] Recorded response fixtures and a test that checks normalised output
- [x] A dry run that passes validation on all required fields (744 jobs across six sites)
- [ ] Two successful *scheduled* runs visible on the dashboard. Three CLI runs per site are recorded in `runs` and show on the dashboard, but they were started by hand. The worker now schedules them; check after a day.
- [x] This page
