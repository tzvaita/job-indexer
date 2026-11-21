# Recruitee

| | |
| --- | --- |
| Platform slug | `recruitee` |
| Family | Public feed |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second per host. Every company has its own host (`{company}.recruitee.com`), and a run is one request. |
| Code | `indexer/connectors/recruitee.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/recruitee`). Not yet two scheduled runs per company |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| List published offers | `GET https://{company}.recruitee.com/api/offers/` | Every offer with its description in one response. No paging, no total. 0.3–0.8 MB for 27–79 offers. |
| Unknown company | the same | `HTTP 404`. The run fails with `SourceNotFound`. |

The subdomain is case-insensitive. Companies with their own careers domain (IXON: `vacancies.ixon.cloud`) still answer on their `recruitee.com` subdomain, which is what the connector uses; the custom domain appears in `careers_url`.

## Field mapping

| Record field | Recruitee field | Notes |
| --- | --- | --- |
| `external_id` | `id` | |
| `title` | `title` | In the company's default language; other languages under `translations` are not used |
| `company` | `company_name` | |
| `description_html` | `description` + `requirements` | Requirements under an `<h3>` when present (it was null in every sample) |
| `location` | `location` | e.g. "Beugen, Noord-Brabant, Netherlands" |
| `locations` | `locations[]` (`city`, `state`, `country`) | Trimmed and de-duplicated: Orange Burkina lists "Ouagadougou" twice, once with a trailing space |
| `source_url` | `careers_url` | Often on the company's own domain |
| `apply_url` | `careers_apply_url` | `…/c/new` |
| `posted_at` | `published_at` | "2026-11-19 16:51:14 UTC" |
| `employment_type` | `employment_type_code` | `fulltime_permanent` → full time; `fulltime_fixed_term` → temporary (fixed-term contracts); `internship`; part-time codes → part time |
| `remote` | `remote`, `hybrid`, `on_site` | Several can be true at once; the most flexible wins: remote, then hybrid, then on site |
| `salary` | `salary.min`, `salary.max`, `salary.currency`, `salary.period` | Amounts arrive as strings ("2729.89"). Currency and period are often set with no amounts; that counts as no salary. |
| `requisition_id` | not provided | |

Only offers with `status: published` are kept (the endpoint returned no others).

## Sample (2026-11-21, two database runs each)

| Company | Offers | Bytes | Salary | Remote | Employment type | Several locations |
| --- | --- | --- | --- | --- | --- | --- |
| kultolymphades | 79 | 0.7 MB | 23% | 100% | 100% | 1% |
| onejar1 | 55 | 0.7 MB | 4% | 100% | 100% | 25% |
| percassi | 51 | 0.5 MB | 0% | 100% | 100% | 0% |
| swh | 33 | 0.8 MB | 3% | 100% | 100% | 48% |
| geodis | 27 | 0.3 MB | 63% | 100% | 100% | 7% |

One request per run each, no invalid offers; second runs reported every offer unchanged. `indexer seed-candidates` tried 53 companies to find 50 with offers (3 were empty).

## Known gaps

- **Fixed-term full-time is classed as temporary.** Our employment types have no "full-time, fixed term"; temporary is the closer fit, but filters for full time will miss these.
- **Only the default language** is indexed when an offer is translated.
- **Custom domains** (`vacancies.ixon.cloud`) are not detected; add such companies by their `recruitee.com` subdomain.
- **No total** to check the response against.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/recruitee.yaml` (50)
- [x] Recorded response fixtures (IXON, Muto, Orange Burkina) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs of five companies, 245 offers, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for five companies so far.
- [x] This page
