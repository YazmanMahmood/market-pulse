"""The shape every market-indicator collector returns."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class Observation:
    """One datapoint, carrying the page or endpoint it was read from.

    `label_matched` records what in the source produced the number — a table
    label for a scraped page, a JSON path for an API. It is stored so a figure
    on a chart can be traced back to the exact thing that was parsed, which is
    the only way to tell a layout change from a real market move.
    """

    indicator_key: str
    value: float
    observed_on: date
    source_url: str
    source_name: str
    label_matched: str
