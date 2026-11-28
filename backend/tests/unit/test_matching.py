"""The rules that decide what a business sees.

Every headline quoted here was taken from a real poll of the configured feeds
on 2026-11-24. The false positives in `test_geography` and `test_tagger` are
items the pipeline actually produced before the gates were added.
"""

from __future__ import annotations

import pytest

from app.catalog.loader import load_categories
from app.db.models.enums import ImpactLevel, InsightCategory
from app.matching.dedupe import extract_numbers, same_story
from app.matching.geography import classify
from app.matching.keywords import get_keyword_index
from app.matching.tagger import MIN_CATEGORY_SCORE, tag_text
from app.pipeline.insights import impact_for


class TestGeography:
    @pytest.mark.parametrize(
        ("title", "excerpt"),
        [
            ("Millions of Spaniards stage general strike", None),
            ("Sri Lankan shares fall for second session", None),
            ("Iran currency plunges after fresh US sanctions", "TEHRAN: Iran's currency"),
            ("Tallest skyscraper in Riyadh hit second time", "RIYADH: the Saudi capital"),
        ],
    )
    def test_foreign_headlines_are_rejected(self, title, excerpt):
        assert classify(title, excerpt).is_foreign

    @pytest.mark.parametrize(
        ("title", "excerpt"),
        [
            # Foreign counterparty, Pakistani story — the entity rescues it.
            ("Oman to supply petroleum products to PSO", "Pakistan State Oil said"),
            # Foreign company, Pakistani asset — the word Pakistan rescues it.
            ("Bangladesh's Osiris Group to acquire EDOTCO's Pakistan tower business", None),
            # No foreign marker at all.
            ("Govt cuts petrol price by Rs3 per litre", "OGRA notified the new rates"),
            ("Cement sales rise 12pc in October", "All Pakistan Cement Manufacturers Association"),
        ],
    )
    def test_pakistani_stories_are_kept(self, title, excerpt):
        assert not classify(title, excerpt).is_foreign

    def test_a_region_alone_is_enough_to_keep_a_story(self):
        verdict = classify("China deal signed in Gwadar", None)
        assert not verdict.is_foreign
        assert verdict.pakistan_signal == "gwadar"

    def test_foreign_markers_never_collide_with_pakistani_places(self):
        """The config validator enforces this; assert it stays enforced.

        Lahore and Hyderabad exist in several countries. Listing one as a
        foreign marker would silently delete domestic coverage.
        """
        from app.catalog.loader import load_regions

        regions = load_regions()
        local = {c.label.lower() for c in regions.cities}
        local |= {p.label.lower() for p in regions.provinces}
        assert not local & {m.lower() for m in regions.foreign_markers}


class TestTagger:
    def test_a_clear_fuel_story_is_tagged_with_its_inputs(self):
        result = tag_text(
            "Govt cuts petrol price by Rs3 per litre, keeps diesel rate unchanged",
            "OGRA notified new ex-depot prices for petroleum products.",
        )
        top = result.top_category
        assert top is not None
        assert top.category_key == "fuel"
        assert top.score > 0.9
        assert set(top.input_keys) == {"petrol", "diesel"}

    def test_one_generic_word_in_a_summary_does_not_tag_a_category(self):
        """The real false positive this floor was introduced for."""
        result = tag_text(
            "Pakistan rises 17 places in UN e-governance ranking",
            "The report praised digital infrastructure improvements.",
        )
        assert not result.is_relevant

    def test_a_single_input_word_cannot_tag_a_category(self):
        """ "Crush" is construction aggregate and a cricket result."""
        result = tag_text("Australia crush opponents in series opener", None)
        assert not result.is_relevant

    def test_two_distinct_inputs_open_the_gate_without_an_industry_word(self):
        result = tag_text("Cement and steel bar prices climb again in Lahore", None)
        assert result.is_relevant
        assert result.top_category is not None
        assert result.top_category.category_key == "construction"

    def test_cross_sector_entity_does_not_decide_a_category(self):
        """PBS publishes textile and food data alike.

        Naming it must not file a textile story under food — the bug this
        flag was added for.
        """
        result = tag_text(
            "Textile exports rise 6.35pc in July-October",
            "The Pakistan Bureau of Statistics reported on Tuesday.",
        )
        assert "food" not in {tag.category_key for tag in result.categories}

    def test_a_foreign_story_is_dropped_before_scoring(self):
        result = tag_text("Millions of Spaniards stage general strike", "housing costs cited")
        assert not result.is_relevant
        assert result.rejected_as_foreign

    def test_scores_never_exceed_one(self):
        result = tag_text(
            "Petrol diesel LPG CNG petroleum OGRA refinery fuel price notification",
            "petrol diesel lpg cng petroleum ogra refinery",
        )
        assert result.top_category is not None
        assert result.top_category.score <= 1.0

    def test_every_reported_tag_clears_the_floor(self):
        result = tag_text("Cement bag prices rise as steel bar costs climb", None)
        assert all(tag.score >= MIN_CATEGORY_SCORE for tag in result.categories)

    def test_matched_terms_are_recorded_for_every_tag(self):
        """A tag with no evidence cannot be explained in the UI."""
        result = tag_text("Govt cuts petrol price by Rs3 per litre", "OGRA notified")
        assert result.top_category is not None
        assert result.top_category.matched_terms


