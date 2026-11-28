"""Application settings, loaded from the environment (never from code)."""

from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, computed_field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent


class RateLimitRule:
    """A `<count>/<seconds>` budget, e.g. `10/60` is ten requests per minute."""

    __slots__ = ("limit", "window_seconds")

    def __init__(self, limit: int, window_seconds: int) -> None:
        self.limit = limit
        self.window_seconds = window_seconds

    @classmethod
    def parse(cls, raw: str) -> RateLimitRule:
        try:
            count, window = raw.split("/", 1)
            rule = cls(int(count), int(window))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"rate limit must look like '10/60', got {raw!r}") from exc
        if rule.limit < 1 or rule.window_seconds < 1:
            raise ValueError(f"rate limit must be positive, got {raw!r}")
        return rule

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"RateLimitRule({self.limit}/{self.window_seconds})"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # The repository keeps one .env at its root, shared by the API, the
        # scheduler and the web build. Backend commands are run from
        # `backend/`, so that file is one level up; inside the container the
        # working directory *is* the backend and the file is mounted beside
        # it. Both are listed, later entries winning, so the same code works
        # in either layout without an exported variable.
        env_file=(REPO_ROOT / ".env", BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Environment -------------------------------------------------------
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # --- Database ----------------------------------------------------------
    postgres_user: str = "marketpulse"
    # No default: a database password must come from the environment.
    postgres_password: str
    postgres_db: str = "marketpulse"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    database_url_override: str | None = None

    # --- Auth --------------------------------------------------------------
    jwt_secret: str = Field(min_length=16)
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 1_209_600
    # Clock-skew tolerance for the refresh-rotation overlap test in
    # api/v1/auth.py, which decides whether a second presentation of a
    # rotated token is a concurrent request or a replay. The test compares
    # two wall-clock readings, so it needs tolerance only when the API hosts
    # taking the two requests disagree about the time by more than a request
    # takes. Zero -- one clock, or NTP doing its job -- is exact; anything
    # larger is a window in which a replay is forgiven, so raise it only if a
    # deployment genuinely needs it.
    refresh_rotation_leeway_seconds: int = Field(default=0, ge=0, le=120)
    cookie_secure: bool = False
    cookie_domain: str | None = None

    # --- Encryption --------------------------------------------------------
    encryption_keys: str = Field(description="version:base64key pairs, comma separated")
    encryption_active_key: str = "v1"

    # --- CORS --------------------------------------------------------------
    frontend_origin: str = "http://localhost:3000"

    # --- Rate limits -------------------------------------------------------
    rate_limit_auth: str = "10/60"
    rate_limit_upload: str = "5/300"
    # `database` shares one counter across every API worker and every
    # container, using the Postgres this app already depends on. `memory` is
    # per-process and is only correct for a single worker -- production
    # refuses it, see `_validate_production_posture`.
    rate_limit_backend: Literal["database", "memory"] = "database"
    # Requests arriving through a reverse proxy all carry the proxy's address
    # as their peer, which would make the rate limiter one global bucket and
    # the audit log useless. Set this to the number of proxies in front of the
    # API and that many right-hand X-Forwarded-For entries are stripped as
    # ours, taking the next one as the client. Zero -- the default -- means no
    # proxy is trusted and the direct peer is the client, which is the only
    # safe assumption when the deployment is unknown.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=8)

    # --- LLM ----------------------------------------------------------------
    # Any OpenAI-compatible chat-completions endpoint. Groq is what this is
    # run against; the client in providers/llm/openai_compat.py is not
    # Groq-specific and only needs /chat/completions with json_schema.
    llm_enabled: bool = False
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    llm_timeout_seconds: float = Field(default=45.0, gt=0, le=300)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    # Ceiling on insights analysed per pipeline run. The analyst costs one
    # call per insight, so this is the only thing standing between a bad feed
    # day and the whole token budget.
    llm_max_insights_per_run: int = Field(default=40, ge=1, le=500)

    # --- Social intelligence -------------------------------------------------
    # Optional, and the product is honest about being without it. Search
    # discovery needs a licensed index: scraping Google or Bing result pages
    # breaches their terms, Microsoft retired the Bing Search APIs in August
    # 2025, and Google closed whole-web Custom Search JSON queries in January
    # 2026. With no key the search connector reports itself unavailable and
    # the UI explains why, rather than falling back to scraping.
    social_search_api_key: str | None = None
    # Per-platform credentials for the official APIs. Each is named by its
    # platform in config/social.yaml; a platform is enabled by that file
    # pointing at one of these, never by a field appearing here.
    social_youtube_api_key: str | None = None
    social_reddit_client_id: str | None = None
    social_reddit_client_secret: str | None = None
    social_x_bearer_token: str | None = None
    social_meta_access_token: str | None = None
    social_linkedin_access_token: str | None = None
    social_linkedin_organisation_id: str | None = None
    social_tiktok_client_key: str | None = None
    social_tiktok_client_secret: str | None = None
    # Which Fediverse instance to read hashtag timelines from. Changing this
    # changes whose federation view you see, not whether it is allowed.
    social_mastodon_instance: str = "mastodon.social"
    # Ceiling on social findings analysed per business per run, the same kind
    # of token-budget guard as LLM_MAX_INSIGHTS_PER_RUN.
    social_max_findings_per_run: int = Field(default=12, ge=1, le=100)

    # --- Scraping ----------------------------------------------------------
    scraper_user_agent: str = "MarketPulseBot/0.1"
    scraper_per_domain_delay_seconds: float = 2.0
    scraper_timeout_seconds: float = 20.0

    # --- Collectors ---------------------------------------------------------
    # Pages of the PPRA active-tender listing to read per run (50 per page).
    # Four covers roughly a day of new notices; raising it costs one extra
    # request per page and nothing else.
    ppra_pages: int = Field(default=4, ge=1, le=40)

    # --- Storage -----------------------------------------------------------
    storage_backend: Literal["local"] = "local"
    storage_local_dir: str = "/var/lib/marketpulse/storage"
    max_upload_bytes: int = 10 * 1024 * 1024

    @field_validator("encryption_keys")
    @classmethod
    def _validate_encryption_keys(cls, raw: str) -> str:
        if not parse_key_material(raw):
            raise ValueError("ENCRYPTION_KEYS must contain at least one version:base64key pair")
        return raw

    @model_validator(mode="after")
    def _validate_llm_config(self) -> Settings:
        """Enabling the LLM requires a complete configuration.

        This runs model-level, not as a `field_validator` on `llm_enabled`:
        that field is declared before the others, so during its own
        validation `info.data` does not yet contain them and every check
        would read `None`.
        """
        if not self.llm_enabled:
            return self
        missing = [
            name.upper()
            for name in ("llm_base_url", "llm_api_key", "llm_model")
            if not getattr(self, name)
        ]
        if missing:
            raise ValueError(f"LLM_ENABLED=true requires {', '.join(missing)}")
        return self

    @model_validator(mode="after")
    def _validate_production_posture(self) -> Settings:
        """Refuse to boot production with development defaults.

        Each of these is individually a one-line mistake and collectively the
        difference between a deployment and an incident: a session cookie
        sent in clear, a CORS origin that is somebody's laptop, a rate limit
        that resets per worker, a database on a well-known password. They are
        checked here, at startup, because the alternative is finding out from
        a logfile.
        """
        if self.environment != "production":
            return self

        problems: list[str] = []

        if not self.cookie_secure:
            problems.append(
                "COOKIE_SECURE must be true in production: the refresh cookie "
                "carries a live session and would otherwise be sent in clear."
            )

        origin = self.frontend_origin.strip().rstrip("/")
        if not origin.startswith("https://"):
            problems.append(
                f"FRONTEND_ORIGIN must be an https:// URL in production, got {origin!r}."
            )
        if "localhost" in origin or "127.0.0.1" in origin or origin == "*":
            problems.append(
                f"FRONTEND_ORIGIN {origin!r} is not a production origin; CORS runs with "
                "credentials enabled, so this grants session access to that origin."
            )

        if self.rate_limit_backend != "database":
            problems.append(
                "RATE_LIMIT_BACKEND must be 'database' in production: the in-memory "
                "limiter counts per process, so N workers means N times the limit."
            )

        if self.database_url_override:
            problems.append(
                "DATABASE_URL_OVERRIDE is a local development escape hatch and must "
                "not be set in production."
            )

        for name, value in (
            ("POSTGRES_PASSWORD", self.postgres_password),
            ("JWT_SECRET", self.jwt_secret),
        ):
            if _is_placeholder(value):
                problems.append(f"{name} is still a placeholder or a well-known value.")

        for version, key in self.key_material.items():
            if len(set(key)) <= 2:
                problems.append(
                    f"ENCRYPTION_KEYS entry {version!r} is a repeated byte pattern, "
                    "not a random key."
                )

        if self.log_level.upper() == "DEBUG":
            problems.append(
                "LOG_LEVEL=DEBUG in production logs request internals; use INFO or above."
            )

        if problems:
            raise ValueError("Production configuration is unsafe:\n  - " + "\n  - ".join(problems))
        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def auth_rate_limit(self) -> RateLimitRule:
        return RateLimitRule.parse(self.rate_limit_auth)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def upload_rate_limit(self) -> RateLimitRule:
        return RateLimitRule.parse(self.rate_limit_upload)

    @property
    def key_material(self) -> dict[str, bytes]:
        return parse_key_material(self.encryption_keys)


#: Values that mean "nobody has set this yet". Checked case-insensitively
#: against the whole value, and as a prefix for the CHANGE_ME family that
#: .env.example ships.
_PLACEHOLDER_VALUES = frozenset(
    {
        "changeme",
        "change_me",
        "password",
        "postgres",
        "marketpulse",
        "secret",
        "test",
        "dev",
        "development",
    }
)


def _is_placeholder(value: str) -> bool:
    """True for a value that was obviously never replaced.

    Not a strength test -- that is the operator's job and a password manager's
    -- but a cheap catch for the specific failure of shipping .env.example's
    contents to production, which is the one that actually happens.
    """
    probe = value.strip().lower()
    if not probe:
        return True
    if probe.startswith("change_me") or probe.startswith("changeme"):
        return True
    if probe in _PLACEHOLDER_VALUES:
        return True
    # A secret of one repeated character ("aaaa...", "tttt...") is a test
    # fixture that escaped.
    return len(set(probe)) <= 2


def parse_key_material(raw: str) -> dict[str, bytes]:
    """Parse `v1:<base64>,v2:<base64>` into {version: 32-byte key}.

    Keys that are not exactly 32 bytes are rejected: AES-256-GCM needs 256 bits
    and silently accepting a short key would weaken every record it protects.
    """
    keys: dict[str, bytes] = {}
    for chunk in raw.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" not in chunk:
            raise ValueError(f"malformed key entry {chunk!r}; expected 'version:base64'")
        version, encoded = chunk.split(":", 1)
        version = version.strip()
        try:
            key = base64.b64decode(encoded.strip(), validate=True)
        except Exception as exc:
            raise ValueError(f"key {version!r} is not valid base64") from exc
        if len(key) != 32:
            raise ValueError(f"key {version!r} must decode to 32 bytes, got {len(key)}")
        keys[version] = key
    return keys


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
