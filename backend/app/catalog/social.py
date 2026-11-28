"""The social platform registry, and the compliance gate built on it.

`config/social.yaml` is not documentation. It is the list of things the
backend will do, and `assert_collectable` is the only way past it: a
connector that is not registered as `supported` cannot collect, and the
refusal happens in the caller rather than inside the connector, so a new
connector cannot grant itself permission by forgetting to check.

Three rules are enforced here rather than written down and hoped for:

* **A platform must declare how it is collected and on what basis.** The
  schema requires `basis` and `limitations` prose on every entry, so a
  platform cannot be switched on without someone writing down why that is
  allowed and what it cannot see.
* **`unavailable` means the code path does not exist.** Not "disabled by
  default", not "enabled with a flag". The registry has no field that turns
  one on, and `assert_collectable` raises for it.
* **A key-gated platform stays off until the key is present**, and the
  reason it is off is reported to the UI rather than looked like silence.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.catalog.loader import CONFIG_DIR, CatalogError, _read_yaml
from app.catalog.schemas import KEY_PATTERN

SOCIAL_FILE = CONFIG_DIR / "social.yaml"

Key = Annotated[str, Field(pattern=KEY_PATTERN.pattern, min_length=2, max_length=64)]

PlatformStatus = Literal["supported", "key_required", "unavailable"]
CollectionMethod = Literal[
    "official_feed",
    "public_api",
    "official_api",
    "web_rss",
    "search_api",
    "manual",
]

# Methods that reach out over the network on a timer. `manual` does not, and
# that is the whole reason it is the fallback for a platform we may not crawl.
AUTOMATED_METHODS: frozenset[str] = frozenset(
    {"official_feed", "public_api", "official_api", "web_rss", "search_api"}
)

# Methods that reach a platform through its own credentialed API. These are
# the compliant route into the walled gardens: the platform decided who may
# read what and issued a key saying so, which is a stronger permission than
# robots.txt ever gives. They stay off until the operator supplies one.
CREDENTIALED_METHODS: frozenset[str] = frozenset({"official_api", "search_api"})


class SocialModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SocialDefaults(SocialModel):
    poll_minutes: int = Field(default=360, ge=30, le=10_080)
    per_host_delay_seconds: float = Field(default=5.0, ge=1.0, le=60.0)
    max_items_per_poll: int = Field(default=25, ge=1, le=100)
    excerpt_chars: int = Field(default=400, ge=80, le=1000)


class PlatformEntry(SocialModel):
    key: Key
    label: str = Field(min_length=2, max_length=120)
    status: PlatformStatus
    method: CollectionMethod
    # When someone last read the platform's terms. Required, because an
    # unchecked "supported" is the dangerous state.
    checked_on: date
    basis: str = Field(min_length=40, max_length=2000)
    limitations: str = Field(min_length=20, max_length=2000)

    stores: list[str] = Field(default_factory=list, max_length=20)
    never_stores: list[str] = Field(default_factory=list, max_length=20)

    host: str | None = Field(default=None, max_length=190)
    poll_minutes: int | None = Field(default=None, ge=30, le=10_080)

    # The settings attribute holding this platform's credential, and the
    # environment variable behind it. Named here rather than looked up by
    # convention so that a platform cannot be switched on by a settings field
    # someone added without reading this file.
    credential: str | None = Field(default=None, max_length=64)
    credential_env: str | None = Field(default=None, max_length=64)
    # Where an operator goes to get one. Shown in the UI next to the
    # platform, because "needs a key" is not useful without "from here".
    signup_url: str | None = Field(default=None, max_length=300)
    # What that credential costs or requires, in prose. Several of these are
    # not merely paid -- TikTok's is academic-only -- and a business owner
    # should learn that from the product rather than from an application
    # rejection.
    credential_note: str | None = Field(default=None, max_length=600)

    @model_validator(mode="after")
    def _unavailable_cannot_be_automated(self) -> PlatformEntry:
        """A platform we may not collect from may not declare a collector.

        This is the rule the whole file exists for. Writing
        `status: unavailable` next to `method: public_api` would be a
        contradiction that reads as permission, so it fails at startup.
        """
        if self.status == "unavailable" and self.method in AUTOMATED_METHODS:
            raise ValueError(
                f"platform '{self.key}': status=unavailable cannot declare an automated "
                f"method ({self.method!r}). Unavailable platforms are manual-only."
            )
        if self.status == "supported" and self.method in CREDENTIALED_METHODS:
            raise ValueError(
                f"platform '{self.key}': method={self.method!r} needs an operator key, so "
                f"it must be status=key_required rather than supported."
            )
        if self.status == "key_required" and not self.credential:
            raise ValueError(
                f"platform '{self.key}': status=key_required must name the `credential` "
                f"setting that enables it, or nothing can ever turn it on."
            )
        return self

    @model_validator(mode="after")
    def _automated_methods_need_a_host(self) -> PlatformEntry:
        """Except `web`, whose hosts come from the feed URLs themselves.

        The host is what robots.txt and the per-host throttle key on, so a
        connector without one has nothing to rate-limit against.
        """
        if self.method in AUTOMATED_METHODS and self.method != "web_rss" and not self.host:
            raise ValueError(f"platform '{self.key}': method={self.method!r} requires a host")
        return self


class SocialRegistry(SocialModel):
    version: int = Field(ge=1)
    defaults: SocialDefaults = Field(default_factory=SocialDefaults)
    platforms: list[PlatformEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def _keys_are_unique(self) -> SocialRegistry:
        keys = [item.key for item in self.platforms]
        duplicates = sorted({key for key in keys if keys.count(key) > 1})
        if duplicates:
            raise ValueError(f"duplicate platform keys: {duplicates}")
        return self


class ResolvedPlatform(SocialModel):
    """A platform entry with the registry defaults applied."""

    key: str
    label: str
    status: PlatformStatus
    method: CollectionMethod
    checked_on: date
    basis: str
    limitations: str
    stores: tuple[str, ...]
    never_stores: tuple[str, ...]
    host: str | None
    poll_minutes: int
    per_host_delay_seconds: float
    max_items_per_poll: int
    excerpt_chars: int
    credential: str | None = None
    credential_env: str | None = None
    signup_url: str | None = None
    credential_note: str | None = None

    @property
    def needs_credential(self) -> bool:
        return self.method in CREDENTIALED_METHODS

    @property
    def automated(self) -> bool:
        return self.method in AUTOMATED_METHODS

    @classmethod
    def from_entry(cls, entry: PlatformEntry, defaults: SocialDefaults) -> ResolvedPlatform:
        return cls(
            key=entry.key,
            label=entry.label,
            status=entry.status,
            method=entry.method,
            checked_on=entry.checked_on,
            basis=" ".join(entry.basis.split()),
            limitations=" ".join(entry.limitations.split()),
            stores=tuple(entry.stores),
            never_stores=tuple(entry.never_stores),
            host=entry.host.lower() if entry.host else None,
            poll_minutes=entry.poll_minutes or defaults.poll_minutes,
            per_host_delay_seconds=defaults.per_host_delay_seconds,
            max_items_per_poll=defaults.max_items_per_poll,
            excerpt_chars=defaults.excerpt_chars,
            credential=entry.credential,
            credential_env=entry.credential_env,
            signup_url=entry.signup_url,
            credential_note=" ".join((entry.credential_note or "").split()) or None,
        )


class PlatformNotCollectableError(RuntimeError):
    """Raised when something tries to collect from a platform it may not.

    Carries prose a user can read, because this is shown in the UI: a
    platform going quiet with no explanation is the failure mode this whole
    design is meant to avoid.
    """

    def __init__(self, platform: str, reason: str) -> None:
        super().__init__(f"{platform}: {reason}")
        self.platform = platform
        self.reason = reason


@lru_cache
def load_platforms() -> tuple[ResolvedPlatform, ...]:
    data = _read_yaml(SOCIAL_FILE)
    try:
        registry = SocialRegistry.model_validate(data)
    except ValidationError as exc:
        raise CatalogError(f"{SOCIAL_FILE.name} is invalid:\n{exc}") from exc
    resolved = [
        ResolvedPlatform.from_entry(entry, registry.defaults) for entry in registry.platforms
    ]
    return tuple(sorted(resolved, key=lambda item: item.key))


def get_platform(key: str) -> ResolvedPlatform:
    platform = next((item for item in load_platforms() if item.key == key), None)
    if platform is None:
        raise CatalogError(f"unknown social platform: {key}")
    return platform


def platform_keys() -> set[str]:
    return {item.key for item in load_platforms()}


def supported_platforms() -> tuple[ResolvedPlatform, ...]:
    """Platforms that can be collected right now, without an operator key."""
    return tuple(item for item in load_platforms() if item.status == "supported" and item.automated)


def available_credentials() -> dict[str, bool]:
    """Which platform credentials are configured, by platform key.

    Read from settings through the name each platform declares, so a
    credential cannot be wired up by accident: a platform is enabled by
    someone naming its setting in `config/social.yaml`, not by a field
    appearing with a matching-looking name.
    """
    from app.core.config import get_settings

    settings = get_settings()
    present: dict[str, bool] = {}
    for platform in load_platforms():
        if not platform.credential:
            continue
        present[platform.key] = bool(getattr(settings, platform.credential, None))
    return present


def assert_collectable(
    key: str, *, credentials: Mapping[str, bool] | None = None
) -> ResolvedPlatform:
    """The gate. Returns the platform, or explains why it cannot be collected.

    Every connector call goes through this, and it is checked in the
    collector loop rather than inside each connector -- a connector cannot
    be the thing that decides whether it is allowed to run.
    """
    platform = get_platform(key)

    if platform.status == "unavailable":
        raise PlatformNotCollectableError(
            platform.label,
            f"no compliant automated collection method exists. {platform.basis} "
            f"{platform.limitations}",
        )
    if platform.method == "manual":
        raise PlatformNotCollectableError(
            platform.label,
            "this source is manual: links are added by a person, never fetched on a timer.",
        )
    if platform.status == "key_required":
        present = credentials if credentials is not None else available_credentials()
        if not present.get(platform.key):
            where = f" Get one at {platform.signup_url}." if platform.signup_url else ""
            raise PlatformNotCollectableError(
                platform.label,
                f"needs credentials and none are configured: set "
                f"{platform.credential_env or 'the required key'}."
                f"{where} {platform.credential_note or platform.limitations}",
            )
    return platform


def reload_platforms() -> None:
    """Drop the cache. Used by tests; a running process never calls it."""
    load_platforms.cache_clear()


__all__ = [
    "AUTOMATED_METHODS",
    "CREDENTIALED_METHODS",
    "PlatformNotCollectableError",
    "ResolvedPlatform",
    "assert_collectable",
    "available_credentials",
    "get_platform",
    "load_platforms",
    "platform_keys",
    "reload_platforms",
    "supported_platforms",
]
