"""URL canonicalisation, text normalisation and the hashes dedupe keys on.

Two articles are the same story if they have the same canonical URL, or the
same normalised body. Both tests live here so the ingestion pipeline and any
later backfill compute identical keys.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Campaign and session parameters change per referrer while the article does
# not, so they are stripped before hashing. Anything not listed is kept: a
# query parameter we do not recognise may well select the content.
TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "utm_id",
        "utm_name",
        "utm_reader",
        "gclid",
        "fbclid",
        "dclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "ref",
        "ref_src",
        "referrer",
        "source",
        "amp",
        "__twitter_impression",
        "spm",
        "xtor",
    }
)

# Hosts differing only by these prefixes serve the same document.
_STRIPPABLE_HOST_PREFIXES = ("www.", "m.", "amp.")

_WHITESPACE_RE = re.compile(r"\s+")
_ZERO_WIDTH_RE = re.compile(r"[​-‏‪-‮﻿]")


def canonical_url(raw: str) -> str:
    """Return a stable form of `raw` for equality testing.

    Lowercases scheme and host, drops a default port, strips tracking
    parameters and any fragment, sorts the remaining query, and removes a
    trailing slash. The result is still a usable URL — it is stored and
    linked, not only hashed.
    """
    candidate = (raw or "").strip()
    if not candidate:
        raise ValueError("cannot canonicalise an empty URL")

    # A protocol-relative or scheme-less URL would otherwise parse with an
    # empty host and hash to something meaningless.
    if candidate.startswith("//"):
        candidate = f"https:{candidate}"
    elif "://" not in candidate:
        candidate = f"https://{candidate}"

    parts = urlsplit(candidate)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if not host:
        raise ValueError(f"URL has no host: {raw!r}")

    for prefix in _STRIPPABLE_HOST_PREFIXES:
        if host.startswith(prefix) and len(host) > len(prefix) + 3:
            host = host[len(prefix) :]
            break

    netloc = host
    if parts.port and parts.port not in (80, 443):
        netloc = f"{host}:{parts.port}"

    query = urlencode(
        sorted(
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key.lower() not in TRACKING_PARAMS
        )
    )

    path = re.sub(r"/{2,}", "/", parts.path) or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    # Fragment is always dropped: it never selects a different document.
    return urlunsplit((scheme, netloc, path, query, ""))


def url_hash(raw: str) -> str:
    """sha256 of the canonical URL. The primary dedupe key."""
    return hashlib.sha256(canonical_url(raw).encode("utf-8")).hexdigest()


def normalise_text(value: str | None) -> str:
    """Collapse a document to comparable text.

    NFKC folds presentation forms — which matter for Urdu, where the same
    letter has several Unicode spellings — then zero-width marks and runs of
    whitespace are removed and the result is lowercased.
    """
    if not value:
        return ""
    folded = unicodedata.normalize("NFKC", value)
    folded = _ZERO_WIDTH_RE.sub("", folded)
    return _WHITESPACE_RE.sub(" ", folded).strip().lower()


#: Every separator a CMS substitutes where a phrase list spells a space:
#: the ASCII hyphen, the six Unicode dashes, the solidus and the fraction
#: slash. Written as escapes because on the page they are indistinguishable
#: from each other.
_SEPARATORS = re.compile("[-/\u2010-\u2015\u2044]+")


def fold_separators(value: str | None) -> str:
    """`normalise_text`, with hyphens and slashes folded to spaces.

    "shutter-down strike" and "shutter down strike" are the same phrase, and
    the first is the spelling Pakistani business desks actually use. Kept
    out of `normalise_text` itself rather than folded into it: that function
    computes the content hash every article is deduplicated on, and widening
    it there would silently re-key the whole archive.
    """
    return " ".join(_SEPARATORS.sub(" ", normalise_text(value)).split())


def content_hash(*parts: str | None) -> str | None:
    """sha256 of the normalised parts. The secondary dedupe key.

    Returns None when there is too little text to be a reliable key: hashing
    a 20-character stub would collide unrelated articles and suppress real
    stories, which is worse than storing a duplicate.
    """
    joined = " ".join(normalise_text(part) for part in parts if part).strip()
    if len(joined) < 80:
        return None
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def title_fingerprint(title: str) -> str:
    """Normalised, punctuation-free title used for near-duplicate comparison.

    Wire copy runs under lightly edited headlines, so the fingerprint keeps
    word order but discards punctuation and case. Callers compare two
    fingerprints with a similarity ratio rather than for equality.
    """
    folded = normalise_text(title)
    stripped = "".join(
        char
        for char in folded
        if not unicodedata.category(char).startswith("P") and char not in "«»“”‘’"  # noqa: RUF001 - quote marks are the characters being stripped
    )
    return _WHITESPACE_RE.sub(" ", stripped).strip()


def word_count(value: str | None) -> int:
    if not value:
        return 0
    return len(normalise_text(value).split())


def excerpt_from(value: str | None, limit: int = 400) -> str | None:
    """Trim text to `limit` characters on a word boundary."""
    text = _WHITESPACE_RE.sub(" ", (value or "").strip())
    if not text:
        return None
    if len(text) <= limit:
        return text
    clipped = text[:limit].rsplit(" ", 1)[0].rstrip(",;:.—-")
    return f"{clipped}…"
