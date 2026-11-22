# HireBridge

| | |
| --- | --- |
| Platform slug | `hirebridge` |
| Family | Templated HTML |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/hirebridge.py` |
| Status | **Building**: 50 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| List | `GET https://recruit.hirebridge.com/v3/Jobs/list.aspx?cid={id}` | Every open job on one page (198 on the largest seen): `JobDetails.aspx?cid=&jid=&bid=` links. |
| Job page | `GET …/JobDetails.aspx?cid=&jid=&bid=` | No JSON-LD; labelled blocks `jobtitle`, `jobloc`, `jobdesc`, `skilldesc`. New and changed jobs only. |

**Identifier:** the company id (`cid`). Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | `jid` |
| `title` | `jobtitle` |
| `company` | the source row |
| `description_html` | `jobdesc` + `skilldesc` + qualifications, headed |
| `location` | `jobloc`: the employer's own place name ("Kiawah Island Club") |

## Known gaps

- **Places are names, not addresses**, as the employer writes them.
- **No dates, type or pay.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/hirebridge.yaml` (50)
- [x] Recorded fixtures (Kiawah Island Club's list and a job) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
