"""Deduplication: is this the same opening as that? (CLAUDE.md section 9)

Signals, strongest first:
1. Same application URL (tracking parameters already stripped), when that URL is
   unique within each posting's own source. A generic "apply here" link shared by a
   source's jobs says nothing.
2. Same company and same requisition ID, unique within each source, and titles that
   share at least one word (two ATSs at one company can number requisitions apart).
3. Same company, same normalised title, an overlapping location, and description text
   at least DESCRIPTION_SIMILARITY alike, unless both carry requisition IDs from the
   same platform and they differ: one numbering scheme, two openings (NextRoll posts
   one template per region on two Greenhouse boards).

Never merged: two postings of one source (the platform's own ID keeps them apart),
and postings that only share a title. Same title in two cities is two jobs.

Everything here is pure: the pipeline (jobs.py) and the labelled test set
(tests/test_dedupe.py) use the same functions.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from indexer.normalise import company_key

# Jaccard of 5-word shingles. 0.4 is the 95th percentile of the similarity between
# *different* roles at the same company (2,576 live pairs, 2026-11-21): shared company
# boilerplate alone rarely gets there. See docs/dedupe.md.
DESCRIPTION_SIMILARITY = 0.4
SHINGLE_WORDS = 5

# Gender and diversity markers that some countries require in titles: "(m/w/d)",
# "(f/m/x)", "(all genders)". They don't distinguish openings.
_GENDER = re.compile(
    r"\(\s*(?:[mwfdx]\s*/\s*){1,3}[mwfdx]\s*\)|\(\s*all\s+genders?\s*\)|\(\s*w\s*/\s*m\s*/\s*d\s*\)",
    re.IGNORECASE,
)
_NON_WORD = re.compile(r"[^\w]+")
_STOP = {"and", "the", "of", "for", "in", "at", "to", "a", "an", "with", "m", "w", "d", "f", "x"}


def _fold(text: str) -> str:
    """Lower case, accents dropped, punctuation to spaces. Letters of every script stay
    (an ASCII-only fold would turn Cyrillic or Chinese titles into empty strings)."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    bare = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(_NON_WORD.sub(" ", bare).replace("_", " ").split())


def title_key(title: str) -> str:
    return _fold(_GENDER.sub(" ", title))


# Words that name a site rather than a place: "New York Office", "Berlin HQ".
_SITE_WORDS = {"office", "hq", "headquarters", "campus", "hub", "site"}
_REMOTE_WORDS = {"remote", "fully", "anywhere", "work", "from", "home", "wfh", "virtual"}
# Spellings of one country seen in postings.
_COUNTRY = {
    "usa": "united states",
    "us": "united states",
    "u s": "united states",
    "united states of america": "united states",
    "uk": "united kingdom",
    "great britain": "united kingdom",
    "deutschland": "germany",
}  # fmt: skip  (full names only: "CA" could be Canada or California)


def _place(text: str) -> str:
    words = [w for w in _fold(text).split() if w not in _SITE_WORDS]
    joined = " ".join(words)
    return _COUNTRY.get(joined, joined)


def location_keys(locations: Iterable[str]) -> frozenset[str]:
    """Comparable places: the city part of each location ("Berlin, Germany" → "berlin",
    "New York Office" → "new york"), and for remote roles "remote:" plus each country
    or region named ("Remote (Canada)" → "remote:ca"; plain "Remote" → "remote:")."""
    keys = set()
    for location in locations:
        if not (location or "").strip():
            continue
        folded = _fold(location)
        if set(folded.split()) & {"remote", "anywhere", "wfh", "virtual"}:
            parts = re.split(r"[,()/|\-]+", location)
            regions = {_place(p) for p in parts} - {""}
            regions = {r for r in regions if not set(r.split()) <= _REMOTE_WORDS}
            keys |= {f"remote:{r}" for r in regions} or {"remote:"}
            # "San Francisco, CA / Remote" is also a place
            first = _place(parts[0])
            if first and not set(first.split()) <= _REMOTE_WORDS:
                keys.add(first)
            continue
        city = _place(location.split(",")[0]) or _place(location)
        if city:
            keys.add(city)
    return frozenset(keys)


def places_overlap(a: frozenset[str], b: frozenset[str]) -> bool:
    """Same place, or both remote with a shared country (or no country on one side)."""
    if a & b:
        return True
    ra = {k[7:] for k in a if k.startswith("remote:")}
    rb = {k[7:] for k in b if k.startswith("remote:")}
    if not ra or not rb:
        return False
    return "" in ra or "" in rb or bool(ra & rb)


