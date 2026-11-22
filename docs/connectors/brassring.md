# BrassRing

| | |
| --- | --- |
| Platform slug | `brassring` |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per platform domain |
| Code | `indexer/connectors/brassring.py` |
| Status | **Building**: 41 employers seeded and refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Search page | `GET https://sjobs.brassring.com/TGnewUI/Search/Home/Home?partnerid=&siteid=` | A request token (`__RequestVerificationToken`), an anonymous session value (`CookieValue`), and the site's settings: its title and summary fields (`JobFieldsToDisplay`) and keyword fields. |
| Search | `POST …/TgNewUI/Search/Ajax/MatchedJobs` | With the token as `RFT`: 50 a page until `JobsCount` rows are served. Each job's `Questions`: title, reqid, last updated, and on some sites its text and place. |
| Job details | `POST …/TgNewUI/Search/Ajax/JobDetails` | Labelled fields ("Job Description", "Pay Range", a location field) and the employer's name (`partnername`). New and changed jobs only. |

**Identifier:** `partnerid/siteid`. The search payload is the site's own (read from its script), not guessed; a guessed one answered 500, and the right shape without the keyword fields answered 0 jobs. Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live with `indexer seed-candidates`.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id`, `requisition_id` | `reqid` |
| `title` | the site's title field |
| `company` | `partnername` |
| `description_html` | the summary field, else the details' description |
| `location` | a `location` field, a details field labelled with a place, else "City, ST" at the end of the title (MSCCN) |
| `salary` | a details field labelled pay or salary |
| `source_url / apply_url` | the job's `Link` |

## Known gaps

- **No place** on some sites (University of Kansas): those jobs are invalid. Of 136 candidates, 41 were seeded; 65 had no jobs, 24 had jobs but none of a sample of three valid (mostly no place), 3 failed.
- **First runs cost a details call per job.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/brassring.yaml` (41)
- [x] Recorded fixtures (MSCCN's search page (token masked) and 50 jobs, Westat's job details) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
