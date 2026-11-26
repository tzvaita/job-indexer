# jobBoardHQ

| | |
| --- | --- |
| Platform slug | `jobboardhq` |
| Family | Structured data: job pages carry `JobPosting` JSON-LD (`JsonLdBoardConnector` in `indexer/connectors/families/jsonld.py`); the job list comes from the board's WebForms search page, not a sitemap |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per host |
| Code | `indexer/connectors/jobboardhq.py` |
| Status | **Building**: 6 boards seeded on 2026-11-26 and refreshed every 12 hours by the worker. Not yet two scheduled runs per board |

## Endpoints (verified live 2026-11-26)

| Purpose | Request | Notes |
| --- | --- | --- |
| Job list, page 1 | `GET https://{board}/search` | ASP.NET WebForms page, 20 rows. Every open job, featured ones first. |
| 100 rows a page | `POST` the page's own form back to the URL it was served from, with `__EVENTTARGET=ctl00$MainContent$ddlPageRows` and that select set to `100` | The form's hidden fields (`__VIEWSTATE` and the rest) are echoed back as served. |
| Page N | The same postback with `__EVENTTARGET=Page`, `__EVENTARGUMENT=N` | The pager names every page (`__doPostBack('Page', 'N')`); each answer shows its number in `.pagerCurrentPage`. `?page=2` and path variants return page 1. |
| Job page | `GET /job/{code}/{slug}/{city}/{state}` | Full `JobPosting` JSON-LD. New and changed jobs only. |
| Apply | `/applyredirect/{code}` (the job page's Apply button) | A 302 to the employer's own application page (Tokio Marine's go to ADP). Jobs without the button are applied for on the board; their apply URL is the job page. |

There is **no sitemap** and the **Atom feed is empty**, so the generic sitemap reader can't be used.

**Identifier:** the board's host (`tokiomarinegroup.jobboardhq.com`, `jobs.macslist.org`). `detect` recognises `*.jobboardhq.com`; boards on their own domains are added by host (`indexer add jobboardhq:jobs.example.org`).

**Completeness:** every page up to the last one the pager names must come back as the page asked for and hold jobs, else the run fails (`IncompleteRun`). A search shows at most "the top N jobs" (500 on the military family boards, 1,000 on njschooljobs.com); when that notice is on the page the run fails at once, since the hidden jobs would otherwise look closed.

**Closures:** as for every JSON-LD board ([jsonld-boards.md](jsonld-boards.md)): a job page answering 404 or 410, without its `JobPosting`, or past its `validThrough` counts as gone. These boards set `validThrough` about 11 days ahead and move it on each import (all of Tokio Marine's jobs said 2026-12-07 on 2026-11-26).

**User agent:** ASP.NET treats `JobIndexerBot/0.1` as a browser without script and leaves the postback script and `__EVENTTARGET` fields out of the page. The server still honours a postback that carries them, so the connector adds them itself; no other user agent is needed.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | the job code in the URL (`vcqfmf`) |
| `company` | JSON-LD `hiringOrganization` (the employer, not the board) |
| `apply_url` | the `/applyredirect/{code}` link when the job page has one, else the job page |
| everything else | JSON-LD, as for every board |

The listing row's title and company line (company, place, date) are kept with the listing, so an edited job's page is read again.

## Boards

Found through certificate-transparency logs (Cert Spotter) for `*.jobboardhq.com` and footer credits. Seeded: Beale AFB, Wright-Patterson AFB and Kadena (military family readiness boards), Tokio Marine Group, Lyntris, MACSLIST (`jobs.macslist.org`). Left out, with the reason in `seeds/jobboardhq.yaml`: six capped boards (afdwjobs, grandforksmfrcjobs, jbcjobs, mcconnelljobs, scottmfrc, vandenberg) and njschooljobs.com, one stale board (oracle: newest job 2026-09-17), a duplicate host (kadenaafrc is kadenamfrc) and three without a job list.

## Known gaps

- **Capped boards can't be read.** Splitting by the board's filters (its "Job" and "Volunteer" boxes, say) might bring a capped board under the cap, as for Workday; not tried, since on the military boards almost every listing is a "Job".
- **Not only jobs:** some boards also list volunteer roles, scholarships, classes or events next to jobs, from the same search. They are indexed if their page carries `JobPosting` markup.
- **A stalled import closes a board's jobs:** if a board stops importing for more than about 11 days, its `validThrough` dates pass and its jobs close after two clean runs (as oracle.jobboardhq.com's would).
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers or boards in `seeds/jobboardhq.yaml` (6)
- [x] Recorded fixtures (Tokio Marine's four pages and a job; a capped board's search page) and tests (`tests/connectors/test_jobboardhq.py`)
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
