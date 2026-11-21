# Greenhouse

| | |
| --- | --- |
| Platform slug | `greenhouse` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second per host (our own choice; Greenhouse publishes none for this API) |
| Code | `indexer/connectors/greenhouse.py` |
| Status | **Building**: refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/greenhouse`). Not yet two scheduled runs per source |

## Endpoints (verified live 2026-11-13)

| Purpose | Request | Notes |
| --- | --- | --- |
| List all jobs | `GET https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true` | Returns every job in one response, no paging. `meta.total` equals the job count; we check it and fail the run if it doesn't match. Stripe's 785 jobs came to 6.1 MB. |
| One job, with pay | `GET https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{id}?pay_transparency=true` | Same fields as the list, plus `pay_input_ranges`. This is the only source of salary. |
| Unknown board | Either endpoint with a bad slug | `HTTP 404` with body `{"status":404,"error":"Job not found"}`. The run fails with `SourceNotFound`. |

## Field mapping

| Record field | Greenhouse field | Notes |
| --- | --- | --- |
| `external_id` | `id` | |
| `title` | `title` | |
| `company` | `company_name` | Falls back to the source's company name. |
| `description_html` | `content` | Arrives entity-escaped (`&lt;div&gt;…`) and is unescaped once. |
| `description_text` | from `description_html` | Shared `html_to_text`. |
| `location` | `location.name` | Free text, e.g. "Chicago, Seattle, NYC, San Francisco, Remote". |
| `locations` | `location.name` + each `offices[].location` (or `offices[].name`) | De-duplicated. Office names can be internal codes such as `US-SF-HQ`. |
| `source_url` | built: `https://job-boards.greenhouse.io/{slug}/jobs/{id}` | Stable; redirects to the employer's own page when they host one. |
| `apply_url` | `absolute_url`, canonicalised | Can be the employer's site (`stripe.com/jobs/search?gh_jid=…`, `careers.airbnb.com/…`). `gh_jid` is kept; `gh_src` and `utm_*` are stripped. |
| `posted_at` | `first_published` | `updated_at` is not used; it changes on edits. |
| `requisition_id` | `requisition_id` | Present on all 1,420 jobs sampled. |
| `salary` | detail `pay_input_ranges` | Several ranges (often one per pay zone) are collapsed to min of mins and max of maxes. Mixed currencies keep only the raw text. The period is filled only when the range title or blurb states it; Discord's doesn't, so it stays empty. |
| `remote` | inferred from location text | `remote` when a location mentions remote; otherwise unknown (`None`). Never `onsite` or `hybrid`, because Greenhouse doesn't say. |
| `employment_type` | not provided | Some employers put it in `metadata` under their own field names. Not mapped. |

## Sample run (2026-11-13, dry run)

| Board | Jobs | Valid | Notes |
| --- | --- | --- | --- |
| discord | 25 | 25 | With detail calls: 26 requests, 510 KB, salary on 24 of 25 |
| stripe | 785 | 785 | List only |
| gitlab | 253 | 253 | List only |
| figma | 143 | 143 | List only |
| airbnb | 214 | 214 | List only |

## Known gaps

- **Custom domains:** `detect` only recognises Greenhouse hosts (`boards.greenhouse.io`, `job-boards.greenhouse.io`, the embed URL and the API host). Pages like `stripe.com/jobs` need the shared markup fingerprinting, which isn't built yet.
- **EU-hosted boards:** Greenhouse appears to have an EU data region (`job-boards.eu.greenhouse.io`). This hasn't been checked; such boards aren't detected yet.
- **Detail cost:** salary costs one request per job, but only on a posting's first run or when its listing changes. Otherwise the stored detail is reused. Figma's first run took 144 requests and its second took 1. A first run of Stripe needs 786 requests, about 6.5 minutes at 2 requests/second. If a detail request fails, the run is `partial`, the posting is saved without salary, and the detail is fetched again next run.
- **No `Retry-After` or 429 seen yet:** retry handling is tested only against mocked responses.
- **Terms of use and robots rules:** not checked yet (CLAUDE.md section 15).

## Done checklist

- [x] At least three sources from different employers in `seeds/greenhouse.yaml` (five)
- [x] Recorded response fixtures and a test that checks normalised output
- [x] A dry run that passes validation on all required fields (1,420 jobs across five boards)
- [ ] Two successful *scheduled* runs visible on the dashboard. Three CLI runs each for discord and figma are recorded in `runs` and show on the dashboard, but they were started by hand. The worker now schedules them; check after a day.
- [x] This page
