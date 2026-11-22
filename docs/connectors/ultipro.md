# UKG Pro Recruiting (UltiPro)

| | |
| --- | --- |
| Platform slug | `ultipro` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for `ultipro.com` (and `ultipro.ca`) |
| Code | `indexer/connectors/ultipro.py` |
| Status | **Building**: 50 boards seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/ultipro`). Not yet two scheduled runs per board |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Search | `POST https://recruiting{N}.ultipro.com/{TENANT}/JobBoard/{board}/JobBoardView/LoadSearchResults` | The board's own search: 50 a page (`Top`, `Skip`), `totalCount`. Title, requisition number, full-time flag, structured addresses, posted date. |
| Opportunity page | `GET …/OpportunityDetail?opportunityId={id}` | Embeds `new US.Opportunity.CandidateOpportunityDetail({...})`: description, pay range, location type. New and changed jobs only. |
| Unknown board | the search | `404` |

**Identifier:** `{host}/{tenant}/{board guid}`, lower-case, e.g. `recruiting.ultipro.com/sou1053srgg/2aac115c-…`. Paths ignore case; links use the upper-case tenant code as UKG does. The page and search were learned from the MIT-licensed ats-scrapers UKG scraper and confirmed live.

## Field mapping

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | `Id` | |
| `title` | `Title` | |
| `company` | the source row | The board doesn't name the employer |
| `description_html` | `Description` (opportunity page) | |
| `location`, `locations` | `Locations[].Address` (city, state code, country) | "USA" → "US" for the common codes |
| `source_url`, `apply_url` | the opportunity page | |
| `posted_at` | `PostedDate` | |
| `employment_type` | `FullTime` (true / false) | |
| `remote` | `JobLocationType` 2, or the place | Only code 2 is mapped (as ats-scrapers reads it); the others aren't known |
| `salary` | `PayRange` and `PayRangeCurrencyCode` | No period given, and none is guessed |
| `requisition_id` | `RequisitionNumber` | |

## Sample (2026-11-22, two database runs each)

| Board | Employer | Jobs | Requests, first / second run |
| --- | --- | --- | --- |
| recruiting2.ultipro.com/sal1016salo/… | Salas O'Brien | 425 | 444 / 13 |
| recruiting.ultipro.ca/pro5002propa/… | Propak Systems | 79 | 81 / 2 |
| recruiting.ultipro.com/nor1020nairc/… | Aloha Air Cargo | 17 | 18 / 1 |
| recruiting2.ultipro.com/sal1013sibs/… | Salk | 5 | 6 / 1 |

Salas O'Brien's first run was **partial**: this machine's DNS failed on four opportunity pages ("Temporary failure in name resolution"), so nothing could close. The second run fetched those four and was `ok`. Employment type filled on 100%; none of these four publishes pay. `indexer seed-candidates` tried 50 boards to find 50.

## Known gaps

- **First runs cost a page per job** (425 jobs took about 15 minutes at 1/s).
- **Pay ranges have no period.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/ultipro.yaml` (50)
- [x] Recorded fixtures (Southeast Restoration's search and an opportunity page, INNOVIM) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
