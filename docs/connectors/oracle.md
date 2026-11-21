# Oracle Recruiting Cloud

| | |
| --- | --- |
| Platform slug | `oracle` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second for `oraclecloud.com` (every tenant shares it) |
| Code | `indexer/connectors/oracle.py` |
| Status | **Building**: 50 sites seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/oracle`). Not yet two scheduled runs per site |

Also covers Taleo **Enterprise** customers that moved to Oracle's Candidate Experience sites.

## Endpoints (verified live 2026-11-21)

The career site (`https://{pod}.fa.{region}.oraclecloud.com/hcmUI/CandidateExperience/en/sites/{site}`) reads Oracle's public REST resources; so does the connector.

| Purpose | Request | Notes |
| --- | --- | --- |
| Job list | `GET {host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations&finder=findReqs;siteNumber={site},limit=200,offset={n},sortBy=POSTING_DATES_DESC` | 200 a page; `TotalJobsCount` is the total. Title, posted date, primary and secondary locations, workplace type, business unit. |
| Job details | `GET …/recruitingCEJobRequisitionDetails?onlyData=true&expand=all&finder=ById;Id="{id}",siteNumber={site}` | Description, responsibilities, qualifications, schedule, flex fields (some employers add pay). New and changed jobs only. |
| Unknown site | the list | `400` |

**Identifier:** `{host}/{site}`, e.g. `enyj.fa.em3.oraclecloud.com/CX_1001`. Site numbers are upper-cased for links. The resources were learned from the MIT-licensed ats-scrapers Oracle scraper and confirmed live.

**Completeness:** the run fails unless the jobs served reach `TotalJobsCount`, less a slack of 1 per 1,000 (minimum 1). Edel's site counts 1,089 and serves the same 1,088 under every sort order; a lost page would be 200 short. Totals over 10,000 fail the run: Oracle serves nothing past that offset, and splitting by posting-date facets isn't built.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id`, `requisition_id` | `Id` | |
| `title` | `Title` | |
| `company` | the source row, unless it is a host-derived name ("Fa Eyip Saasfaprod1"); then `LegalEmployer` or `BusinessUnit` | |
| `description_html` | `ExternalDescriptionStr` + `ExternalResponsibilitiesStr` + `ExternalQualificationsStr` | |
| `location`, `locations` | `PrimaryLocation` and `secondaryLocations` | |
| `source_url`, `apply_url` | `…/sites/{site}/job/{id}` | Applications start on the job page |
| `posted_at` | `PostedDate` | |
| `remote` | `WorkplaceTypeCode` (`ORA_REMOTE`, `ORA_HYBRID`, `ORA_ON_SITE`) | Often empty |
| `employment_type` | `JobSchedule`, else `WorkerType` | "Part time", often empty |
| `salary` | a flex field whose prompt names pay ("Hourly Salary Range": "22.64 - 31.70") | |

## Sample (2026-11-21, two database runs each)

| Site | Jobs | Invalid | Requests, first / second run |
| --- | --- | --- | --- |
| ejox.fa.ap1.oraclecloud.com/CX_7 | 117 | 84 | 203 / 86 |
| hdcs.fa.ap1.oraclecloud.com/CX_9001 | 65 | 1 | 67 / 2 |
| fa-evzn-saasfaukgovprod1.fa.ocs.oraclecloud.com/UKSBS | 26 | 0 | 27 / 1 |

All `ok`; second runs unchanged. The invalid jobs have **no description at all** in Oracle's details (checked by hand), so they're left invalid. Invalid jobs aren't stored, so each run fetches their details again (CX_7: 84 extra requests a run).

`indexer seed-candidates` tried 60 sites to find 50.

## Known gaps

- **Empty descriptions** on some employers' jobs.
- **Invalid jobs are re-fetched every run** (a pipeline-wide behaviour, worst here).
- **Over 10,000 jobs** isn't handled.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/oracle.yaml` (50)
- [x] Recorded fixtures (Swansea Council's list and a job, St. Joseph's Health's pay field) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
