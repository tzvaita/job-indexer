# SAP SuccessFactors

| | |
| --- | --- |
| Platform slug | `successfactors` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per employer domain |
| Code | `indexer/connectors/successfactors.py` |
| Status | **Building**: sites seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/successfactors`). Not yet two scheduled runs per site |

Covers **Recruiting Marketing** career sites (`{company}.jobs2web.com`, or the employer's own domain such as `jobs.ferrari.com`). The legacy Recruiting Management pages (`career{N}.successfactors.com/career?company=…`, 45 of 1,603 rows in the ats-scrapers list) aren't handled yet.

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Job feed | `GET https://{host}/sitemal.xml` | RSS (SAP's spelling, undocumented but stable): title, full description (HTML escaped twice), link, posting id, employer, location, expiry date, sometimes a job function. Every job in one response; large sites are big (GXO, 1,325 jobs: 14 MB). |
| Job page | `GET {link}` | Read only for the locale check below |
| Retired site | the feed | `410`, or a redirect to `/deactivated-site/` |

**Identifier:** the host. Bare names from employer lists (`ace1950`) mean `ace1950.jobs2web.com`. The feed path was learned from the MIT-licensed ats-scrapers SuccessFactors scraper and confirmed live.

## Locale copies

A site that posts a job in several locales lists **one feed item per locale**, each with its own id and often the very same English text. Ferrari's feed has 32 items; its own search page shows 16. Text alone can't tell these from twin openings: Luminous lists two "Graduate Engineer Trainee" jobs in Gopalpur with identical text, and its search page shows both.

What separates them is the job page's `lang` (`it-IT` against `en-US`) and the ids: a job's locale copies get consecutive posting ids, 100 apart. So the connector:

1. groups items with the same title and place and text at least 80% alike, keeping only items with a neighbour 100 ids away;
2. if any such group exists, reads the home page: a site that links to one locale only (`?locale=en_US`) can have no copies, and the check stops there (Checkers: 6,307 jobs, many identical store adverts with consecutive ids, 1 extra request instead of 620);
3. otherwise reads those items' job pages for their `lang` (Ferrari: 26 requests; GXO: 6);
4. treats items in *different* locales as one job (keeping the lowest id, the others listed under `copies`) and items in the same locale as separate jobs.

A failed page read fails the run rather than guess. If a site's copies don't have consecutive ids, they stay as duplicates; no job is dropped.

## Field mapping

| Record field | Feed field | Notes |
| --- | --- | --- |
| `external_id` | `id` | |
| `title` | `title` | The place in brackets at the end is removed ("Assistant Manager (Gagret, Himachal Pradesh, IN)" → "Assistant Manager") |
| `company` | `employer` | |
| `description_html` | `description` | Unescaped once more |
| `location`, `locations` | `location` | One place per item |
| `source_url`, `apply_url` | `link` | Applications start on the job page |
| `remote` | the place, when it says remote | |
| `posted_at`, `salary`, `employment_type` | not provided | |

## Sample (2026-11-21, two database runs each)

| Site | Locales | Jobs | Requests per run |
| --- | --- | --- | --- |
| apply.checkers.com | 1 | 6,307 | 2 (622 before the single-locale skip) |
| jobs.gxo.com | 10 | 1,327 | 7 |
| jobs.surteco.com | | 36 | 1 |
| jobs.ferrari.com | 2 | 19 (32 feed items) | 27–28 |

All `ok`, second runs unchanged, none invalid. `indexer seed-candidates` found 15 sites from the list's short names, then 49 more from its URLs' hosts (64 seeded).

## Known gaps

- **Custom domains can't be detected from a URL.** `POST /v1/sources` with `https://jobs.ferrari.com/` won't recognise it; those sites are added by host (`indexer add successfactors:jobs.ferrari.com`). Recognising them by page markup is an open item.
- **No posting date, salary or employment type** in the feed; the job pages may have them (not read).
- **Large feeds** download in full on every run.
- **Legacy career pages** not handled.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/successfactors.yaml` (64)
- [x] Recorded feeds (Ferrari with locale copies, Luminous with twin openings) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
