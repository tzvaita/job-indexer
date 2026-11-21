# iCIMS

| | |
| --- | --- |
| Platform slug | `icims` |
| Family | Templated HTML |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `icims.com` (every site shares it) |
| Code | `indexer/connectors/icims.py` |
| Status | **Building**: 50 sites seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/icims`). Not yet two scheduled runs per site |

## Pages (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Search | `GET https://{site}.icims.com/jobs/search?ss=1&pr={page}&in_iframe=1` | The iframe view of the careers page. `li.iCIMS_JobCardItem` cards: title, link, location ("US-GA-Lawrenceville", several joined with " \| "), sometimes a timestamp. 20–50 cards a page. The paging block says "Page 1 of 8"; every page is read, and an empty page before the last fails the run. |
| Job page | `GET {card link}?in_iframe=1` | `JobPosting` JSON-LD: description, date, employment type, location, employer. New and changed jobs only. |
| Unknown site | the search | `HTTP 404` |
| Disabled site | the search | title "Unavailable": treated as not found |

The **site name varies** (`careers-x`, `uscareers-x`, `external-x`, `nfpus-careers-aon`), so the identifier is the whole subdomain.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | numeric id in the job link | |
| `title` | JSON-LD `title`, else the card | |
| `company` | JSON-LD `hiringOrganization` | e.g. "SOUTO" |
| `description_html` | JSON-LD `description` | |
| `location`, `locations` | JSON-LD `jobLocation`, plus the card's places | "US-NC-Charlotte \| US-SC-Rock Hill" → two places; JSON-LD "UNAVAILABLE" values are dropped; a shorter spelling of a place gives way to the fuller one |
| `source_url`, `apply_url` | JSON-LD `url` | Applications start on the job page |
| `posted_at` | JSON-LD `datePosted`, else the card's timestamp | |
| `employment_type` | JSON-LD `employmentType` | |
| `salary` | JSON-LD `baseSalary` | Rarely given |

## Sample (2026-11-21, two database runs each)

| Site | Jobs | Requests, first / second run |
| --- | --- | --- |
| careers-gocs | 59 | 64 / 3 |
| careers-electronic-therapy | 58 | 61 / 3 |
| careers-tecequipment | 55 | 58 / 3 |
| careers-ja-axa | 50 | 51 / 1 |

Employment type and posted date filled on 100%; no invalid jobs; second runs unchanged. `indexer seed-candidates` tried 59 sites to find 50 (6 empty, 3 gone).

## Known gaps

- **First runs cost a page per job.**
- **No total job count** to check beyond the page count.
- **Remote** only when the location or JSON-LD says so.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/icims.yaml` (50)
- [x] Recorded fixtures (Apetito's three search pages, Souto) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
