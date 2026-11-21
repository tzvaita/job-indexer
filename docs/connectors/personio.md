# Personio

| | |
| --- | --- |
| Platform slug | `personio` |
| Family | Public feed (with a job-page fallback) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second per host. Every company has its own host (`{company}.jobs.personio.com`). |
| Code | `indexer/connectors/personio.py`; shared JSON-LD reader in `indexer/normalise/jsonld.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/personio`). Not yet two scheduled runs per company |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| XML feed | `GET https://{company}.jobs.personio.com/xml` | Every position with its description sections, in one request. Root `<workzag-jobs>`, one `<position>` each. Some companies switch it off: `HTTP 404` with an HTML "Page Not Found". |
| XML feed in English | `GET …/xml?language=en` | Only English text: positions without an English version come back with empty `<jobDescriptions>`. |
| Position list | `GET https://{company}.jobs.personio.com/search.json` | Works when the feed is off. Names, offices, localised labels; **no descriptions**. |
| Job page | `GET https://{company}.jobs.personio.com/job/{id}` | HTML. Usually a schema.org `JobPosting` in JSON-LD; some pages have none. |
| Unknown company | all of the above | `HTTP 404` |

Both `.jobs.personio.com` and `.jobs.personio.de` hosts serve the same sites; the source's URL decides which is used.

## How a run reads a company

1. **XML feed, default language.** Each description comes in the company's own language. A position that exists only in another language (AMSilk's English-only internship) comes back empty.
2. **If any position is empty, the English feed once** (one more request), and empty descriptions are filled from it.
3. **Still empty:** that position's job page.
4. **Feed switched off (404):** `search.json` lists the positions, and each new or changed one's description comes from its job page: the JSON-LD `description`, or, on pages without JSON-LD, the description blocks themselves (`div.jb-description-item`, an `<h2>` heading and a `div.rich-text-content` each).

Descriptions are therefore in whatever language the company publishes, usually German.

## Field mapping

| Record field | Feed (XML) | Fallback (`search.json` + page) |
| --- | --- | --- |
| `external_id` | `id` | `id` |
| `title` | `name` | `name` |
| `company` | `subcompany`, else the source's name | `subcompany`, else JSON-LD `hiringOrganization` |
| `description_html` | `jobDescriptions` sections, each under an `<h3>` | JSON-LD `description`, or the page's description blocks |
| `location`, `locations` | `office` + `additionalOffices` | `offices` (JSON-LD `jobLocation` only when there are none) |
| `source_url`, `apply_url` | `https://{host}/job/{id}` (the form is on the page) | same |
| `posted_at` | `createdAt` | JSON-LD `datePosted`; pages without JSON-LD give none |
| `employment_type` | `employmentType` (intern, trainee, freelance, temporary, permanent), refined by `schedule` (full-time, part-time) | JSON-LD `employmentType` (first listed), else the localised labels |
| `remote` | only when the office name says remote | same |
| `salary`, `requisition_id` | not provided | not provided |

## Sample (2026-11-21, two database runs each)

| Company | Positions | Path | Requests, first / second run | Several locations |
| --- | --- | --- | --- | --- |
| canal-control | 43 | feed | 1 / 1 | 5% |
| bglobaltech | 21 | feed + English feed + 2 pages | 4 / 2 | 24% |
| mlh | 19 | feed | 1 / 1 | 0% |
| safetonet-family-store | 18 | feed | 1 / 1 | 17% |
| wks-technik | 18 | feed | 1 / 1 | 0% |
| gfnw-connect | 6 | search.json + pages without JSON-LD | 8 / 2 | 17% |

No invalid positions; second runs reported every position unchanged and fetched no pages. Employment type was filled on 100%. `indexer seed-candidates` tried 57 companies to find 50 with positions (6 empty, 1 gone).

## Known gaps

- **Remote status** is almost never known (0% in the sample): Personio has no field for it.
- **Posted date** is missing for companies whose feed is off and whose pages lack JSON-LD (gfnw-connect).
- **The page fallback depends on Personio's markup** (`jb-description-item`, `rich-text-content`). If those class names change, descriptions on feed-less sites go empty and the positions show up as invalid on the runs page.
- **Language:** descriptions are in the company's default language; translations are not stored.
- **Custom domains** are not detected.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/personio.yaml` (50)
- [x] Recorded response fixtures (AMSilk feeds, Altendorf feed, Elly & Stoffl and Glasfaser NordWest pages) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for six companies so far.
- [x] This page
