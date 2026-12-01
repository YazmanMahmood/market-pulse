"""The cross-industry business-event axis.

Three kinds of assertion, and the first two matter more than the third:

* **Config integrity.** Every industry event type maps onto a taxonomy key
  that exists, every taxonomy type is reachable by at least one phrase, and
  a file that breaks either rule stops the process by name. These are the
  failures that are invisible at runtime -- a filter that silently matches
  nothing looks exactly like a market in which nothing happened.
* **Determinism.** The same headline classifies the same way every run. The
  scanner ranks over a dict and a set, so without an explicit final
  tie-break the answer would wander between processes.
* **Judgement on real headlines.** A small set of Pakistani business
  headlines with the verdict each should get. These are a floor, not an
  evaluation: they pin the behaviours that were fixed by running the
  classifier rather than by reading it.
"""

from __future__ import annotations

import pytest

from app.catalog.events import (
    CatalogError,
    EventTaxonomy,
    event_type_keys,
    event_type_label,
    get_event_type,
    load_event_taxonomy,
)
from app.catalog.loader import load_categories
from app.matching import business_events

# ---------------------------------------------------------------------------
# Config integrity
# ---------------------------------------------------------------------------


def test_every_industry_event_type_maps_onto_the_taxonomy() -> None:
    """The two axes cannot drift apart.

    An industry event type with no `taxonomy:` would classify under its
    industry and then vanish from every cross-industry filter -- a hole no
    single file is wrong enough to show on its own, which is why the check
    lives in the loader and is asserted here.
    """
    known = event_type_keys()
    for category in load_categories():
        for event_type in category.event_types:
            assert event_type.taxonomy is not None, (
                f"{category.key}.{event_type.key} declares no taxonomy key"
            )
            assert event_type.taxonomy in known, (
                f"{category.key}.{event_type.key} -> unknown '{event_type.taxonomy}'"
            )


def test_an_unmapped_industry_event_type_is_refused_by_name() -> None:
    taxonomy = load_event_taxonomy()
    assert taxonomy.version >= 1
    with pytest.raises(CatalogError, match="unknown business event type"):
        get_event_type("not_a_real_event")


def test_every_taxonomy_type_can_be_reached() -> None:
    """A type with no phrases is an always-empty filter, which reads to a
    user as 'this never happens' rather than as 'we cannot see it'."""
    for event_type in load_event_taxonomy().types:
        assert event_type.all_phrases, f"{event_type.key} has no phrases"


def test_every_type_belongs_to_a_declared_group() -> None:
    groups = {group.key for group in load_event_taxonomy().groups}
    for event_type in load_event_taxonomy().types:
        assert event_type.group in groups


def test_a_type_without_phrases_is_rejected_at_validation() -> None:
    with pytest.raises(ValueError, match="can never be detected"):
        EventTaxonomy.model_validate(
            {
                "version": 1,
                "groups": [{"key": "pricing", "label": "Pricing"}],
                "types": [
                    {
                        "key": "ghost",
                        "label": "Ghost",
                        "group": "pricing",
                        "description": "A type nothing will ever match, which is the bug.",
                    }
                ],
            }
        )


def test_a_type_in_an_undeclared_group_is_rejected() -> None:
    with pytest.raises(ValueError, match="undeclared group"):
        EventTaxonomy.model_validate(
            {
                "version": 1,
                "groups": [{"key": "pricing", "label": "Pricing"}],
                "types": [
                    {
                        "key": "orphan",
                        "label": "Orphan",
                        "group": "nowhere",
                        "description": "Declares a group that the file does not define.",
                        "phrases_en": ["orphan"],
                    }
                ],
            }
        )


