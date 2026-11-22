# Job boards: sitemap + JSON-LD (Group D)

| | |
| --- | --- |
| Family | Structured data (`indexer/connectors/families/jsonld.py`) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second per board domain |
| Platforms built on it | JBoard.io, SmartJobBoard, Niceboard, Jobiqo, WP Job Manager, Jobboardly (one page each: `docs/connectors/<platform>.md`) |

Job board platforms publish their listings for Google Jobs: each listing page carries `JobPosting` JSON-LD, and the sitemap lists every listing. One reader covers them; each platform supplies a regex for its job-page paths and, where needed, which sitemaps to read or skip, or its own way of listing jobs (SmartJobBoard, whose sitemap has none).

## How a board is read (verified live 2026-11-22)

| Step | Request | Notes |
| --- | --- | --- |
| Sitemaps | `GET {board}/robots.txt` → its `Sitemap:` lines (same-host ones first), else `{board}/sitemap.xml` | Indexes are followed; when an index names sitemaps whose **path** looks like jobs (the host often says "jobs" itself) (`job`, `vacanc`, `position`, `career`, or the platform's own pattern), only those are read. Gzipped sitemaps are read. Up to 200 sitemaps. **Any sitemap that can't be read fails the run.** |
| Listing | `GET {job url}` (404 and 410 accepted) | The `JobPosting` JSON-LD. New and changed listings only; the sitemap's `lastmod` is part of the listing, so a changed `lastmod` re-reads the page. |

**Identifier:** the board's host (`kcgovjobs.org`). Most boards run on their own domain, so they're added by host.

## Closures (CLAUDE.md section 8, rule 4)

Boards often leave a listing in the sitemap after it closes. A listing whose own page answers **404 or 410, has no `JobPosting` markup, or has a `validThrough` in the past** counts as **missing**, not present, though it is listed (the run reports it as `gone`). The ordinary rules then apply: one miss keeps it open, a second clean run in a row closes it. A listing whose page couldn't be fetched at all is neither present-and-valid nor gone: the run is partial and closes nothing. Seen live: one of three sampled Force Brands listings was gone.

A stored listing whose `validThrough` passes between runs is caught too: the check also runs on the stored page when the sitemap entry hasn't changed.

## Field mapping

| Record field | JSON-LD | Notes |
| --- | --- | --- |
| `external_id` | the platform's id in the URL, else the path | |
| `title` | `title` | |
| `company` | `hiringOrganization.name` | The employer, not the board |
| `description_html` | `description` | |
| `location`, `locations` | `jobLocation` addresses | "Remote" when `jobLocationType` is `TELECOMMUTE` and no place is given |
| `source_url`, `apply_url` | the listing URL | |
| `posted_at` | `datePosted` | |
| `employment_type` | `employmentType` | |
| `remote` | `jobLocationType`, or the place | |
| `salary` | `baseSalary` | |
| `requisition_id` | `identifier.value` | |

## Finding boards

Search engines rarely index "powered by" footers, and the Common Crawl URL index timed out (504) on 2026-11-22. What worked: fingerprinting every board in public lists (the awesome-job-boards list on GitHub: 590 hosts), vendors' showcase and customer pages, links on vendors' own sites, and named customers, each **kept only when the page carries the platform's markup** (asset hosts, script names). Two "customers" turned out to run on other platforms (Chirorecruit: Jobboardly, listed by SmartJobBoard; jobs.ogv.energy: WP Job Manager, mentioned by Jobiqo). Guardian Jobs (Madgex) has closed.

## Known gaps

- **Board sizes vary hugely**: jobs.blog (WP Job Manager's showcase) lists 16,367; first runs cost a page per listing.
- **Changing `lastmod`** on every regeneration would re-read every listing; not seen yet.
- **Terms of use and robots rules:** robots.txt is read for sitemaps; its `Disallow` rules are not yet enforced in the fetch layer (none of the boards seen disallow listing pages to all agents).
