"""USD/PKR from a public exchange-rate API.

Source: https://open.er-api.com/v6/latest/USD (exchangerate-api.com's free,
key-less endpoint, updated once a day).

Why not the State Bank directly
-------------------------------
SBP publishes the authoritative number — the M2M revaluation rate — on its
daily economic-indicators page, and `sbp.py` parses it correctly. That host
sits behind a WAF that answers 403 to this application's HTTP client while
serving the same URL to curl, consistently and regardless of headers, so the
block is on the TLS fingerprint rather than on anything a request can set.
Rather than evade it, the live series comes from an API meant to be called
programmatically, and the SBP parser stays ready behind `SBP_AVAILABLE`.

This matters for attribution. The two are *different series*: SBP's M2M
revaluation rate is an official daily fixing, this is an interbank market
reference. They track closely (276.47 vs 276.55 on 2026-11-24) but are not
interchangeable, so exactly one collector owns `usd_pkr`, and the indicator
row carries the name and URL of whoever wrote it. The UI shows that source
next to the number.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime
from typing import Any

from app.ingest.collectors.base import Observation
from app.ingest.http import PoliteClient

logger = logging.getLogger(__name__)

SOURCE_URL = "https://open.er-api.com/v6/latest/USD"
SOURCE_NAME = "exchangerate-api.com (interbank reference)"

# Same sanity band as the SBP parser: a reading outside it is a broken
# response, not a currency move.
USD_PKR_PLAUSIBLE = (50.0, 2000.0)


def parse(payload: dict[str, Any]) -> list[Observation]:
    """Pull PKR out of an er-api response. Never raises."""
    if payload.get("result") != "success":
        logger.warning("exchange rate API returned result=%r", payload.get("result"))
        return []

    rates = payload.get("rates")
    if not isinstance(rates, dict):
        logger.warning("exchange rate API response had no rates object")
        return []

    raw = rates.get("PKR")
    if not isinstance(raw, int | float):
        logger.warning("exchange rate API response had no PKR rate")
        return []

    value = float(raw)
    if not USD_PKR_PLAUSIBLE[0] <= value <= USD_PKR_PLAUSIBLE[1]:
        logger.error("USD/PKR of %s is outside the plausible band; ignoring", value)
        return []

    observed_on = _observed_on(payload)
    return [
        Observation(
            indicator_key="usd_pkr",
            value=round(value, 4),
            observed_on=observed_on,
            source_url=SOURCE_URL,
            source_name=SOURCE_NAME,
            label_matched="rates.PKR",
        )
    ]


def _observed_on(payload: dict[str, Any]) -> date:
    """The day the provider last refreshed, falling back to today."""
    stamp = payload.get("time_last_update_utc")
    if isinstance(stamp, str):
        try:
            return datetime.strptime(stamp, "%a, %d %b %Y %H:%M:%S %z").date()
        except ValueError:
            logger.debug("unparseable update stamp %r", stamp)
    return datetime.now(UTC).date()


def collect(client: PoliteClient) -> list[Observation]:
    """Fetch and parse. Returns an empty list on any failure."""
    try:
        result = client.get(SOURCE_URL, accept="application/json")
    except Exception as exc:
        logger.warning("exchange rate fetch failed: %s", exc)
        return []

    if not result.ok:
        logger.warning("exchange rate API returned HTTP %s", result.status_code)
        return []

    try:
        payload = json.loads(result.text())
    except ValueError as exc:
        logger.warning("exchange rate API returned invalid JSON: %s", exc)
        return []

    observations = parse(payload)
    logger.info("fx collector produced %s observations", len(observations))
    return observations
