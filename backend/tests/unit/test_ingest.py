"""Feed parsing and the publisher-policy rules."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.catalog.sources import (
    ResolvedSource,
    SourceDefaults,
    SourceEntry,
    SourceRegistry,
    load_sources,
)
from app.ingest.rss import parse_feed

RSS_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Test feed</title>
{items}
</channel></rss>
"""


def _feed(*items: str) -> bytes:
    return RSS_TEMPLATE.format(items="\n".join(items)).encode("utf-8")


def _item(title: str, link: str, description: str = "", pub: str = "") -> str:
    date = f"<pubDate>{pub}</pubDate>" if pub else ""
    return (
        f"<item><title><![CDATA[{title}]]></title><link>{link}</link>"
        f"<description><![CDATA[{description}]]></description>{date}</item>"
    )


class TestFeedParsing:
    def test_items_are_extracted(self):
        feed = parse_feed(
            _feed(
                _item(
                    "Cement prices rise",
                    "https://x.pk/1",
                    "A much longer summary of the story that is comfortably over the minimum "
                    "length so that it survives the stub filter.",
                    "Tue, 24 Nov 2026 09:00:00 GMT",
                )
            )
        )
        assert len(feed) == 1
        item = feed.items[0]
        assert item.title == "Cement prices rise"
        assert item.summary is not None
        assert item.published_at is not None
        assert item.published_at.tzinfo is not None

    def test_html_is_stripped_from_the_summary(self):
        feed = parse_feed(
            _feed(
                _item(
                    "Story",
                    "https://x.pk/1",
                    "<p>Real <b>text</b> here that is long enough to pass the minimum "
                    "length filter applied to summaries.</p>",
                )
            )
        )
        summary = feed.items[0].summary or ""
        assert "<" not in summary
        assert "Real text here" in summary

    def test_a_summary_that_is_only_a_link_is_dropped(self):
        """Dawn syndicates the canonical URL as the description."""
        feed = parse_feed(
            _feed(_item("Plan to split Sui gas firms", "https://x.pk/1", "https://x.pk/other"))
        )
        assert feed.items[0].summary is None

    def test_a_headline_repeated_as_the_summary_is_dropped(self):
        feed = parse_feed(
            _feed(_item("Exactly the same text", "https://x.pk/1", "Exactly the same text"))
        )
        assert feed.items[0].summary is None

    def test_a_headline_prefixing_the_summary_is_stripped(self):
        """The News emits headline+standfirst with no separator."""
        feed = parse_feed(
            _feed(
                _item(
                    "EU imposes hard import quotas",
                    "https://x.pk/1",
                    "EU imposes hard import quotasThe European Union will impose quotas "
                    "on hybrid vehicles starting December, capping shipments.",
                )
            )
        )
        summary = feed.items[0].summary or ""
        assert summary.startswith("The European Union")

    def test_items_without_a_link_are_skipped(self):
        feed = parse_feed(_feed("<item><title>No link</title></item>"))
        assert len(feed) == 0

    def test_a_future_publication_date_is_ignored(self):
        feed = parse_feed(
            _feed(_item("Story", "https://x.pk/1", "", "Tue, 24 Nov 2099 09:00:00 GMT"))
        )
        assert feed.items[0].published_at is None

    def test_malformed_input_does_not_raise(self):
        feed = parse_feed(b"<<<not xml at all")
        assert len(feed) == 0
        assert feed.bozo_reason is not None


class TestSourceRegistry:
    def test_the_shipped_registry_loads(self):
        sources = load_sources()
        assert sources
        assert all(source.feed_url.startswith("https://") for source in sources)

    def test_no_shipped_source_stores_full_text(self):
        """No publisher has granted permission, so none may store bodies."""
        assert all(not source.store_full_text for source in load_sources())

    def test_rss_only_policy_forbids_storing_full_text(self):
        with pytest.raises(ValidationError, match="store_full_text"):
            SourceRegistry(
                version=1,
                defaults=SourceDefaults(),
                sources=[
                    SourceEntry(
                        key="src_a",
                        name="Source A",
                        domain="x.pk",
                        feed_url="https://x.pk/feed",
                        publisher_policy="rss_only",
                        tier="national",
                        store_full_text=True,
                    )
                ],
            )

    def test_feed_host_must_match_the_declared_domain(self):
        """robots.txt and the rate limiter key on the domain field."""
        with pytest.raises(ValidationError, match="does not match domain"):
            SourceEntry(
                key="src_a",
                name="Source A",
                domain="x.pk",
                feed_url="https://other.pk/feed",
                tier="national",
            )

    def test_http_feeds_are_rejected(self):
        with pytest.raises(ValidationError, match="https"):
            SourceEntry(key="src_a", name="Source A", domain="x.pk", feed_url="http://x.pk/feed")

    def test_duplicate_keys_are_rejected(self):
        entry = SourceEntry(
            key="src_a",
            name="Source A",
            domain="x.pk",
            feed_url="https://x.pk/a",
            tier="national",
        )
        other = SourceEntry(
            key="src_a",
            name="Source B",
            domain="x.pk",
            feed_url="https://x.pk/b",
            tier="national",
        )
        with pytest.raises(ValidationError, match="duplicate source keys"):
            SourceRegistry(version=1, defaults=SourceDefaults(), sources=[entry, other])

    def test_resolved_source_forces_full_text_off_under_rss_only(self):
        resolved = ResolvedSource.from_entry(
            SourceEntry(
                key="src_a",
                name="Source A",
                domain="x.pk",
                feed_url="https://x.pk/feed",
                publisher_policy="rss_only",
                tier="national",
            ),
            SourceDefaults(store_full_text=True),
        )
        assert resolved.store_full_text is False
