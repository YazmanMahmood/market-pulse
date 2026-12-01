"""Validated shapes for the feed registry, and its loader.

Same contract as the category catalog: nothing outside this package parses the
YAML, and a malformed file stops the process at startup rather than producing
a scheduler that silently polls nothing.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.catalog.loader import CONFIG_DIR, CatalogError, _read_yaml, category_keys
from app.catalog.schemas import KEY_PATTERN
from app.db.models.enums import SourceKind
from app.matching.credibility import SourceTier

SOURCES_FILE = CONFIG_DIR / "sources.yaml"

Key = Annotated[str, Field(pattern=KEY_PATTERN.pattern, min_length=2, max_length=64)]

# How the publisher's terms constrain what we are allowed to keep.
#
# `open`     - robots.txt places no relevant restriction; body extraction is
#              permitted if the source opts in.
# `rss_only` - the publisher has signalled it does not want AI use of its
#              content. Title, the publisher's own RSS summary and a link are
#              all we store. `store_full_text` must stay false.
PublisherPolicy = Literal["open", "rss_only"]


class SourceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ListingSelectorsModel(SourceModel):
    """XPath for a `kind: listing` source.

    Required for a listing source and forbidden on an RSS one, so a
    half-converted entry fails at config load instead of silently polling a
    notice board as if it were a feed.
    """

    row: str = Field(min_length=1, max_length=500)
    link: str | None = Field(default=None, max_length=500)
    title: str | None = Field(default=None, max_length=500)
    date: str | None = Field(default=None, max_length=500)


class SourceDefaults(SourceModel):
    language: str = Field(default="en", min_length=2, max_length=8)
    kind: SourceKind = SourceKind.RSS
    poll_minutes: int = Field(default=30, ge=5, le=1440)
    store_full_text: bool = False


class SourceEntry(SourceModel):
    key: Key
    name: str = Field(min_length=2, max_length=120)
    domain: str = Field(min_length=4, max_length=190)
    feed_url: str = Field(min_length=8, max_length=2000)

    language: str | None = Field(default=None, min_length=2, max_length=8)
    kind: SourceKind | None = None
    poll_minutes: int | None = Field(default=None, ge=5, le=1440)
    store_full_text: bool | None = None

    enabled: bool = True
    publisher_policy: PublisherPolicy = "rss_only"

    # Whose word this is: see `app/matching/credibility.py` for what each
    # tier means. Required per entry rather than inherited from `defaults`,
    # so adding a feed cannot quietly borrow a national daily's standing.
    tier: SourceTier

    listing: ListingSelectorsModel | None = None

    # Advisory only: a hint that this feed tends to carry a category. The
    # matcher still scores every article on its own text, so a wrong hint
    # cannot inject an article into a category it does not mention.
    category_hints: list[Key] = Field(default_factory=list)

    @model_validator(mode="after")
    def _listing_selectors_match_kind(self) -> SourceEntry:
        if self.kind == SourceKind.LISTING and self.listing is None:
            raise ValueError(f"source '{self.key}': kind=listing requires a `listing:` block")
        if self.kind != SourceKind.LISTING and self.listing is not None:
            raise ValueError(f"source '{self.key}': `listing:` is only valid with kind=listing")
        return self

    @field_validator("feed_url")
    @classmethod
    def _must_be_https(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https":
            raise ValueError(f"feed_url must be https, got {parts.scheme!r}")
        if not parts.netloc:
            raise ValueError("feed_url has no host")
        return value

    @model_validator(mode="after")
    def _feed_host_matches_domain(self) -> SourceEntry:
        host = urlsplit(self.feed_url).netloc.lower()
        if host != self.domain.lower():
            raise ValueError(
                f"source '{self.key}': feed_url host {host!r} does not match domain "
                f"{self.domain!r}. The domain is what robots.txt and the per-host "
                f"rate limiter key on, so the two must agree."
            )
        return self


class SourceRegistry(SourceModel):
    version: int = Field(ge=1)
    defaults: SourceDefaults = Field(default_factory=SourceDefaults)
    sources: list[SourceEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_registry(self) -> SourceRegistry:
        keys = [item.key for item in self.sources]
        duplicates = sorted({key for key in keys if keys.count(key) > 1})
        if duplicates:
            raise ValueError(f"duplicate source keys: {duplicates}")

        urls = [item.feed_url for item in self.sources]
        dup_urls = sorted({url for url in urls if urls.count(url) > 1})
        if dup_urls:
            raise ValueError(f"duplicate feed_url values: {dup_urls}")

        # A source may not opt into storing bodies when the publisher policy
        # forbids it. Catching this here means the rule cannot be defeated by
        # editing one line of YAML.
        offenders = [
            item.key
            for item in self.sources
            if item.publisher_policy == "rss_only" and item.store_full_text
        ]
        if offenders:
            raise ValueError(
                f"sources {offenders} set store_full_text=true under publisher_policy="
                f"'rss_only'. Get written permission and change the policy first."
            )
        return self

    def resolved(self) -> list[ResolvedSource]:
        return [ResolvedSource.from_entry(entry, self.defaults) for entry in self.sources]


class ResolvedSource(SourceModel):
    """A source entry with the registry defaults already applied."""

    key: str
    name: str
    domain: str
    feed_url: str
    language: str
    kind: SourceKind
    poll_minutes: int
    store_full_text: bool
    enabled: bool
    publisher_policy: PublisherPolicy
    tier: SourceTier
    category_hints: tuple[str, ...]
    listing: ListingSelectorsModel | None = None

    @classmethod
    def from_entry(cls, entry: SourceEntry, defaults: SourceDefaults) -> ResolvedSource:
        store_full_text = (
            defaults.store_full_text if entry.store_full_text is None else entry.store_full_text
        )
        return cls(
            key=entry.key,
            name=entry.name,
            domain=entry.domain.lower(),
            feed_url=entry.feed_url,
            language=entry.language or defaults.language,
            kind=entry.kind or defaults.kind,
            poll_minutes=entry.poll_minutes or defaults.poll_minutes,
            # Belt and braces: the registry validator already rejects this
            # combination, but the flag the fetcher reads is computed here.
            store_full_text=store_full_text and entry.publisher_policy == "open",
            enabled=entry.enabled,
            publisher_policy=entry.publisher_policy,
            tier=entry.tier,
            category_hints=tuple(entry.category_hints),
            listing=entry.listing,
        )


@lru_cache
def load_sources() -> tuple[ResolvedSource, ...]:
    data = _read_yaml(SOURCES_FILE)
    try:
        registry = SourceRegistry.model_validate(data)
    except ValidationError as exc:
        raise CatalogError(f"{SOURCES_FILE.name} is invalid:\n{exc}") from exc

    known = category_keys()
    for entry in registry.sources:
        unknown = sorted(set(entry.category_hints) - known)
        if unknown:
            raise CatalogError(
                f"{SOURCES_FILE.name}: source '{entry.key}' hints at unknown categories {unknown}"
            )

    return tuple(sorted(registry.resolved(), key=lambda item: item.key))


def get_source(key: str) -> ResolvedSource:
    source = next((item for item in load_sources() if item.key == key), None)
    if source is None:
        raise CatalogError(f"unknown source: {key}")
    return source


def source_keys() -> set[str]:
    return {item.key for item in load_sources()}


def reload_sources() -> None:
    """Drop the cache. Used by tests; a running process never calls it."""
    load_sources.cache_clear()