class TestKeywordIndex:
    def test_index_covers_the_whole_catalog(self):
        index = get_keyword_index()
        assert index.size > 100
        assert len(load_categories()) >= 1

    @pytest.mark.parametrize(
        ("text", "phrase"),
        [
            ("a thousand people", "sand"),
            ("gasoline tanks", "gas"),
            ("concrete", "crete"),
        ],
    )
    def test_terms_do_not_match_inside_longer_words(self, text, phrase):
        hits = get_keyword_index().scan(text)
        assert phrase not in hits.terms


class TestDedupe:
    def test_the_same_event_written_two_ways_is_merged(self):
        verdict = same_story(
            "Govt cuts petrol price by Rs3 per litre, keeps diesel rate unchanged",
            "Petrol price reduced by Rs3 per litre; diesel remains unchanged",
        )
        assert verdict.is_duplicate

    def test_opposite_price_moves_are_never_merged(self):
        """The case that makes fuzzy-only matching unsafe.

        These score 80.4 on token_set_ratio — above a genuine duplicate pair
        at 85 by only five points. Merging them would tell a user fuel got
        cheaper on the day it got more expensive. The figures decide.
        """
        verdict = same_story(
            "Govt cuts petrol price by Rs3 per litre, keeps diesel rate unchanged",
            "Govt raises petrol price by Rs8 per litre, diesel up Rs5",
        )
        assert not verdict.is_duplicate
        assert "different figures" in verdict.reason

    def test_thousands_separators_do_not_split_a_story(self):
        assert same_story(
            "PSX advances 1,068 points in broad-based rally",
            "PSX gains 1068 points in rally",
        ).is_duplicate

    def test_unrelated_stories_stay_apart(self):
        assert not same_story(
            "SOEs scrap LPG auctions after LHC intervention",
            "Food exports jump, imports stay flat in October",
        ).is_duplicate

    def test_years_are_not_treated_as_distinguishing_figures(self):
        assert extract_numbers("budget 2026 approved") == set()


class TestImpact:
    @pytest.mark.parametrize(
        ("score", "category", "expected"),
        [
            (0.95, InsightCategory.INDUSTRY_INTEL, ImpactLevel.HIGH),
            (0.70, InsightCategory.INDUSTRY_INTEL, ImpactLevel.MEDIUM),
            (0.30, InsightCategory.INDUSTRY_INTEL, ImpactLevel.LOW),
            # Risks and cost changes are escalated one level.
            (0.70, InsightCategory.RISK, ImpactLevel.HIGH),
            (0.55, InsightCategory.COST_CHANGE, ImpactLevel.MEDIUM),
        ],
    )
    def test_impact_levels(self, score, category, expected):
        assert impact_for(score, category) is expected


