# Teamtailor

| | |
| --- | --- |
| Platform slug | `teamtailor` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second per host. Every company has its own host (`{company}.teamtailor.com`); a run is one request. |
| Code | `indexer/connectors/teamtailor.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/teamtailor`). Not yet two scheduled runs per company |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| Job feed | `GET https://{company}.teamtailor.com/jobs.rss` | RSS 2.0 with a `tt:` namespace. Every published job with its description; no paging. No cap seen: the largest seeded companies list 82, 54 and 44 jobs, and Polestar's 10 match its careers page. `?page=2` returns the same feed. |
| Unknown company | the same | `HTTP 404` (HTML) |
| Apply form | `{job link}/applications/new` | Answers 200; used as the apply URL |

Companies on their own domain (Quintessential Brands: `careers.quintessentialbrands.com`) still answer on their `teamtailor.com` subdomain; the job links in the feed point at the custom domain.

## Field mapping

| Record field | RSS field | Notes |
| --- | --- | --- |
| `external_id` | `guid` | UUID |
| `title` | `title` | |
| `company` | item `company_name` when present (multi-brand accounts), else the channel `title` | |
| `description_html` | `description` | Entity-escaped HTML, unescaped once by the XML parser |
| `location`, `locations` | `tt:locations/tt:location`: `city`, `country` (else the location `name`) | e.g. "Brussels, Belgium" |
| `source_url` | `link` | |
| `apply_url` | `link` + `/applications/new` | |
| `posted_at` | `pubDate` | RFC 822 |
| `remote` | `remoteStatus` | `fully` → remote, `hybrid` → hybrid, `onsite` → on site. `none` (not stated) and `temporary` stay unknown. |
| `employment_type`, `salary`, `requisition_id` | not in the feed | |

## Sample (2026-11-21, two database runs each)

| Company | Jobs listed | Invalid | Bytes | Remote filled | Several locations |
| --- | --- | --- | --- | --- | --- |
| gallagher-1742430446 | 82 | 0 | 0.7 MB | 0% | 20% |
| savills-spain | 54 | 1 | 0.2 MB | 72% | 0% |
| libraassistans | 44 | 0 | 0.2 MB | 0% | 5% |
| unikalss | 41 | 0 | 0.3 MB | 56% | 5% |
| hrplus-1669824102 | 35 | 2 | 0.1 MB | 21% | 18% |

One request per run; second runs reported every job unchanged. `indexer seed-candidates` tried 60 companies to find 50: 4 were empty, 2 gone, 2 had custom domains in place of a slug, 2 listed only jobs without a location.

## Known gaps

- **Jobs without a location** (trustee and remote-anywhere roles) fail validation, because location is required: 3 of 256 in the sample.
- **Remote is often unknown:** "none" is the default and says nothing.
- **No employment type or salary** in the feed. Job pages may carry JSON-LD with more; not explored.
- **Custom domains** are not detected; add such companies by their `teamtailor.com` subdomain.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/teamtailor.yaml` (50)
- [x] Recorded response fixtures (Polestar, Birmingham DRC, Quintessential Brands) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, 3 invalid without a location)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for five companies so far.
- [x] This page
