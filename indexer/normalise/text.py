"""HTML to plain text."""

from __future__ import annotations

import html
import re

from parsel import Selector

_BLOCK_END = re.compile(
    r"</\s*(p|div|ul|ol|h[1-6]|tr|table|section|article|blockquote|pre)\s*>|<\s*br\s*/?\s*>",
    re.IGNORECASE,
)
_LIST_ITEM = re.compile(r"<\s*li(\s[^>]*)?>", re.IGNORECASE)
_SPACES = re.compile(r"[ \t\r\f\v ]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")


def unescape_html(value: str) -> str:
    """Undo entity-escaping of an HTML document (some APIs return `&lt;p&gt;...`)."""
    return html.unescape(value).strip()


def html_to_text(markup: str) -> str:
    """Readable plain text: block elements become line breaks, list items get bullets."""
    if not markup or not markup.strip():
        return ""
    marked = _LIST_ITEM.sub("\n• ", markup)
    marked = _BLOCK_END.sub("\n", marked)
    selector = Selector(text=f"<div>{marked}</div>")
    parts = selector.xpath("//text()[not(ancestor::script) and not(ancestor::style)]").getall()
    text = "".join(parts)
    lines = (_SPACES.sub(" ", line).strip() for line in text.split("\n"))
    text = "\n".join(lines)
    return _BLANK_LINES.sub("\n\n", text).strip()


# Words from "lorem ipsum" and "hipster ipsum" filler. Real descriptions don't use three
# of them; demo postings (Pinpoint's sample jobs on unused accounts) do.
_FILLER = re.compile(
    r"\b(lorem|ipsum|dolor sit|consectetur|adipiscing|gentrify|chambray|letterpress|"
    r"snackwave|jianbing|affogato|mlkshk|taiyaki|marfa|kombucha|cronut|tote bag|"
    r"keytar|schlitz|polaroid|normcore|meggings|banh mi|scenester)\b",
    re.IGNORECASE,
)


def looks_like_placeholder(text: str) -> bool:
    """True for filler text (lorem or hipster ipsum) standing in for a description."""
    return len({m.group(0).lower() for m in _FILLER.finditer(text or "")}) >= 3
