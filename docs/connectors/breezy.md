# Breezy HR

| | |
| --- | --- |
| Platform slug | `breezy` |
| Family | Public feed (job page for the description) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second per host. Every company has its own host (`{company}.breezy.hr`). |
| Code | `indexer/connectors/breezy.py`; salary text parser in `indexer/normalise/salary.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/breezy`). Not yet two scheduled runs per company |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| List positions | `GET https://{company}.breezy.hr/json` | A JSON list: name, URL, type, locations, salary text, published date, company. **No description.** No paging, no total. |
| Job page | `GET {position url}` (`/p/{id}-{slug}`) | HTML. Usually a `JobPosting` JSON-LD block with the description; some pages (Bederr) have none, and the description is read from `div.position-description div.description`. Fetched for new and changed positions only. |
| Apply form | `{position url}/apply` | Linked from the job page |
| Unknown company | the list call | `HTTP 404` |

## Field mapping

| Record field | Breezy field | Notes |
| --- | --- | --- |
| `external_id` | `id` | 12 hex characters |
| `title` | `name` | |
| `company` | `company.name` | |
| `description_html` | job page | JSON-LD `description`, else the page's description block |
| `location`, `locations` | `location` (primary) and `locations[]`: `city`, `state.name`, `country.name` | |
| `source_url` | `url` | |
| `apply_url` | `url` + `/apply` | |
| `posted_at` | `published_date` | The page's JSON-LD `datePosted` can be older (first publication); the list's date is used |
| `employment_type` | `type.id` | `fullTime`, `partTime`, `contract`, ... |
| `remote` | `location.is_remote` | `true` → remote; `false` is left unknown |
| `salary` | `salary` | Free text such as "$25 – $35 / hour", parsed by the shared `parse_salary_text`: amounts, period, and currency from symbols or codes. A bare `$` is USD only when the position is in the US; otherwise the currency stays empty. |
| `requisition_id` | not provided | |

## Sample (2026-11-21, two database runs each)

| Company | Positions | Requests, first / second run | Salary | Remote | Several locations |
| --- | --- | --- | --- | --- | --- |
| univers | 63 | 64 / 1 | 25% | 5% | 0% |
| crafted-staff | 61 | 62 / 1 | 66% | 2% | 2% |
| cove | 37 | 38 / 1 | 0% | 5% | 0% |
| vitality-hospice | 29 | 30 / 1 | 48% | 0% | 79% |
| webox-jobs | 25 | 26 / 1 | 100% | 0% | 0% |

No invalid positions; second runs unchanged with no page requests. `indexer seed-candidates` tried 53 companies to find 50 (2 empty, 1 gone).

## Known gaps

- **First runs cost a page per position** for the description.
- **The page fallback depends on Breezy's markup** (`position-description`, `description`).
- **Remote is one-sided:** only `true` is used.
- **Salary currency** is unknown for `$` amounts outside the US.
- **Custom domains** are not detected.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/breezy.yaml` (50)
- [x] Recorded response fixtures (3 Forks Services with a JSON-LD page, Bederr with a page without one) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for five companies so far.
- [x] This page