class TestRelevance:
    """Which insights reach which business.

    `Insight` is constructed directly rather than via a session: the scorer is
    pure, and keeping it that way is what makes the feed explainable.
    """

    def _insight(self, **overrides):
        from app.db.models.intelligence import Insight

        defaults = {
            "category": InsightCategory.COST_CHANGE,
            "title": "Cement prices rise",
            "summary": "...",
            "impact_level": ImpactLevel.MEDIUM,
            "source_name": "Dawn",
            "category_key": "construction",
            "region_keys": [],
            "input_keys": ["cement"],
        }
        defaults.update(overrides)
        return Insight(**defaults)

    def _profile(self, **overrides):
        from app.matching.relevance import BusinessProfile

        defaults = {
            "business_id": "b1",
            "category_key": "construction",
            "input_keys": frozenset({"cement", "steel_rebar"}),
            "region_keys": frozenset({"lahore"}),
        }
        defaults.update(overrides)
        return BusinessProfile(**defaults)

    def test_a_different_industry_never_matches(self):
        from app.matching.relevance import score

        result = score(self._profile(), self._insight(category_key="fuel"))
        assert not result.matched

    def test_an_input_the_business_tracks_raises_relevance(self):
        from app.matching.relevance import score

        with_input = score(self._profile(), self._insight(input_keys=["cement"]))
        without = score(self._profile(), self._insight(input_keys=["paint"]))
        assert with_input.matched
        assert with_input.relevance > without.relevance

    def test_a_story_about_another_city_scores_lower_than_one_at_home(self):
        from app.matching.relevance import score

        home = score(self._profile(), self._insight(region_keys=["lahore"]))
        away = score(self._profile(), self._insight(region_keys=["karachi"]))
        assert home.relevance > away.relevance

    def test_a_national_story_reaches_everyone(self):
        from app.matching.relevance import score

        assert score(self._profile(), self._insight(region_keys=[])).matched

    def test_higher_impact_outranks_lower(self):
        from app.matching.relevance import score

        high = score(self._profile(), self._insight(impact_level=ImpactLevel.CRITICAL))
        low = score(self._profile(), self._insight(impact_level=ImpactLevel.LOW))
        assert high.relevance > low.relevance

    def test_every_match_carries_its_reasons(self):
        """A feed item with no explanation cannot be debugged or trusted."""
        from app.matching.relevance import score

        result = score(self._profile(), self._insight())
        assert result.matched
        assert result.reasons
        assert all({"kind", "detail"} <= set(reason) for reason in result.reasons)

    def test_relevance_never_exceeds_one(self):
        from app.matching.relevance import score

        result = score(
            self._profile(),
            self._insight(
                input_keys=["cement", "steel_rebar"],
                region_keys=["lahore"],
                impact_level=ImpactLevel.CRITICAL,
            ),
        )
        assert result.relevance <= 1.0


class TestOpportunityRules:
    def test_repeated_subject_is_collapsed(self):
        from app.pipeline.opportunities import clean_title

        assert clean_title("Semi Trailor Semi Trailor Miscellaneous SN-4794/26") == (
            "Semi Trailor Miscellaneous"
        )

    def test_every_later_copy_is_removed_not_just_the_adjacent_one(self):
        from app.pipeline.opportunities import clean_title

        assert clean_title("Tea Material Tea Material (Milk Powder) Tea Material") == (
            "Tea Material (Milk Powder)"
        )

    def test_a_normal_title_is_left_alone(self):
        from app.pipeline.opportunities import clean_title

        title = "Supply and installation of a 30 KVA diesel generator"
        assert clean_title(title) == title

    def test_a_tender_naming_a_tracked_input_is_relevant(self):
        from app.ingest.collectors.ppra import Tender
        from app.pipeline.opportunities import assess

        tender = Tender(
            reference="TS1",
            title="Import of 5000 MT LPG Mixture on Spot Contract",
            organisation="Pakistan State Oil (PSO) PSO Karachi - Pakistan",
            sector="Fuel",
            procurement_category="Goods",
            status="Published",
            advertised_on=None,
            closing_at=None,
            detail_url="https://epms.ppra.gov.pk/x",
        )
        assessment = assess(tender)
        assert assessment is not None
        assert assessment[0] == "fuel"
        assert "lpg" in assessment[1]

    def test_the_buyer_alone_does_not_make_a_tender_relevant(self):
        """Stationery bought by the Atomic *Energy* Commission is not fuel news."""
        from app.ingest.collectors.ppra import Tender
        from app.pipeline.opportunities import assess

        tender = Tender(
            reference="TS2",
            title="Purchase of General Stationery Items",
            organisation="Pakistan Atomic Energy Commission (PAEC) Islamabad - Pakistan",
            sector="Miscellaneous",
            procurement_category="Goods",
            status="Published",
            advertised_on=None,
            closing_at=None,
            detail_url="https://epms.ppra.gov.pk/y",
        )
        assert assess(tender) is None
