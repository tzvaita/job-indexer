# Avature

| | |
| --- | --- |
| Platform slug | `avature` |
| Family | Hard (templated HTML whose fields differ per employer; some portals behind challenges) |
| Transport rung | 1 (plain HTTP) where it works; some portals need 5 (see gaps) |
| Rate limit | 1 request/second per host (`{company}.avature.net` hosts share `avature.net`) |
| Code | `indexer/connectors/avature.py` |
| Status | **Partial**: 61 portals seeded and refreshed every 12 hours by the worker; runs show on the dashboard (`/dashboard/platforms/avature`). Many listed portals can't be read; see gaps |

## Pages (verified live 2026-11-22)

| Purpose | Request | Notes |
| --- | --- | --- |
| Job list | `GET https://{host}/{portal}/SearchJobs?jobOffset={n}` | 25 a page (a larger page size is ignored), with a legend "1-25 of 133 results"; each page must start where the last ended and the total must hold. Links `…/JobDetail/{slug}/{id}`; share buttons repeat them and are skipped. |
| Job page | `GET {link}` | `.article__content__view__field` blocks: labelled ones are fields (place, date, type, pay), unlabelled ones and text-like labels ("Job Description", "Requirements") are the advert. Older portals keep the text in `div.jobDescription`. JSON-LD is used when present. New and changed jobs only. |
| Bare host | `https://{company}.avature.net/` | Redirects to Avature's **login** page: never a job list |

**Identifier:** `{host}/{portal}`, where the portal is the path before `SearchJobs`: `cdcn.avature.net/careers`, `delta.avature.net/en_US/careers`. Some portals redirect to the employer's own domain (`jobs.bmc.com`, `apply.deloitte.com`); job links then point there.

**Finding portals:** the ats-scrapers list gives many employers as a bare host. Each host was tried at `careers`, `en_US/careers`, `jobs`, `en_US/jobs` and `Careers`; 104 of 135 had a job list at one of those, 2 answered with an AWS WAF challenge, the rest none or unreachable.

## Field mapping

Labels vary by employer, so most fields are matched by keyword.

| Record field | Source | Notes |
| --- | --- | --- |
| `external_id` | id at the end of the job link | |
| `title` | the list's link text | |
| `company` | JSON-LD employer, else the source row | |
| `description_html` | JSON-LD, else unlabelled and text-labelled blocks, else `div.jobDescription` | |
| `location`, `locations` | "Location", else City + State + Country fields (BMC), else any label naming a location, city or region ("Location(s)", "Primary Location", "City / Region") | |
| `source_url`, `apply_url` | the job link | |
| `posted_at` | JSON-LD, else a "Date" / "Date Published" field ("Monday, November 2, 2026", "11-Sep-2026") | Numeric dates are skipped: day/month order differs between portals |
| `employment_type` | "Employment Type", "Job Type", "Schedule" | |
| `remote` | a "Remote/Hybrid" field, or the place | |
| `salary` | a pay field, or "Pay Range" inside the text, with "Pay Type" as the period | |

## Sample (2026-11-22, two database runs each)

| Portal | Jobs | Requests, first / second run |
| --- | --- | --- |
| cdcn.avature.net/careers (Consumer Direct Care Network) | 133 | 139 / 6 |
| paybackgroup.avature.net/careers | 23 | 26 / 3 |
| laplanduk.avature.net/careersmarketplace | 10 | 12 / 2 |

All `ok`, none invalid; second runs unchanged. The first seeding pass kept 29 of 104 portals; most failures were place labels and text blocks the first version didn't read. A second pass with the label handling above added 32 more (61). Of the rest, 27 still had no valid sampled job (other templates, places only in the text).

## Known gaps

- **Blocked portals** (Delta, CBRE): AWS WAF JavaScript challenge, recorded as `Blocked` at rungs 1–2. **Rung 5, 2026-11-28:** Delta's check passes by itself in the browser and the job list loads. Its template differs: the "1-10 of 141 results" legend is in `.pagination__legend` (10 a page), and the place is only on the list card's subtitle ("United States, New York, New York."; country first, kept as written), not on the job page, whose JSON-LD has an empty address. The connector now reads both. Dry run: 141 listed, 20 of 20 sampled valid (35 requests). **Delta is seeded with `transport: {client: browser}`** on that one source. `cbre.avature.net` no longer resolves.
- **Portals on other templates** (14 of 33 checked failures: Deloitte US, Australia Post, ECB, ...) have no `article__content` fields; their place and text aren't read.
- **Portals whose search needs JavaScript** (Premium Retail's map search) list no links.
- **Places only in the advert text** (Land O'Lakes' older portal) are left invalid.
- **Terms of use and robots rules:** not checked yet.

## Done checklist

- [x] At least three sources from different employers in `seeds/avature.yaml` (61)
- [x] Recorded fixtures (Consumer Direct Care Network's six list pages and a job, BMC's split place, Land O'Lakes' older layout) and tests
- [x] A dry run that passes validation on all required fields, on the portals seeded
- [ ] Two successful *scheduled* runs visible on the dashboard
- [x] This page (coverage limits above)
