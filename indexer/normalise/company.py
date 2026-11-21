"""Company names: one normalised key per employer (CLAUDE.md section 9).

"Stripe, Inc." and "stripe" share a key; legal suffixes, case, accents and punctuation
are ignored. Using the careers domain as a stronger key comes with deduplication.
"""

from __future__ import annotations

import re
import unicodedata

# Legal-form words dropped from the end of a name, repeatedly ("Foo Holdings Ltd").
_SUFFIXES = {
    "inc", "incorporated", "llc", "ltd", "limited", "plc", "corp", "corporation", "co",
    "company", "gmbh", "ag", "sa", "sas", "srl", "bv", "nv", "pty", "oy", "ab", "as",
    "kg", "spa", "lp", "llp",
}  # fmt: skip
_NON_WORD = re.compile(r"[^a-z0-9]+")
_INITIAL_DOT = re.compile(r"\b([a-z])\.")  # "s.a." -> "sa", but "booking.com" stays


def company_key(name: str) -> str:
    """Normalised key for a company name. Never empty for a non-blank name."""
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    folded = folded.replace("&", " and ")
    folded = _INITIAL_DOT.sub(r"\1", folded)
    words = _NON_WORD.sub(" ", folded).split()
    while len(words) > 1 and words[-1] in _SUFFIXES:
        words.pop()
    key = " ".join(words)
    return key or name.strip().lower()
