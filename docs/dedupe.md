# Deduplication

Code: `indexer/dedupe.py` (the matcher), `indexer/jobs.py` (putting postings into jobs). Dashboard: `/dashboard/duplicates`. Test: `tests/test_dedupe.py` against `tests/fixtures/dedupe/pairs.json.gz`.

## What is merged

A **posting** is one listing on one source. A **job** is one opening; search returns jobs, and a job keeps every posting's source and apply link. Two postings are the same opening when one of these holds, strongest first (CLAUDE.md section 9):

1. **Same apply URL** (tracking parameters stripped), when that URL is unique within each posting's own source. A generic "apply here" link shared by a source's jobs proves nothing (OnHires uses one for every job).
2. **Same company and requisition ID**, unique within each source, and titles that share a word (two ATSs at one company can number requisitions independently).
3. **Same company, same normalised title, an overlapping place, and description text at least 40% alike** (Jaccard of 5-word shingles), unless both carry requisition IDs from the same platform and they differ.

Never merged: two postings of one source (the platform's own ID keeps them apart), and postings that only share a title. Same title in two cities is two jobs. A chain of matches can't put two postings of one source in a job either.

**Normalising for comparison:**
- **Titles:** case and accents are folded, gender markers like "(m/w/d)" and "(all genders)" are dropped, and every script is kept (an ASCII-only fold had emptied Cyrillic titles).
- **Places:** the city part is used, site words are dropped ("New York Office" = "New York"), and country spellings are unified (USA, US, United States). Remote roles match other remote roles in the same country, or when either names none.
- **Companies:** compared by the company-name key (`indexer/normalise/company.py`).

**In the index:**
- New and changed postings are matched against their company's other postings and any posting with the same apply URL.
- A posting that stops matching (its title or text changed) splits off into its own job. The side that has the job's oldest posting keeps the job.
- A job emptied by a merge is deleted, so **its id disappears from the API**.
- Closures only refresh job fields; they don't re-match.
- `indexer reindex-jobs` re-matches everything (10,417 postings in 19 s).

## The labelled set

200 pairs of **real** postings, labelled by hand: 20 same opening, 180 different.

**How the pairs were found:**
- Companies appearing on two or more A1 platforms in the ats-scrapers employer lists were listed live (300 tried, 135 had jobs on 2+ boards).
- Pairs were taken across their boards: same title (true duplicates, or the same title elsewhere), similar title (the hard cases) and a few random pairs.
- Negatives were kept hardest first: 21 same-title, 90 similar-title, 70 other.

**How they were labelled:** from titles, places, apply links, requisition IDs and description text, not from the matcher's output.
- **Same:** the same role at the same place, listed twice. Mostly companies moving ATS that list the role on both (Kalshi, SnapMagic, Canvas Medical, Zus Health, FirstPrinciples), a company posting on two ATSs at once (Alector), and one posting on two accounts (PureGym, Drive Consulting, NextRoll by requisition).
- **Different:** a different role, a different place, or a different requisition on the same platform.
- **Unsure (left out):** 4 pairs.

**Caveats:**
- The labels are Claude's and **have not been reviewed by a person**.
- One label (FirstPrinciples) was corrected after a first pass: the two boards looked like different organisations, but other postings on both mention the same product.
- The requisition veto was added after the set showed NextRoll's per-region templates being merged.
- So the matcher has been tuned on this set. A second, independently labelled set would measure it fairly.

## Results (2026-11-21)

| | |
| --- | --- |
| Duplicates found | 16 of 20 (80%) |
| False merges | 0 of 180 |
| CI requirement | no false merges; at least 75% found |

**The 40% threshold** is the 95th percentile of description similarity between *different* roles at the same company (2,576 live pairs): company boilerplate alone rarely reaches it. 36% of such pairs exceed 15%, so the description is weak evidence on its own; the title and place carry most of the weight.

**Misses:** all four are companies that rewrote the description when they moved ATS (similarity 0.19–0.32): Kalshi ×2, Canvas Medical, SnapMagic. Missing a duplicate shows the job twice. Merging two different openings would hide one, so that is the error the rules avoid.

**Live:** with Alector, SnapMagic, Kalshi and NextRoll added on two boards each, 15 jobs merged (4 + 3 + 4 + 4), and the NextRoll pairs merged exactly by requisition.

## Known gaps

- **Rewritten migrations** are missed (see above).
- **Same-name companies** can't be told apart except by their text; the careers domain (CLAUDE.md section 9) isn't used yet.
- **Job ids** of merged-away jobs disappear; there is no redirect.
- **Job boards (group D)** will be the main source of duplicates, and their field values should lose to the employer's ATS. Primary-posting order already prefers ATS platforms, but no board connector exists yet to test it.
