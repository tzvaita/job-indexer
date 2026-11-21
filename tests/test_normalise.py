from __future__ import annotations

import pytest

from indexer.normalise import (
    canonical_url,
    guess_period,
    html_to_text,
    mentions_remote,
    unescape_html,
    unique_locations,
)
from indexer.records import SalaryPeriod


def test_html_to_text_keeps_structure() -> None:
    html = (
        "<h2>About</h2><p>We build&nbsp;things.</p>"
        "<ul><li>Python</li><li>SQL</li></ul><p>Line<br>break</p>"
    )
    assert html_to_text(html) == "About\nWe build things.\n\n• Python\n• SQL\nLine\nbreak"


def test_html_to_text_drops_scripts_and_handles_empty() -> None:
    assert html_to_text("<p>a</p><script>alert(1)</script><style>p{}</style>") == "a"
    assert html_to_text("") == ""


def test_unescape_html() -> None:
    assert unescape_html("&lt;p&gt;Hi &amp;amp; bye&lt;/p&gt;") == "<p>Hi &amp; bye</p>"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://Stripe.com/jobs/search?gh_jid=1&utm_source=x&gh_src=abc#apply",
            "https://stripe.com/jobs/search?gh_jid=1",
        ),
        ("https://example.com?b=2&a=1&fbclid=z", "https://example.com/?a=1&b=2"),
        ("https://example.com/job?source=careers", "https://example.com/job?source=careers"),
    ],
)
def test_canonical_url(url: str, expected: str) -> None:
    assert canonical_url(url) == expected


def test_mentions_remote() -> None:
    assert mentions_remote("Remote (US)") is True
    assert mentions_remote("London", "US-Remote") is True
    assert mentions_remote("London") is False
    assert mentions_remote("Remoteville") is False


def test_unique_locations() -> None:
    assert unique_locations([" London ", "london", None, "Paris,", ""]) == ["London", "Paris"]


def test_guess_period() -> None:
    assert guess_period("Hourly rate") is SalaryPeriod.HOUR
    assert guess_period("Annual base salary") is SalaryPeriod.YEAR
    assert guess_period("Base salary range") is None
    assert guess_period("hourly", "annual") is None  # conflicting: don't guess


def test_parse_salary_text() -> None:
    from decimal import Decimal

    from indexer.normalise import parse_salary_text

    s = parse_salary_text("$25 – $35 / hour", dollar_currency="USD")
    assert (s.min, s.max, s.currency, s.period) == (Decimal(25), Decimal(35), "USD", "hour")
    s = parse_salary_text("€38k - €55k per year")
    assert (s.min, s.max, s.currency, s.period) == (Decimal(38000), Decimal(55000), "EUR", "year")
    s = parse_salary_text("$22 – $28 / month")  # which dollar? unknown
    assert (s.currency, s.period) == (None, "month")
    assert parse_salary_text("CAD 70,000").min == Decimal(70000)
    competitive = parse_salary_text("Competitive")
    assert (competitive.min, competitive.raw) == (None, "Competitive")
    assert parse_salary_text("1, 2 or 3 shifts, 40 hours").min is None  # too many numbers
    assert parse_salary_text("") is None


def test_rate_key_groups_subdomains() -> None:
    from indexer.transport.http import rate_key

    assert rate_key("temenos.wd103.myworkdayjobs.com") == "myworkdayjobs.com"
    assert rate_key("3m.wd1.myworkdayjobs.com") == "myworkdayjobs.com"
    assert rate_key("ixonbv.recruitee.com") == "recruitee.com"
    assert rate_key("boards-api.greenhouse.io") == "greenhouse.io"
    assert rate_key("join.com") == "join.com"
    assert rate_key("127.0.0.1:8000") == "127.0.0.1"


def test_placeholder_text() -> None:
    from indexer.normalise import looks_like_placeholder

    assert looks_like_placeholder("Lorem ipsum dolor sit amet, consectetur adipiscing elit.")
    assert looks_like_placeholder("Vape tattooed gentrify pug, chambray tilde taiyaki.")
    assert not looks_like_placeholder("Our office has a Polaroid wall and kombucha on tap.")
    assert not looks_like_placeholder("Build payment APIs in Python and Postgres.")
