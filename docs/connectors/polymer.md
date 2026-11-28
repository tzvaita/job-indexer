# Polymer

| | |
| --- | --- |
| Platform slug | `polymer` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per host (our own choice; none published) |
| Code | `indexer/connectors/polymer.py` |
| Status | **Building** (2026-11-28): 21 boards seeded from 43 candidates; dry runs valid. Not yet two scheduled runs per board |

## How it was reached

The boards themselves (`jobs.polymer.co/{slug}`) answer a **Cloudflare JavaScript check** to plain clients and to rung 2. In a headless browser (rung 5) the board pages load, but they get their jobs from Polymer's **public job board API** on `api.polymer.co`, which answers plain HTTP with no key and no challenge. Polymer documents that endpoint at [developer.polymer.co](https://developer.polymer.co/) ("Get All Jobs", for job board integrations). So the connector needs no browser.

## Endpoints (verified live 2026-11-28)

| Purpose | Request | Notes |
| --- | --- | --- |
| List jobs | `GET https://api.polymer.co/v1/hire/organizations/{slug}/jobs?page=N` | From page 1. 50 a page by default (docs). **`meta.total` is the number of pages, not jobs** (Eli: 11 jobs, `total` 1); the run fails if fewer pages arrive. `meta.is_last`, `meta.next_page`, `meta.organization_name`. Has `salary_pretty`, no description. |
| One job | `GET https://api.polymer.co/v1/hire/organizations/{slug}/jobs/{id}` | `description` (HTML), `kind`, application questions. About 4–7 KB. Fetched only for new and changed jobs. |
| Unknown organisation | the list call | `HTTP 422`, `{"errors": {"organization": ["could not be found"]}}` → `SourceNotFound`. A known board with no jobs answers 200 with no items. |

**Paging past page 1 is unverified:** the largest board seen has 18 jobs, so no live response had a second page. The parameter (`page`) and the page count come from Polymer's documentation.

## Field mapping

| Record field | Polymer field | Notes |
| --- | --- | --- |
| `external_id` | `id` | Numeric |
| `title` | `title` | Trimmed |
| `company` | `organization_name` | Falls back to the source row |
| `description_html` | detail `description` | |
| `location` | `display_location` ("Amsterdam, NL") | Else city, state, country. A remote job with no place becomes "Remote" (or "Remote (countries)" when `remote_restriction_country_list` is set) |
| `source_url`, `apply_url` | `job_post_url` | `https://jobs.polymer.co/{slug}/{id}`; the application form is on the job page |
| `posted_at` | `published_at` | Else `created_at` |
| `employment_type` | `kind` (`full_time`), else `kind_pretty` | "Part-time or Full-time" maps to part time |
| `remote` | `remoteness_pretty` | Seen: "No remote" → on site, "Hybrid", "Remote", "Remote friendly" → remote |
| `salary` | `salary_pretty` | "130K - 150K USD a year", "25 - 30 USD an hour", through the shared salary parser. Set on about 1 in 10 jobs |

## Finding boards

Polymer is Group C (no open reference). Candidates came from the **Common Crawl URL index** (`jobs.polymer.co/*` across the CC-MAIN-2026 crawls): 43 slugs, of which 21 list jobs, 11 answer "could not be found" and 11 have no open jobs (2026-11-28). `seeds/polymer.yaml` has the 21. More boards would come from newer crawls or the boards' own "Powered by Polymer" footers.

## Known gaps

- Paging beyond page 1 never seen live (above).
- Boards are small (1–18 jobs each, 106 jobs in all): the platform's coverage is real but thin.

## Done checklist

- [x] At least three sources from different employers (21)
- [x] Recorded fixtures and tests (`tests/connectors/test_polymer.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
