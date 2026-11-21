# Pinpoint

| | |
| --- | --- |
| Platform slug | `pinpoint` |
| Family | Public feed (job page for the posting date) |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 2 requests/second per host. Every company has its own host (`{company}.pinpointhq.com`). |
| Code | `indexer/connectors/pinpoint.py` |
| Status | **Building**: 50 companies seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/pinpoint`). Not yet two scheduled runs per company |

## Endpoints (verified live 2026-11-21)

| Purpose | Request | Notes |
| --- | --- | --- |
| List postings | `GET https://{company}.pinpointhq.com/postings.json` | `{"data": [...]}`: every posting with its description sections. No paging, no total. NCC Group's 80 came to 0.8 MB. |
| Job page | `GET {posting url}` (`/en/postings/{uuid}`) | HTML with a `JobPosting` JSON-LD block. Read only for `datePosted` (the list has no date). Fetched for new and changed postings only. |
| Apply form | `{posting url}/applications/new` | Linked from the job page |
| Unknown company | the list call | `HTTP 404` |

## Field mapping

| Record field | Pinpoint field | Notes |
| --- | --- | --- |
| `external_id` | `id` | |
| `title` | `title` | |
| `company` | from the source row | The API has no company name |
| `description_html` | `description`, `key_responsibilities`, `skills_knowledge_expertise`, `benefits` | Each under its `*_header` as an `<h3>` |
| `location` | `location.city` (else `location.name`) and `location.province` | There is no country field |
| `source_url` | `url` | |
| `apply_url` | `url` + `/applications/new` | |
| `posted_at` | job page JSON-LD `datePosted` | A failed page request makes the run `partial`; the record is still saved without the date |
| `employment_type` | `employment_type` | `full_time`, `permanent`, `permanent_full_time`, `fixed_term_contract` (→ temporary) |
| `remote` | `workplace_type` | `remote`, `hybrid`, `onsite` |
| `salary` | `compensation_minimum`, `compensation_maximum`, `compensation_currency`, `compensation_frequency` | Only when `compensation_visible`. Text-only values ("Competitive") are kept as raw text. |
| `requisition_id` | `job.requisition_id` | |

**Shared change:** "fixed term" now maps to temporary before "contract" is checked, so a fixed-term contract is temporary employment on every platform (Recruitee already mapped it that way).

## Sample (2026-11-21, two database runs each)

| Company | Postings | Requests, first / second run | Salary | Posted date | Requisition ID |
| --- | --- | --- | --- | --- | --- |
| holtgrp | 289 | 290 / 1 | 1% | 100% | 100% |
| nccgroup | 80 | 81 / 1 | 0% | 100% | 99% |
| alcumus | 78 | 79 / 1 | 19% | 100% | 85% |
| spiralyze | 48 | 49 / 1 | 98% | 100% | 0% |
| leadingedgeaviation | 4 | 5 / 1 | 100% | 100% | 100% |

Remote filled on 100%; no invalid postings; second runs unchanged with no page requests. `indexer seed-candidates` tried 53 companies to find 50 (3 empty).

## Known gaps

- **First runs cost a page per posting** just for the date (Holt Group: 290 requests, about 2.5 minutes).
- **No country** in locations.
- **Custom domains** are not detected.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/pinpoint.yaml` (50)
- [x] Recorded response fixtures (NCC Group, Leading Edge Aviation with a job page) and tests that check normalised output
- [x] A dry run that passes validation on all required fields (samples for all 50; full runs above, none invalid)
- [ ] Two successful *scheduled* runs visible on the dashboard. Two CLI runs for five companies so far.
- [x] This page
