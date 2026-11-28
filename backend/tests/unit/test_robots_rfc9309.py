"""The robots matcher must follow RFC 9309, not `urllib.robotparser`.

These are regression tests for two concrete defects in the stdlib parser that
this module replaced. Both produced the same dangerous answer -- "allowed" for
a URL the publisher had forbidden -- so each is pinned here directly.
"""

from __future__ import annotations

import pytest

from app.ingest.robots import parse_robots

UA = "MarketPulseBot/0.1 (+http://example.test/about-bot)"

# Trimmed from the real arynews.tv robots.txt, which disallows every feed
# with a wildcard while opening the group with `Allow: /`.
ARY = """\
User-agent: *
Allow: /
Disallow: /search
Disallow: /category/off-beat/
Disallow: /*/feed/
Disallow: /*/feed$
Disallow: /feed/
Disallow: /*.amp$
"""


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        # The wildcard defect: stdlib matches `/*/feed/` literally, so it
        # never fires and the feed reads as allowed.
        ("https://arynews.tv/category/business/feed/", False),
        ("https://arynews.tv/category/business/feed", False),
        # The precedence defect: `Allow: /` appears first, and stdlib returns
        # on first match, so even this literal rule was being ignored.
        ("https://arynews.tv/feed/", False),
        ("https://arynews.tv/page.amp", False),
        ("https://arynews.tv/search", False),
        ("https://arynews.tv/category/off-beat/thing", False),
        # Still allowed: no rule is more specific than `Allow: /`.
        ("https://arynews.tv/some/article", True),
        ("https://arynews.tv/category/business/", True),
    ],
)
def test_wildcards_and_longest_match(url: str, allowed: bool) -> None:
    assert parse_robots(ARY, UA).can_fetch(url) is allowed


def test_longest_pattern_wins_over_file_order() -> None:
    """A later, more specific Allow must beat an earlier broad Disallow."""
    rules = parse_robots(
        "User-agent: *\nDisallow: /feeds/\nAllow: /feeds/business\n",
        UA,
    )
    assert rules.can_fetch("https://x.test/feeds/business") is True
    assert rules.can_fetch("https://x.test/feeds/other") is False


def test_allow_wins_an_exact_length_tie() -> None:
    rules = parse_robots("User-agent: *\nDisallow: /a\nAllow: /a\n", UA)
    assert rules.can_fetch("https://x.test/a") is True


def test_named_group_beats_wildcard_group() -> None:
    """A group naming us is the only one that applies, even if it is worse."""
    text = "User-agent: *\nDisallow:\n\nUser-agent: MarketPulseBot\nDisallow: /\n"
    assert parse_robots(text, UA).can_fetch("https://x.test/anything") is False


def test_unnamed_crawler_falls_back_to_wildcard_group() -> None:
    text = "User-agent: *\nDisallow: /private\n\nUser-agent: GPTBot\nDisallow: /\n"
    rules = parse_robots(text, UA)
    assert rules.can_fetch("https://x.test/private") is False
    assert rules.can_fetch("https://x.test/public") is True


def test_empty_disallow_forbids_nothing() -> None:
    """`Disallow:` with no value is the documented way to allow everything."""
    assert parse_robots("User-agent: *\nDisallow:\n", UA).can_fetch("https://x.test/a") is True


def test_no_rules_at_all_allows_everything() -> None:
    assert parse_robots("", UA).can_fetch("https://x.test/a") is True


def test_consecutive_user_agents_share_one_group() -> None:
    text = "User-agent: GPTBot\nUser-agent: MarketPulseBot\nDisallow: /nope\n"
    assert parse_robots(text, UA).can_fetch("https://x.test/nope") is False


def test_query_string_is_part_of_the_match() -> None:
    rules = parse_robots("User-agent: *\nDisallow: /*?q=\n", UA)
    assert rules.can_fetch("https://x.test/search?q=cement") is False
    assert rules.can_fetch("https://x.test/search") is True


def test_comments_and_blank_lines_are_ignored() -> None:
    text = "# leading comment\nUser-agent: *   # trailing\nDisallow: /x  # why\n\n"
    rules = parse_robots(text, UA)
    assert rules.can_fetch("https://x.test/x") is False
    assert rules.can_fetch("https://x.test/y") is True


def test_crawl_delay_is_read_from_the_matched_group() -> None:
    text = "User-agent: *\nCrawl-delay: 5\nDisallow:\n"
    assert parse_robots(text, UA).crawl_delay == 5.0
