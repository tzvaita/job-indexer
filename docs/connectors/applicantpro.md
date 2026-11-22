# ApplicantPro and iSolvedHire

| | |
| --- | --- |
| Platform slugs | `applicantpro`, `isolvedhire` (one engine: isolved bought ApplicantPro) |
| Family | Hidden JSON |
| Transport rung | 1 (plain HTTP) |
| Rate limit | 1 request/second for each host's domain |
| Code | `indexer/connectors/applicantpro.py` (`ApplicantProConnector`, `IsolvedHireConnector`) |
| Status | **Building**: 50 employers seeded on each, refreshed every 12 hours by the worker. Not yet two scheduled runs per employer |

## Endpoints (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Careers page | `GET https://{sub}.applicantpro.com/jobs` (or `.isolvedhire.com`) | Names its site: `"domain_id":"3801"`. A disabled site says "This career site has been disabled" (served as 200): treated as not found. |
| Jobs | `GET …/core/jobs/{domain_id}?getParams={}` | JSON: every job with title, city, state, workplace type, employment type, pay fields, job URL; `jobCount` to check against. Found by trying the job-list component's paths (the page builds them at runtime). |
| Job page | `GET {jobUrl}` (`…/jobs/{id}`) | `JobPosting` JSON-LD with the description. New and changed jobs only. |

**Identifier:** the subdomain. Candidates came from OpenPostings' employer list (career-page URLs only; see docs/dependencies.md), each checked live.

## Field mapping

| Record field | Source |
| --- | --- |
| `external_id` | `id` |
| `title` | `title` |
| `company` | JSON-LD `hiringOrganization` |
| `description_html` | JSON-LD `description` |
| `location` | JSON-LD places, plus city and state |
| `source_url / apply_url` | `jobUrl` |
| `salary` | JSON-LD `baseSalary`, else min/max salary and pay type |
| `employment_type` | `employmentType` |
| `remote` | `workplaceType` |
| `posted_at` | JSON-LD `datePosted` |

## Known gaps

- **First runs cost a page per job.**
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/applicantpro.yaml` and `seeds/isolvedhire.yaml` (50 each)
- [x] Recorded fixtures (Payroll & Benefit Solutions' page, jobs and a job; a disabled site) and tests
- [x] A dry run that passes validation on all required fields
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page
