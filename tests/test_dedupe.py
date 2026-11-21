"""The matcher against the labelled set of real pairs (build step 6's done-when).

tests/fixtures/dedupe/pairs.json.gz: 200 pairs of live postings from companies listed
on two or more boards (2026-11-21), labelled same or different opening. See
docs/dedupe.md for how they were found and labelled.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from indexer import dedupe

FIXTURE = Path(__file__).parent / "fixtures" / "dedupe" / "pairs.json.gz"
# Merging two different openings hides a job, so none may be merged. Missing a
# duplicate only shows a job twice; most of the misses are companies that rewrote the
# description when they moved ATS.
MIN_RECALL = 0.75


def load_pairs() -> list[dict]:
    with gzip.open(FIXTURE, "rt", encoding="utf-8") as f:
        return json.load(f)["pairs"]


def candidate(side: dict, key: str) -> dedupe.Candidate:
    return dedupe.Candidate.build(
        key,
        side["board"],
        platform=side["board"].split(":")[0],
        company=side["company"],
        title=side["title"],
        locations=[side["location"], *side["locations"]],
        apply_url=side["apply_url"],
        requisition_id=side["requisition_id"],
        description_text=side["description_text"],
        apply_url_unique=side["apply_url_unique"],
        requisition_unique=side["requisition_unique"],
    )


def test_labelled_pairs() -> None:
    pairs = load_pairs()
    assert 100 <= len(pairs) <= 200
    false_merges, misses, found = [], [], 0
    for pair in pairs:
        rule = dedupe.match(candidate(pair["a"], "a"), candidate(pair["b"], "b"))
        if pair["same"] and rule:
            found += 1
        elif pair["same"]:
            misses.append(f"{pair['id']} {pair['a']['title']!r} ({pair['note']})")
        elif rule:
            false_merges.append(
                f"{pair['id']} by {rule}: {pair['a']['title']!r} / {pair['b']['title']!r}"
            )
    positives = sum(p["same"] for p in pairs)
    recall = found / positives
    print(f"\ndedupe: {found}/{positives} duplicates found, {len(false_merges)} false merges")
    for miss in misses:
        print("  missed", miss)
    assert false_merges == []
    assert recall >= MIN_RECALL, misses


def test_title_key() -> None:
    assert dedupe.title_key("Software Engineer (m/w/d)") == "software engineer"
    assert dedupe.title_key("Software Engineer (all genders)") == "software engineer"
    assert dedupe.title_key("Senior Software Engineer (f/m/x)") == "senior software engineer"
    assert dedupe.title_key("Головний бухгалтер") == "головнии бухгалтер"  # not emptied
    assert dedupe.title_key("Головний бухгалтер") != dedupe.title_key("Відеомонтажер")


@pytest.mark.parametrize(
    ("a", "b", "overlap"),
    [
        (["New York Office"], ["New York, New York, United States"], True),
        (["San Francisco Office"], ["San Francisco, California, United States"], True),
        (["Fully Remote"], ["San Francisco, CA / Remote"], True),
        (["Ontario, Canada - Remote"], ["Canada - Remote"], True),
        (["Remote, USA"], ["Remote - United States"], True),
        (["Remote, USA"], ["Remote (Canada)"], False),
        (["Berlin"], ["Lisbon"], False),
        (["Wohlen, Aargau, Schweiz"], ["Pfäffikon, Schwyz, Schweiz"], False),
    ],
)
def test_places(a: list[str], b: list[str], overlap: bool) -> None:
    assert dedupe.places_overlap(dedupe.location_keys(a), dedupe.location_keys(b)) is overlap


def test_cluster_chains_and_respects_sources() -> None:
    text = "build reliable payment systems for millions of merchants across europe " * 3

    def c(key, source, title, place, url=None):
        return dedupe.Candidate.build(
            key, source, company="Acme", title=title, locations=[place], apply_url=url,
            requisition_id=None, description_text=text,
        )  # fmt: skip

    groups = dedupe.cluster(
        [
            c(1, "gh", "Backend Engineer", "Berlin", "https://acme.example/apply/1"),
            c(2, "lever", "Backend Engineer", "Berlin"),  # content match with 1
            c(3, "ashby", "Platform Lead", "Paris", "https://acme.example/apply/1"),  # URL
            c(4, "gh", "Backend Engineer", "Berlin"),  # same source as 1: never merged
        ]
    )
    assert sorted(sorted(c.key for c in g) for g in groups) == [[1, 2, 3], [4]]
