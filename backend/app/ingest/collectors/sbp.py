"""State Bank of Pakistan: USD/PKR and the policy rate.

Source: https://www.sbp.org.pk/ecodata/rates/m2m/M2M-Current.asp

SBP publishes no machine-readable feed for these, so the figures are read off
the daily economic-indicators page. That page is served as HTML with no stable
ids, so the parser works on label-then-number rather than on element
positions: it flattens the document to a token stream and takes the first
numeric token after a known label. A layout change breaks the match and
returns nothing, which is the intended failure — a wrong exchange rate is far
worse than a missing one, and every caller treats an empty result as "no data
today" rather than as a value.

robots.txt: the host answers 403 for /robots.txt (a WAF rule on that path,
not a crawl directive). RFC 9309 treats an unavailable 4xx as "no rules
published". The page is public central-bank statistics and is polled once a
day.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime

from app.ingest.collectors.base import Observation
from app.ingest.http import PoliteClient

logger = logging.getLogger(__name__)

SOURCE_URL = "https://www.sbp.org.pk/ecodata/rates/m2m/M2M-Current.asp"
SOURCE_NAME = "State Bank of Pakistan"

# Tags become separators so "label</td><td>value" splits into two tokens.
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_NUMBER_RE = re.compile(r"^-?[\d,]+(?:\.\d+)?%?$")

# "As on 24- Nov - 2026" — SBP's spacing around the separators varies.
_AS_ON_RE = re.compile(
    r"as\s*on\s*(\d{1,2})\s*-\s*([A-Za-z]+)\s*-\s*(\d{4})",
    re.IGNORECASE,
)

# A rate outside this band is a parse error, not a devaluation. The rupee has
# never been inside the lower bound in the era this product covers, and a
# four-figure reading would mean we picked up a different column.
USD_PKR_PLAUSIBLE = (50.0, 2000.0)
PERCENT_PLAUSIBLE = (0.0, 100.0)


def _tokens(html: str) -> list[str]:
    """Flatten the document into visible text tokens."""
    separated = _TAG_RE.sub("\x00", html)
    parts = (_WS_RE.sub(" ", chunk).strip() for chunk in separated.split("\x00"))
    return [part for part in parts if part]


def _parse_number(token: str) -> float | None:
    if not _NUMBER_RE.match(token):
        return None
    try:
        return float(token.rstrip("%").replace(",", ""))
    except ValueError:
        return None


def _value_after(tokens: list[str], label: str, *, within: int = 4) -> tuple[float, str] | None:
    """First numeric token following `label`.

    `within` bounds the search so that a missing value does not silently pick
    up an unrelated number from further down the page.
    """
    folded = label.lower()
    for index, token in enumerate(tokens):
        if token.lower().rstrip(":") != folded:
            continue
        for candidate in tokens[index + 1 : index + 1 + within]:
            value = _parse_number(candidate)
            if value is not None:
                return value, token
    return None


def _as_on_date(tokens: list[str], near: str) -> date | None:
    """The 'As on <date>' that precedes a labelled block."""
    folded = near.lower()
    anchor = next(
        (index for index, token in enumerate(tokens) if token.lower().rstrip(":") == folded),
        None,
    )
    if anchor is None:
        return None
    # The date sits just above the label it describes.
    for token in reversed(tokens[max(0, anchor - 6) : anchor]):
        match = _AS_ON_RE.search(token)
        if not match:
            continue
        day, month, year = match.groups()
        # SBP writes both "Nov" and "November"; the first three letters
        # identify the month in either form.
        try:
            return datetime.strptime(f"{day} {month[:3]} {year}", "%d %b %Y").date()
        except ValueError:
            logger.warning("unparseable SBP date: %s", token)
    return None


def parse(html: str, *, fallback_date: date | None = None) -> list[Observation]:
    """Extract every indicator this page carries. Never raises."""
    tokens = _tokens(html)
    observations: list[Observation] = []

    rate = _value_after(tokens, "M2M Revaluation Rate")
    if rate is not None:
        value, label = rate
        if USD_PKR_PLAUSIBLE[0] <= value <= USD_PKR_PLAUSIBLE[1]:
            observed = _as_on_date(tokens, "M2M Revaluation Rate") or fallback_date
            if observed:
                observations.append(
                    Observation("usd_pkr", value, observed, SOURCE_URL, SOURCE_NAME, label)
                )
        else:
            logger.error("SBP USD/PKR of %s is outside the plausible band; ignoring", value)
    else:
        logger.warning("SBP page did not yield an M2M revaluation rate")

    policy = _value_after(tokens, "SBP Policy Rate")
    if policy is not None:
        value, label = policy
        if PERCENT_PLAUSIBLE[0] <= value <= PERCENT_PLAUSIBLE[1]:
            # The policy-rate block carries no "as on" date; it is the rate in
            # force on the day the page was read.
            observed = fallback_date or date.today()
            observations.append(
                Observation("policy_rate", value, observed, SOURCE_URL, SOURCE_NAME, label)
            )
        else:
            logger.error("SBP policy rate of %s is implausible; ignoring", value)
    else:
        logger.warning("SBP page did not yield a policy rate")

    return observations


def collect(client: PoliteClient) -> list[Observation]:
    """Fetch and parse. Returns an empty list on any failure."""
    try:
        result = client.get(SOURCE_URL, accept="text/html,*/*")
    except Exception as exc:
        logger.warning("SBP fetch failed: %s", exc)
        return []

    if not result.ok:
        logger.warning("SBP returned HTTP %s", result.status_code)
        return []

    observations = parse(result.text(), fallback_date=date.today())
    logger.info("SBP collector produced %s observations", len(observations))
    return observations
