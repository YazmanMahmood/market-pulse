"""URL canonicalisation and the hashes that dedupe depends on."""

from __future__ import annotations

import pytest

from app.text.normalize import (
    canonical_url,
    content_hash,
    excerpt_from,
    normalise_text,
    title_fingerprint,
    url_hash,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://www.dawn.com/news/123", "https://dawn.com/news/123"),
        ("https://DAWN.com/News/123", "https://dawn.com/News/123"),
        ("https://dawn.com/news/123/", "https://dawn.com/news/123"),
        ("https://dawn.com/news/123#comments", "https://dawn.com/news/123"),
        ("https://m.dawn.com/news/123", "https://dawn.com/news/123"),
        ("https://dawn.com//news///123", "https://dawn.com/news/123"),
        ("https://dawn.com:443/news/123", "https://dawn.com/news/123"),
    ],
)
def test_canonical_url_folds_equivalent_forms(raw, expected):
    assert canonical_url(raw) == expected


def test_tracking_parameters_are_stripped_but_real_ones_survive():
    url = "https://tribune.com.pk/story/1?utm_source=twitter&utm_campaign=x&page=2"
    assert canonical_url(url) == "https://tribune.com.pk/story/1?page=2"


def test_query_order_does_not_change_identity():
    assert url_hash("https://x.pk/a?b=1&a=2") == url_hash("https://x.pk/a?a=2&b=1")


def test_path_case_is_preserved():
    """Hosts are case-insensitive; paths are not, and may 404 if folded."""
    assert canonical_url("https://x.pk/News/Item") == "https://x.pk/News/Item"


def test_scheme_less_url_is_assumed_https():
    assert canonical_url("dawn.com/news/1") == "https://dawn.com/news/1"


def test_empty_url_is_rejected():
    with pytest.raises(ValueError):
        canonical_url("   ")


def test_content_hash_ignores_whitespace_and_case():
    assert content_hash("A" * 50, " b  c " * 20) == content_hash("a" * 50, "b c " * 20)


def test_content_hash_is_none_for_short_text():
    """A stub would collide unrelated stories and suppress real ones."""
    assert content_hash("short", "also short") is None


def test_normalise_text_folds_arabic_presentation_forms():
    """NFKC matters for Urdu: one grapheme has several Unicode spellings.

    U+FEFB is the isolated presentation form of the lam-alef ligature. A
    publisher emitting it must compare equal to one emitting the two base
    letters, or the same Urdu headline hashes two different ways.
    """
    ligature = "ﻻ"
    decomposed = "لا"
    assert normalise_text(ligature) == normalise_text(decomposed)


def test_normalise_text_strips_zero_width_and_collapses_space():
    assert normalise_text("  Hello​  World ") == "hello world"


def test_title_fingerprint_drops_punctuation_but_keeps_order():
    assert title_fingerprint("Petrol price: down 3%!") == "petrol price down 3"


def test_excerpt_trims_on_a_word_boundary():
    text = "word " * 200
    trimmed = excerpt_from(text, limit=40)
    assert trimmed is not None
    assert len(trimmed) <= 41
    assert not trimmed.rstrip("…").endswith("wo")
