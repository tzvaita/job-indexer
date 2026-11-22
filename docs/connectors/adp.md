# ADP Workforce Now

| | |
| --- | --- |
| Platform slug | `adp` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `adp.com` |
| Code | `indexer/connectors/adp.py` |
| Status | **Building**: 50 career centres seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/adp`). Not yet two scheduled runs per centre |

## Endpoints (verified live 2026-11-22)

The career centre page (`workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid=…&ccId=…`) reads public JSON resources; so does the connector.

| Purpose | Request | Notes |
| --- | --- | --- |
| Requisitions | `GET …/careercenter/public/events/staffing/v1/job-requisitions?cid=&ccId=&lang=en_US&$top=100&$skip={n}` | `meta.totalNumber`; title, locations, pay range, worker category, posting date, client requisition number. **Some centres serve 20 a page whatever is asked**, so `$skip` advances by the rows served. |
| Requisition | `GET …/job-requisitions/{itemID}?cid=&ccId=` | The description. New and changed jobs only. |
| Unknown centre | the list | `404` |

**Identifier:** `{cid}/{ccId}`, e.g. `17283487-…/19000101_000001`. Postings flagged internal (`InternalPostingFlag`) are skipped. The resources were learned from the MIT-licensed ats-scrapers ADP scraper and confirmed live.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | `itemID` | |
| `title` | `requisitionTitle` | |
| `company` | the source row | The centre doesn't name the employer |
| `description_html` | `requisitionDescription` | |
| `location`, `locations` | `requisitionLocations[].nameCode.shortName` ("Towson, MD, US"), else the address | |
| `source_url`, `apply_url` | `recruitment.html?cid=&ccId=&jobId={itemID}&source=CC2` | |
| `salary` | `payGradeRange` min/max/currency; period from the `SalaryType` field ("Hourly") | Backwards ranges (68000 to 65000) are swapped; bounds more than twice apart (60000 to 28.85) mix periods and are left as given |
| `employment_type` | `workLevelCode` ("Full Time") | |
| `posted_at` | `postDate` | |
| `requisition_id` | `clientRequisitionID` | |

## Sample (2026-11-22, two database runs each)

| Centre (cid) | Jobs | Invalid | Requests, first / second run |
| --- | --- | --- | --- |
| 3fe15c4a-… | 18 | 1 | 20 / 1 |
| ca2f5865-… (Friends House) | 12 | 0 | 13 / 1 |
| 4d809c54-… (Charles Wright Academy) | 6 | 0 | 7 / 1 |
| b9de44b8-… | 1 | 1 | 3 / 2 |

All `ok`; second runs unchanged. The two invalid jobs have no location. The seeded centres are small (the larger ones failed seeding on the page-size bug, since fixed); a 100-job centre (`61b8dc03-…`) reads in full by dry run. `indexer seed-candidates` tried 67 centres to find 50.

## Known gaps

- **First runs cost a call per job.**
- **The 15 seeding failures** were the page-size bug above, fixed after seeding; those centres weren't re-tried.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/adp.yaml` (50)
- [x] Recorded fixtures (First Financial's list and a requisition) and tests, including capped pages and backwards ranges
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