def shingles(text: str) -> frozenset[int]:
    words = _fold(text).split()
    if len(words) < SHINGLE_WORDS:
        return frozenset({_hash(" ".join(words))}) if words else frozenset()
    return frozenset(
        _hash(" ".join(words[i : i + SHINGLE_WORDS])) for i in range(len(words) - SHINGLE_WORDS + 1)
    )


def _hash(value: str) -> int:
    return int.from_bytes(hashlib.blake2b(value.encode(), digest_size=8).digest(), "big")


def similarity(a: frozenset[int], b: frozenset[int]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass(frozen=True)
class Candidate:
    """What the matcher knows about one posting."""

    key: object  # posting id, or a label in tests
    source: object  # source id: postings of one source are never merged
    platform: str | None  # requisition IDs only conflict within one platform
    company: str  # company_key
    title: str  # title_key
    locations: frozenset[str]
    apply_url: str | None  # None when the URL isn't unique within its source
    requisition: str | None  # None when the ID isn't unique within its source
    requisition_raw: str | None  # as given; for telling openings apart, not merging
    text: frozenset[int] = field(default_factory=frozenset, repr=False)

    @classmethod
    def build(
        cls,
        key: object,
        source: object,
        *,
        platform: str | None = None,
        company: str,
        title: str,
        locations: Iterable[str],
        apply_url: str | None,
        requisition_id: str | None,
        description_text: str,
        apply_url_unique: bool = True,
        requisition_unique: bool = True,
    ) -> Candidate:
        return cls(
            key=key,
            source=source,
            platform=platform,
            company=company_key(company),
            title=title_key(title),
            locations=location_keys(locations),
            apply_url=(apply_url or None) if apply_url_unique else None,
            requisition=(_fold(requisition_id) or None)
            if requisition_id and requisition_unique
            else None,
            requisition_raw=_fold(requisition_id or "") or None,
            text=shingles(description_text),
        )


def match(a: Candidate, b: Candidate) -> str | None:
    """The rule that makes a and b the same opening, or None."""
    if a.source == b.source:
        return None
    if a.apply_url and a.apply_url == b.apply_url:
        return "apply_url"
    if a.company != b.company:
        return None
    if a.requisition and a.requisition == b.requisition and _share_a_word(a.title, b.title):
        return "requisition"
    if (
        a.platform
        and a.platform == b.platform
        and a.requisition_raw
        and b.requisition_raw
        and a.requisition_raw != b.requisition_raw
    ):
        return None  # one numbering scheme, two requisitions: two openings
    if (
        a.title
        and a.title == b.title
        and places_overlap(a.locations, b.locations)
        and similarity(a.text, b.text) >= DESCRIPTION_SIMILARITY
    ):
        return "content"
    return None


def _share_a_word(a: str, b: str) -> bool:
    return bool((set(a.split()) - _STOP) & (set(b.split()) - _STOP))


def cluster(candidates: list[Candidate]) -> list[list[Candidate]]:
    """Group candidates into openings (union of every matching pair).

    Pairs are only compared inside blocks that can match (same apply URL; same company
    and requisition; same company, title and place), so this stays near-linear.
    """
    parent = list(range(len(candidates)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    blocks: dict[tuple, list[int]] = {}
    for i, c in enumerate(candidates):
        if c.apply_url:
            blocks.setdefault(("u", c.apply_url), []).append(i)
        if c.requisition:
            blocks.setdefault(("r", c.company, c.requisition), []).append(i)
        places = {"remote" if p.startswith("remote:") else p for p in c.locations}
        for place in places if c.title else ():  # rule 3 needs a shared place
            blocks.setdefault(("t", c.company, c.title, place), []).append(i)
    # Sources already in each group: a chain of matches (A~B, B~C) must not put two
    # postings of one source together.
    sources = {i: {c.source} for i, c in enumerate(candidates)}
    for members in blocks.values():
        for x in range(len(members)):
            for y in range(x + 1, len(members)):
                ri, rj = find(members[x]), find(members[y])
                if ri == rj or sources[ri] & sources[rj]:
                    continue
                if match(candidates[members[x]], candidates[members[y]]):
                    parent[ri] = rj
                    sources[rj] |= sources.pop(ri)
    groups: dict[int, list[Candidate]] = {}
    for i, c in enumerate(candidates):
        groups.setdefault(find(i), []).append(c)
    return list(groups.values())