def test_label_lookup_never_raises_on_an_unknown_key() -> None:
    """A stored row may carry a key from an edited taxonomy. A feed that
    500s because a label is missing is worse than one showing the raw key."""
    assert event_type_label("supply_shortage") == "Shortage or supply constraint"
    assert event_type_label("retired_key_from_v1") == "retired_key_from_v1"
    assert event_type_label(None) is None


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("headline", "expected"),
    [
        # Each of these failed on the first run of the classifier and the
        # phrase list was corrected. They are here so it cannot regress.
        ("OGRA notifies new petrol and diesel prices for next fortnight", "energy_cost_change"),
        ("NHA awards contract for Karachi-Hyderabad motorway section", "tender_or_contract"),
        ("Traders announce shutter-down strike against new sales tax", "industrial_action"),
        # Twelve taxonomy types are named by no industry file at all; these
        # exist only because the phrase scanner reaches them.
        ("Lucky Cement posts profit after tax of Rs12bn for the quarter", "company_results"),
        ("Engro acquires majority stake in rival fertiliser plant", "ownership_change"),
        ("Punjab Food Authority orders recall of adulterated milk brand", "quality_or_recall"),
        # The ordinary cases.
        ("SBP keeps policy rate unchanged at 11pc", "financing_cost_change"),
        ("FBR issues SRO raising regulatory duty on imported steel", "tax_or_duty_change"),
        ("Flood damages cotton crop in Sindh", "weather_or_disaster"),
        ("Sui gas supply to industry suspended for three days", "utility_interruption"),
    ],
)
def test_headlines_classify_as_expected(headline: str, expected: str) -> None:
    verdict = business_events.classify_text(headline, None)
    assert verdict is not None, f"no verdict for {headline!r}"
    assert verdict.key == expected
    # The evidence is the point: a verdict with no phrase behind it could not
    # be checked by the reader the product promises can check it.
    assert verdict.matched_phrases


def test_a_headline_with_no_event_vocabulary_gets_no_verdict() -> None:
    """None, not a catch-all. A bucket for everything unclassified would be
    the largest one within a week and would read as a classification."""
    assert business_events.classify_text("Karachi weather update for Tuesday", None) is None


def test_classification_is_deterministic() -> None:
    headline = "Traders announce shutter-down strike against new sales tax"
    first = business_events.classify_text(headline, None)
    assert first is not None
    for _ in range(25):
        again = business_events.classify_text(headline, None)
        assert again is not None
        assert again.key == first.key
        assert again.matched_phrases == first.matched_phrases


def test_the_headline_outweighs_the_summary() -> None:
    """A publisher puts the event in the headline and the context below, so
    a type named only in passing must not beat the one being reported."""
    verdict = business_events.classify_text(
        "Cement mills shut down as gas supply cut",
        "Dealers said retail prices may rise if the closure continues past the week.",
    )
    assert verdict is not None
    assert verdict.key in {"facility_shutdown", "utility_interruption"}


def test_a_hyphenated_spelling_matches_the_spaced_phrase() -> None:
    """'shutter-down' is the spelling Pakistani business desks use, and the
    taxonomy spells it with a space. Found by running it, not by reading."""
    verdict = business_events.classify_text("Shutter-down strike called in Lahore", None)
    assert verdict is not None
    assert verdict.key == "industrial_action"
    assert "shutter down" in verdict.matched_phrases


# ---------------------------------------------------------------------------
# The industry mapping takes precedence
# ---------------------------------------------------------------------------


def test_the_industry_mapping_decides_when_it_fires() -> None:
    """Route 1 beats route 2, and says which route it was.

    The mapping was written by hand against the industry's own vocabulary,
    so where it applies it is the better answer -- and `via` records which
    one answered, so a later accuracy review can tell them apart.
    """
    verdict = business_events.classify(
        "Cement bag price rises by Rs30 in Punjab",
        None,
        category_key="construction",
        event_type_key="input_price_change",
    )
    assert verdict is not None
    assert verdict.key == "input_price_change"
    assert verdict.via == "industry_map"


def test_the_same_concept_under_two_industries_lands_on_one_key() -> None:
    """The whole purpose of the axis. `fuel_price_change` under transport and
    `energy_tariff` under manufacturing are one thing to a reader filtering
    for energy costs."""
    transport = business_events.map_industry_event("transport", "fuel_price_change")
    manufacturing = business_events.map_industry_event("manufacturing", "energy_tariff")
    assert transport == manufacturing == "energy_cost_change"


def test_an_industry_with_no_event_type_falls_through_to_the_phrases() -> None:
    """The case the file header calls common: an article matched an industry
    but none of its event vocabulary."""
    verdict = business_events.classify(
        "Attock Refinery and PSO sign supply agreement for the next year",
        None,
        category_key="fuel",
        event_type_key=None,
    )
    assert verdict is not None
    assert verdict.key == "partnership_or_jv"
    assert verdict.via == "phrases"
