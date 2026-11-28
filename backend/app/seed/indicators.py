"""Market indicator definitions.

These are the *series*, not the numbers. Every one is created with
`is_live=False` because no data provider is configured yet: the UI reports
"integration pending" rather than drawing an empty or invented chart.

`source_name` records who the real number must come from, so wiring a
provider later is a matter of filling in a fetcher, not deciding what the
series meant.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import MarketIndicator
from app.db.models.enums import IndicatorKind


@dataclass(frozen=True)
class IndicatorSpec:
    key: str
    label: str
    label_ur: str | None
    kind: IndicatorKind
    unit: str
    source_name: str
    source_url: str | None
    # Empty means every category sees it.
    category_keys: list[str] = field(default_factory=list)


INDICATORS: tuple[IndicatorSpec, ...] = (
    IndicatorSpec(
        key="usd_pkr",
        label="USD / PKR",
        label_ur="ڈالر ریٹ",
        kind=IndicatorKind.FX,
        unit="PKR",
        source_name="State Bank of Pakistan",
        source_url="https://www.sbp.org.pk/ecodata/rates/m2m/M2M-Current.asp",
    ),
    IndicatorSpec(
        key="policy_rate",
        label="SBP policy rate",
        label_ur="شرح سود",
        kind=IndicatorKind.POLICY_RATE,
        unit="%",
        source_name="State Bank of Pakistan",
        source_url="https://www.sbp.org.pk/ecodata/index2.asp",
    ),
    IndicatorSpec(
        key="cpi_yoy",
        label="Inflation (CPI, year on year)",
        label_ur="مہنگائی",
        kind=IndicatorKind.INFLATION,
        unit="%",
        source_name="Pakistan Bureau of Statistics",
        source_url="https://www.pbs.gov.pk/cpi",
    ),
    IndicatorSpec(
        key="petrol",
        label="Petrol",
        label_ur="پٹرول",
        kind=IndicatorKind.FUEL,
        unit="PKR/litre",
        source_name="OGRA notification",
        source_url="https://ogra.org.pk/",
    ),
    IndicatorSpec(
        key="diesel",
        label="High speed diesel",
        label_ur="ڈیزل",
        kind=IndicatorKind.FUEL,
        unit="PKR/litre",
        source_name="OGRA notification",
        source_url="https://ogra.org.pk/",
    ),
    IndicatorSpec(
        key="cement_bag",
        label="Cement",
        label_ur="سیمنٹ",
        kind=IndicatorKind.COMMODITY,
        unit="PKR/bag",
        source_name="Pakistan Bureau of Statistics (SPI)",
        source_url="https://www.pbs.gov.pk/spi",
        category_keys=["construction"],
    ),
    IndicatorSpec(
        key="steel_rebar",
        label="Steel bar (sariya)",
        label_ur="سریا",
        kind=IndicatorKind.COMMODITY,
        unit="PKR/tonne",
        source_name="Trade press survey",
        source_url=None,
        category_keys=["construction"],
    ),
    IndicatorSpec(
        key="wheat_flour",
        label="Wheat flour (atta)",
        label_ur="آٹا",
        kind=IndicatorKind.COMMODITY,
        unit="PKR/20kg",
        source_name="Pakistan Bureau of Statistics (SPI)",
        source_url="https://www.pbs.gov.pk/spi",
        category_keys=["food"],
    ),
    IndicatorSpec(
        key="sugar",
        label="Sugar",
        label_ur="چینی",
        kind=IndicatorKind.COMMODITY,
        unit="PKR/kg",
        source_name="Pakistan Bureau of Statistics (SPI)",
        source_url="https://www.pbs.gov.pk/spi",
        category_keys=["food"],
    ),
    IndicatorSpec(
        key="lpg",
        label="LPG",
        label_ur="ایل پی جی",
        kind=IndicatorKind.FUEL,
        unit="PKR/kg",
        source_name="OGRA notification",
        source_url="https://ogra.org.pk/",
        category_keys=["fuel", "food"],
    ),
)


def seed_indicators(db: Session) -> int:
    """Insert or update every indicator definition. Safe to run repeatedly.

    Never touches `is_live`: that flag is owned by whichever fetcher proves
    it can actually retrieve the series.
    """
    created = 0
    for spec in INDICATORS:
        indicator = db.scalar(select(MarketIndicator).where(MarketIndicator.key == spec.key))
        if indicator is None:
            indicator = MarketIndicator(key=spec.key, is_live=False)
            db.add(indicator)
            created += 1
        indicator.label = spec.label
        indicator.label_ur = spec.label_ur
        indicator.kind = spec.kind
        indicator.unit = spec.unit
        indicator.source_name = spec.source_name
        indicator.source_url = spec.source_url
        indicator.category_keys = list(spec.category_keys)
    db.flush()
    return created
