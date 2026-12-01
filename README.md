# Market Pulse

Market intelligence for Pakistani businesses. A business owner signs up, describes
their business, and gets a feed of market events that affect it, plus a competitor
list.

**Status: collecting real data.** Auth, onboarding, ingestion, tagging,
consolidation, opportunities, market indicators, the API, the full signed-in
UI, the AI analyst and the **Groq intelligence layer** -- conversational
onboarding, per-business monitoring configuration, controlled tool calling and
personalised findings -- are in place and have been run against live sources
and the live endpoint. Alert *delivery* is not built -- `IMPLEMENTATION.md` is
specific about which is which.

**No data in this product is fabricated.** Every article, insight, tender and
indicator came from a real fetch of a named source, and every item in the UI
links back to it. Where a source cannot be reached, the UI says so rather than
showing a placeholder.

Everything a model writes is fenced off from everything the platform
collected. Model prose is stored under its own `producer`, never overwrites a
publisher's text, always carries the assumptions behind it, and renders in a
separately labelled panel. In `intelligence_findings` the fence is physical:
the headline, publisher, date and URL are *copied from a row the backend
retrieved*, the reading is in different columns, the API returns them as two
objects, and a finding citing a source the run never fetched is rejected
rather than saved.

---

## Prerequisites

| Tool | Why | Notes |
|---|---|---|
| Docker Desktop | The supported way to run the stack | Not installed on this machine; see **Running without Docker**. |
| Python 3.12 | Backend | A venv already exists at `backend/.venv`. |
| Node 24 | Frontend | `frontend/node_modules` is already installed. |

Docker is the supported path because it is the only one that runs PostgreSQL
with pgvector, the production target. A no-Docker path exists for development
and is described below, along with what it does not prove.

## Quick start

```bash
cp .env.example .env     # already done — .env exists with generated secrets
docker compose up --build
```

Then open:

- Frontend — http://localhost:3000
- API docs — http://localhost:8000/docs
- Health — http://localhost:8000/health

`docker compose up` runs the **development** stack: Compose loads
`docker-compose.override.yml` on top of `docker-compose.yml`, which adds hot
reload, bind-mounts the source over the image, publishes the database port
and applies migrations on boot.

Production is the base file on its own, and nothing in it is a development
convenience:

```bash
docker compose -f docker-compose.yml build
docker compose -f docker-compose.yml run --rm api alembic upgrade head
docker compose -f docker-compose.yml up -d
```

Migrations are a separate step there on purpose: with more than one API
replica, every replica would otherwise race to apply them on boot. The
production images are built from the `runtime` stage of each Dockerfile —
no dev dependencies, no source bind mount, a real `next build` rather than
the Next dev server, a read-only filesystem and a non-root user — and
`ENVIRONMENT=production` refuses to start if the configuration still carries
development defaults (see **Production configuration** below).

### Getting a login

There is no seeded account. Either sign up at http://localhost:3000/signup
(12-character minimum), or create one directly:

```bash
make user e=admin@marketpulse.pk p=12345678
```

`scripts/create_user.py` is a development convenience: it skips the length rule
that the signup endpoint enforces, and refuses to run when `ENVIRONMENT` is
`production`. The password is hashed with argon2id either way and is never
printed or logged.

To generate fresh secrets:

```bash
python backend/scripts/gen_secrets.py
```

### Make targets

`make` is not installed on Windows by default; the equivalent commands are shown
alongside each target.

| Target | Equivalent |
|---|---|
| `make up` | `docker compose up --build -d` (development) |
| `make up-prod` | `docker compose -f docker-compose.yml up --build -d` |
| `make migrate-prod` | `docker compose -f docker-compose.yml run --rm api alembic upgrade head` |
| `make down` | `docker compose down` |
| `make reset` | `docker compose down -v` (**deletes the database**) |
| `make migrate` | `docker compose run --rm api alembic upgrade head` |
| `make user` | `docker compose run --rm api python scripts/create_user.py <email> <password>` |
| `make test` | `docker compose run --rm api pytest -q` |
| `make test-local` | `cd backend && pytest -q -m "not needs_db"` |
| `make lint` | `cd backend && ruff check . && mypy app` |
| `make audit` | `pip-audit` + `npm audit` |
| `make lock` | Recompile pinned requirements |

## Running without Docker

Docker is not installed on this machine, so the stack also runs directly. The
database is SQLite instead of PostgreSQL, selected by `DATABASE_URL_OVERRIDE`
in `.env`.

```bash
cd backend

# 1. Build the schema and load the config-driven rows (sources, plans,
#    indicator definitions). Safe to re-run; it only creates what is missing.
.venv/Scripts/python scripts/init_local_db.py

# 2. Collect from the live sources, then tag, consolidate and match.
.venv/Scripts/python scripts/pipeline.py

# 3. Serve the API.
.venv/Scripts/python -m uvicorn app.main:app --port 8000
```

```bash
cd frontend && npm run dev        # http://localhost:3000
```

**What this path does not prove.** The schema is built from the SQLAlchemy
models, not from Alembic, because the migrations are PostgreSQL-only (they
create extensions and a pgvector column). So `alembic upgrade head` is not
exercised, and neither are pgvector, CITEXT or JSONB semantics. The
schema-drift test keeps the models and the migrations in agreement, but that
is not the same as having run them. See **Known limitations** in
`IMPLEMENTATION.md`.

## Operating the pipeline

```bash
cd backend

# Everything: collect -> indicators -> opportunities -> tag -> consolidate -> match
.venv/Scripts/python scripts/pipeline.py

# Re-process what is already stored, without re-fetching
.venv/Scripts/python scripts/pipeline.py --skip-collect

# What is in the database right now
.venv/Scripts/python scripts/pipeline.py --stats

# Feeds only
.venv/Scripts/python scripts/ingest.py --once
.venv/Scripts/python scripts/ingest.py --once --source dawn_business
.venv/Scripts/python scripts/ingest.py --status     # per-source health
.venv/Scripts/python scripts/ingest.py --sync       # re-read sources.yaml

# Run the jobs on a timer, as the scheduler container does
.venv/Scripts/python -m app.scheduler.runner
```

The scheduler runs collection every 30 minutes, indicators every 6 hours and
opportunities every 12 hours. Signed-in users can see collection health at
`/sources`.

## The Groq intelligence layer

One API key drives five things: the onboarding assistant, the configuration
builder, the market analyst, project extraction, and the per-business
monitoring agent. The key is read from the environment by the backend and goes
nowhere near the browser.

```bash
# .env — the same block the analyst uses; nothing new to configure
LLM_ENABLED=true
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=<key>
LLM_MODEL=openai/gpt-oss-120b
```

```bash
cd backend
.venv/Scripts/python scripts/run_intelligence.py              # a pass for everything due
.venv/Scripts/python scripts/run_intelligence.py --force      # ignore the intervals
.venv/Scripts/python scripts/run_intelligence.py --findings   # what is stored now
.venv/Scripts/python scripts/intelligence_demo.py             # five industries, writes nothing
.venv/Scripts/python scripts/intelligence_demo.py --monitor   # ...and a full pass each
```

### Onboarding is a conversation, not a form

After registration the assistant asks one question at a time, choosing the
next from the fields still unanswered and asking it in the industry's own
vocabulary — fleet size and diesel for a haulier, cold chain and wheat for a
food manufacturer, from the same code with no industry branching anywhere.
Any question can be skipped and every answer is editable afterwards.

What it collects lands in `business_profiles`, and the catalog keys the
existing matcher needs are *chosen from* `config/categories/`, never invented:
a business whose industry has no file is marked unmapped and told so, rather
than filed under the nearest thing.

The original four-step form is still there, one click away, and is what the
chat falls back to when no model is configured or Groq is rate-limited. A
signup flow that dies with its inference provider is not one anybody should
run.

### Then the platform decides what to watch

The profile goes to Groq once, and comes back as a validated monitoring
configuration: industries, commodities, competitors, government departments,
news sources, economic indicators, regulatory areas, project and tender
categories, threats, opportunities, regions, search terms, and how often to
look. Every entry carries the reason it is on the list, and the profile page
shows those reasons — so an owner can see that cement is watched *because they
pour their own slabs*, and correct it if that is wrong.

Configurations are versioned, never edited in place, so a finding keeps
pointing at the configuration that was live when it was written.

### The monitoring agent, and what it is not allowed to do

A pass has three phases. The model plans retrieval through nine named backend
functions; the backend validates and runs them; a second, tool-less call with
a strict schema reads the retrieved rows and writes the findings.

* **It cannot reach the database.** It emits a function name and an argument
  string. `app/intelligence/tools.py` looks the name up in a registry,
  validates the arguments into a Pydantic model with `extra="forbid"`, clamps
  the limits, and runs a query the backend wrote. There is no path from model
  output to SQL text, and an unknown name is refused with the real list
  returned rather than guessed at.
* **It cannot address another tenant.** No tool takes a business id. Every
  query filters on the business resolved from the access token or from the
  scheduler's own loop, and a test asserts no tool ever grows such a
  parameter.
* **It cannot invent a source.** Every row a search returns is recorded in the
  run's ledger by canonical URL. When a finding is saved the model supplies
  only the reading; the headline, publisher and date are copied from the
  ledger entry. A citation the run never retrieved is rejected and counted in
  `findings_rejected`.
* **It cannot quietly cost you money.** Before a single token is spent the
  business must have a configuration, its own monitoring interval must have
  elapsed, and something must have been collected since the last run's
  watermark. A pass that stops at any of these is recorded as `skipped` with
  the reason.
* **It cannot hide its working.** Every call it asked for is in
  `ai_tool_calls` with its arguments, row count, duration and any refusal, and
  the AI findings page shows them.

### What a finding looks like

`intelligence_findings` splits down the middle, and so does the API response:

| Collected — copied from a stored row | Written by the model |
|---|---|
| what happened (the headline) | why it matters to this business |
| who announced it | potential positive impact |
| when it happened | potential negative impact |
| source name and URL | recommended action |
| evidence: which tool returned it | assumptions, stance, impact level, confidence |

The card renders the first block plainly and the second inside a labelled
panel. A reader who stops halfway has read only facts.

### Multi-industry, checked

`scripts/intelligence_demo.py` runs five hypothetical businesses —
construction in Lahore, transport in Karachi, food manufacturing in
Faisalabad, agricultural trading across Punjab and Sindh, and precision
engineering in Islamabad — through configuration generation and, with
`--monitor`, a full pass each. It prints the overlap between their commodity
lists, because a high overlap would mean the model had emitted an industry
template with the name changed.

Measured on 2026-11-25: **mean commodity overlap 0.0** across all ten pairs,
with monitoring intervals of 6, 12 and 24 hours chosen per business. Nothing
is committed — the whole run happens in one transaction that is rolled back,
so the five profiles never become fictional tenants, while still reading the
real collected archive.

## Social intelligence

Public posts about your market, and an honest account of what cannot be read.

**Most platforms a business would name cannot be collected.** Of eleven, two
are collected without a key, one more needs a paid search key, and the rest
prohibit automated collection in their terms. The product shows each one with
the reason rather than an empty feed that implies a quiet week.

| Platform | Status |
|---|---|
| Mastodon / Fediverse | **collected** — documented public hashtag API, robots.txt permits |
| Public blogs, forums, trade press | **collected** — ordinary site RSS, same crawler path as the news |
| Search discovery | **needs a key** — a licensed index; scraping Google or Bing breaches their terms |
| Manual links | **always** — a person pastes a public URL; nothing is fetched on a timer |
| YouTube | unavailable — `robots.txt` disallows `/feeds/videos.xml` for all agents |
| Reddit | unavailable — RSS withdrawn 13 Nov 2026, anonymous JSON 403 since May 2026 |
| X, Facebook, Instagram, LinkedIn, TikTok | unavailable — terms prohibit automated collection |

`docs/SOCIAL_SOURCES.md` has each position, the date it was checked, and the
compliant alternative where one exists.

### The boundary is code, not a policy document

`config/social.yaml` is the list of things the backend will do.
`assert_collectable` is called before a connector is built, so a connector
never decides whether it may run; a platform marked unavailable cannot
declare an automated method, because the schema rejects the file at startup;
and every fetch still goes through the robots-aware crawler underneath. Two
independent gates must agree.

That second gate earned its keep immediately: YouTube was implemented and
registered as supported, and the first live call was refused by
`youtube.com/robots.txt`. It is now unavailable, and the connector stays in
the tree unreachable, because the position is about robots.txt rather than
the code.

### What is kept

A bounded excerpt — 400 characters, cut on a word boundary — the author, the
date the platform published, and the link. Not the post body: a finding
quotes a line and links to the original.

**No engagement metrics, anywhere.** No likes, shares, views, followers or
reply counts, because none of the permitted interfaces supply them. There is
no column for them on any table, and a test asserts none appears — a nullable
column would only ever be filled by guessing.

### Industry-aware, not hardcoded

Watches come from the business's own intelligence configuration, so a haulier
watches `#highspeeddiesel` and `#motorwaytollcharges` while a builder watches
`#cement` and `#sandcrush`, from the same code. A watch that cannot be
answered is not created, and a hand-added one survives a regeneration.

```bash
cd backend
.venv/Scripts/python -m uvicorn app.main:app --port 8000   # then use the UI
```

Collection runs six-hourly in the scheduler, and "Collect now" on the social
page runs it immediately.

### The honest measurement

On a live run across two businesses: 15 hashtags watched, **127 posts
collected, 27 survived the prefilter, 3 became findings** — one of which was
a Pakistani diesel price change that genuinely affects a haulier. The open
platforms carry very little Pakistani business discussion, and the ones that
carry more do not permit automated access. That ratio is the realistic one,
and the page says so rather than padding the feed.

## The AI analyst

The analyst fills the fields the rules deliberately leave empty:
`why_it_matters`, `recommended_actions` and a financial-impact estimate. It
runs as a pipeline step, one call per insight, and is a no-op when the LLM is
disabled -- every field it writes is optional, so the product stays correct
on rules alone and simply says less.

```bash
# .env — any OpenAI-compatible endpoint; Groq is what this is run against
LLM_ENABLED=true
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=<key>
LLM_MODEL=openai/gpt-oss-120b
```

```bash
cd backend
.venv/Scripts/python scripts/pipeline.py                      # analyst runs in the pipeline
.venv/Scripts/python scripts/pipeline.py --skip-analyst       # collect and tag, no LLM calls
.venv/Scripts/python scripts/pipeline.py --analyst-limit 5    # cap this run
```

`LLM_MAX_INSIGHTS_PER_RUN` (default 40) is the ceiling per run, and the only
thing standing between a heavy news day and the whole token budget. Measured
cost is roughly 1,000 prompt + 900 completion tokens and about six seconds per
insight; Groq 429s are retried with jittered backoff that honours
`Retry-After`.

### What the analyst is not allowed to do

* **It cannot overwrite collected text.** `summary` stays the publisher's own
  excerpt. The model's prose goes in `why_it_matters`.
* **It cannot state a figure as fact.** The estimate is a direction plus a
  magnitude band; a percentage range appears only when the article carried
  figures to support one, and `unquantifiable` is an accepted answer the
  prompt asks for by name. Every estimate carries its assumptions, which the
  schema requires to be non-empty.
* **It cannot act.** It goes through `complete`, which never puts a `tools`
  or `tool_choice` field in its payload -- the tool-calling path is a
  different method and is never handed publisher text. An RSS summary is
  whatever the publisher put in it, so the model reading one is given no
  capability, its input is fenced in `<article>` tags, and the reply is
  validated against a Pydantic model before anything is stored.
* **It cannot take the run down.** A failed or invalid reply is logged and
  skipped; `producer` stays `rules-1`, so the next run retries that insight.

Bump `PRODUCER` in `app/pipeline/analyst.py` after a prompt change to
re-analyse everything.

## Industries, projects and competitors

The platform is not construction-only. `category_key` is a config-driven key
validated against YAML, and `backend/config/categories/` now ships **twelve**
industries — construction, transport, manufacturing, fuel, food, education,
retail, agriculture, automotive, healthcare, technology and import/export.
Adding one is a YAML file; no Python and no migration.

Project announcements are extracted from collected news into a **shared**
`project_announcements` table, and each registered business gets its own
private `project_impacts` row saying what that project means for it. The same
refinery upgrade reads as *mixed* for a fuel trader and *neutral* for a
builder, from one stored fact.

Competitors are **named by their owner, never guessed** — sharing an industry
does not make two firms rivals. Once named, every collected article is
searched for them and each mention is kept with its publisher, link and date.

`docs/INDUSTRIES_AND_PROJECTS.md` has the detail, including why automated
competitor discovery is deliberately absent.

## Construction prices

Material and machinery prices live in their own append-only pair of tables
(`material_products`, `material_prices`) rather than in `market_indicators`,
because a cement rate only means something with its brand, bag size and city
attached — a single daily scalar would average those away.

```bash
cd backend
.venv/Scripts/python scripts/pipeline.py                 # prices run in the pipeline
.venv/Scripts/python scripts/pipeline.py --skip-prices   # skip them
```

Every observation records what kind of claim it is (a mill's list rate, an
aggregator's observed band, a government schedule rate), who the source
itself credits, and how it compares with the previous observation of the
**same** brand, specification, unit and city: absolute difference, percent
change, and a movement of increased / decreased / unchanged / new record.
History is never overwritten, and re-reading an unchanged page stores
nothing.

Four of the fifty-eight supplied sources publish machine-readable rates.
`docs/CONSTRUCTION_PRICES.md` lists all fifty-eight and what each one
actually serves — including the machinery site whose "prices" are a single
template default repeated across every listing, which is registered and
deliberately disabled rather than ingested.

### Adding a data source

Append to `backend/config/sources.yaml`, then `scripts/ingest.py --sync`.
Read `docs/SOURCES.md` first — it records the robots.txt and terms position
for every source, and the rules a new one has to satisfy.

### Adding an industry

Add `backend/config/categories/<key>.yaml`. Nothing in code enumerates
categories. A malformed file stops the process at startup and names itself.

## Running tests

```bash
# Unit tests — no database needed
cd backend && .venv/Scripts/python -m pytest -m "not needs_db"

# Everything, including integration tests
docker compose run --rm api pytest
```

Integration tests skip with a clear message when PostgreSQL is not reachable, so the
unit suite stays usable without Docker.

## Layout

```
backend/
  app/
    api/v1/      auth, ai (incl. ask), businesses, catalog, intelligence
                 (incl. search), impact, prices, projects, social, watch
    catalog/     YAML loaders + schemas (categories, regions, sources)
    core/        config, security (argon2/JWT/CSRF), crypto, logging, rate limits
    db/models/   SQLAlchemy 2.x - 40 tables
    ingest/      http (the only outbound path), robots, rss, pipeline
      collectors/  fx (live), sbp (blocked), ppra (live)
    intelligence/ the Groq layer: profile, onboarding, config, tools,
                 orchestrator, ask (the analyst), search, watchlist, alerting
    matching/    keywords, geography, tagger, business_events (the event
                 taxonomy), credibility, textsearch, dedupe, relevance
    pipeline/    insights, opportunities, analyst, projects, competitors
    providers/   swappable backends: llm/ (two paths, one tool-enabled), storage/
    scheduler/   job runner; advisory lock on PostgreSQL
    seed/        plans, indicator definitions
  config/        categories/*.yaml, regions.yaml, sources.yaml,
                 event_taxonomy.yaml, social.yaml
  scripts/       init_local_db, ingest, pipeline, run_intelligence,
                 intelligence_demo, create_user, gen_secrets
  alembic/       migrations 0001-0014
  tests/         unit/ (no database) - integration/ (needs PostgreSQL)
frontend/
  src/app/       dashboard, intelligence, search, ask, impact, alerts,
                 projects, competitors, prices, trends, reports, social,
                 profile, settings, onboarding (assistant or form),
                 login, signup
  src/components/ app-shell (sidebar + guards), intelligence (cards, charts),
                 search (results + facets), analyst (facts vs estimates),
                 alert-rules, watchlist, ai-chat (onboarding thread),
                 findings (facts vs reading)
  src/lib/       API client (in-memory access token, single-flight refresh)
infra/postgres/  extension bootstrap
docs/SOURCES.md  every source, its terms, and what we store
```

## Design decisions worth knowing

**Tokens.** A short-lived JWT access token is returned in the response body and held
in a JavaScript variable — never `localStorage`, which XSS can read. The refresh
token is opaque (not a JWT, so it can be revoked), stored as a SHA-256 digest, and
sent as an httpOnly cookie scoped to `/api/v1/auth`.

**Refresh rotation.** Every refresh issues a new token and revokes the old one.
Presenting an already-rotated token means the cookie leaked, so every session for
that account is revoked and the event is audited. The frontend single-flights its
refresh calls — two parallel refreshes would otherwise look like theft and log the
user out of their own session.

**CSRF.** Only the cookie-authenticated endpoints (`/refresh`, `/logout`) need it,
via double-submit: a script-readable `mp_csrf` cookie echoed in an `X-CSRF-Token`
header. Bearer-authenticated endpoints are not CSRF-reachable.

**Encryption.** Envelope encryption with AES-256-GCM: a random data key per record,
wrapped by a key-encryption key from the environment. `KeyProvider` is the seam for
AWS KMS. Keys are versioned, so rotation needs no migration. Encrypted values can be
bound to a context with AAD, making a row copied into another tenant fail to decrypt
rather than leak.

**What is *not* encrypted, deliberately.** Uploaded financial files and the original
rows are encrypted; the normalised numeric metrics are not. Encrypting those would
make `SUM`, filters and comparisons impossible in SQL, which is exactly what the
later analysis features need. The sensitive artefact is protected; the derived
number stays usable.

**Tenant isolation.** `get_current_business` is the single chokepoint — it loads a
business scoped to the authenticated owner, and every business-owned query filters
on what it returns, never on an id taken from the request. A business owned by
someone else returns 404 rather than 403, since 403 would confirm the id exists.
The isolation test suite lands in phase 3, before the features that depend on it.

**Schema drift.** The initial migration is hand-written, so a unit test renders DDL
from both the models and the migration (offline, no database) and fails if they
disagree. Drift breaks the build instead of production.

**Scheduler.** Its own container, not a thread inside the API: APScheduler in the
API would fire every job once per uvicorn worker. It also takes a Postgres advisory
lock, so a second copy exits instead of double-running ingestion.

## Categories

Categories are config, not code. Each file in `backend/config/categories/` defines
one: sub-categories, cost inputs with English and Urdu keywords, organisations to
watch, and event types. Adding a category means adding a file — nothing in the
application enumerates them.

| File | Covers |
|---|---|
| `construction.yaml` | Cement, sariya, bricks, sand, APCMA, NHA, PSDP |
| `fuel.yaml` | Petrol, diesel, LPG, CNG, OGRA, PSO, OMC margins |
| `food.yaml` | Atta, sugar, ghee, pulses, PASSCO, TCP, support prices |
| `education.yaml` | Fees, textbooks, utilities, PEIRA, PSRA, boards |

`backend/config/regions.yaml` holds 7 provinces and 20 cities. A bad config stops
the process at startup rather than producing a feed that matches nothing, and
`catalog_version()` stamps every business with the config revision it was created
from.

> **The Urdu keyword lists need a native review.** Two of the eight sources publish
> in Urdu. The terms were chosen for trade-press usage, but nobody fluent has
> checked them, and the matcher is only as good as this vocabulary.

## Data sources

Seven RSS feeds, one procurement portal and one exchange-rate API, each
verified by fetching it. `docs/SOURCES.md` is the authoritative record: it
lists every source, its robots.txt and terms position, what we store, and why
two sources are deliberately not collected.

The registry itself is `backend/config/sources.yaml`.

| Source | Feeds | Policy |
|---|---|---|
| Dawn | business, home | `rss_only` |
| Business Recorder | business-finance, markets, latest-news | `rss_only` |
| The Express Tribune | business | `open` |
| The News International | business (`/rss/1/4`) | `open` |
| PPRA (e-procurement) | active tenders | public notice board |
| exchangerate-api.com | USD/PKR | key-less API |

**What is stored.** Headline, the publisher's own RSS summary, the link and
the publication date. **Article bodies are not stored** for any source. That
is enforced in config validation, not by convention.

### Publisher terms - read before launch

Dawn and Business Recorder both `Disallow: /` for a named list of AI-training
crawlers (`ClaudeBot`, `GPTBot`, `anthropic-ai`, `CCBot`, ...) under the
comment "No AI training". `MarketPulseBot` is not in that list, and the feed
paths are permitted to `User-agent: *`, so polling them is compliant with the
file as written - but both publishers have signalled they do not want AI use
of their content.

Compliance with the letter of a robots file is not consent. **Get written
permission before charging money for this.** Full details in
`docs/SOURCES.md`.

## Two classification axes

A story is filed twice, and the second filing is what makes the archive
searchable across the business.

**Industry** comes from `config/categories/*.yaml` and answers *whose news is
this*. **Business event** comes from `config/event_taxonomy.yaml` and answers
*what kind of thing happened* — 37 types in seven groups, benchmarked against
Contify's published 76 and cut to what this platform can actually detect from
a headline plus a short publisher summary.

The second axis exists because the first one cannot be searched across. The
same price move is `input_price_change` under construction,
`commodity_price_change` under agriculture and `fuel_price_change` under fuel:
three names for one concept, and no way to ask for all of them. Every industry
event type now declares which business event it is an instance of, and the
loader refuses to start if one does not, so the two axes cannot drift apart.

```
                        industry axis          business-event axis
  "OGRA raises diesel"  fuel                   energy_cost_change
  "Cement bag up Rs30"  construction           input_price_change
  "Mills shut on gas"   manufacturing          facility_shutdown
  "NHA awards contract" construction           tender_or_contract
```

Twelve of the 37 types are named by no industry file at all — a contract
award, an acquisition, a results announcement, a recall — and are reached by
a second scanner built from the taxonomy's own phrases. A story the
classifier cannot place is left null rather than filed under a catch-all,
because a catch-all would be the largest bucket inside a week and would read
as a classification.

The axis is what makes three things expressible that were not before: a
cross-industry search facet, an alert rule that says "any supply disruption",
and a dashboard count that is not per-industry.

## Where a claim comes from

Every source carries a declared `tier` in `config/sources.yaml` —
`official`, `wire`, `national`, `trade` or `aggregator` — and the field is
required with no default, because the one thing a default would buy is not
having to decide.

Credibility is reported as **two numbers, never one**. *Authority* is the
tier and does not move. *Reliability* is measured from the collector's own
record: has this feed been delivering. A regulator whose site has returned
500s for a week is still the authority on its own notifications and is
currently not answering, and a reader deciding whether thin coverage means
"nothing happened" or "we lost the feed" needs the second number on its own.
They are combined only for ranking, and an outage can cost a source at most
0.35 — so a week of failures at FBR never makes a re-posting site the better
source for a tax notice.

## What is and is not built

| Area | State |
|---|---|
| Auth, onboarding, tenant isolation | **Done** |
| Ingestion: robots, feeds, dedupe, fetch logging | **Done** |
| Tagging, geography gate, consolidation, relevance | **Done** |
| Opportunities (PPRA), market indicators | **Done** |
| Intelligence API and the signed-in UI | **Done** |
| Scheduler (collection / indicators / opportunities / analysis / intelligence / social / forecast scoring) | **Done** |
| AI analyst (why-it-matters, actions, impact estimate) | **Done** |
| Conversational onboarding + business profile | **Done** |
| Per-business intelligence configuration (versioned) | **Done** |
| Controlled tool calling (9 functions, audited) | **Done** |
| Personalised findings with source verification | **Done** — thin where the archive is thin |
| Official sources (`kind: listing`) | **Partial** — 2 of 10; see `docs/SOURCES.md` |
| Construction prices + movement history | **Partial** — 4 of 58 sources; see `docs/CONSTRUCTION_PRICES.md` |
| Multi-industry catalog (12 industries) | **Done** |
| Project announcements + per-business impact | **Done** |
| Competitor tracking (manual + mention matching) | **Done** — no auto-discovery; see `docs/INDUSTRIES_AND_PROJECTS.md` |
| Competitor intelligence | Not started |
| Embeddings, what-if analysis | Not started |
| In-app alerts from high-impact findings | **Done** |
| Business-event taxonomy (37 cross-industry event types) | **Done** — the second classification axis; `config/event_taxonomy.yaml` |
| Source credibility (declared tier + measured delivery) | **Done** |
| Historical search with facets, over both axes | **Done** |
| Watchlist: owner-defined competitors, suppliers, customers, keywords | **Done** |
| Server-side alert rules and an alert inbox | **Done** — in-app; no email or WhatsApp provider exists |
| AI business analyst (ask a question, cited answer) | **Done** — needs a model; facts and estimates returned apart |
| Business impact & forecasting (financial, supply chain, per-event) | **Done** |
| Forecast accuracy tracking (predictions scored against collected prices) | **Partial** — only inputs with a price collector can be scored; construction today |
| Social intelligence (Mastodon, site RSS, licensed search) | **Done** — 2 of 11 platforms permit it; see `docs/SOCIAL_SOURCES.md` |
| Daily recommendations, alert *delivery* (email/WhatsApp) | Not started |
| Payments | Not started |

`IMPLEMENTATION.md` has the detail, the measured results of a real pipeline
run, and an explicit list of known limitations.

## Production configuration

`ENVIRONMENT=production` turns the settings model into a startup gate. Each
of the following is a one-line mistake on its own, and the point of checking
them together at boot is that a deployment fails loudly instead of running
wrong:

| Refused in production | Why |
|---|---|
| `COOKIE_SECURE=false` | The refresh cookie carries a live session and would be sent in clear. |
| A non-`https://` or localhost `FRONTEND_ORIGIN` | CORS runs with credentials, so the origin is a grant of session access. |
| `RATE_LIMIT_BACKEND=memory` | Counters are per process, so N workers enforce N times the limit. |
| `DATABASE_URL_OVERRIDE` set | A local escape hatch that must not survive a deploy. |
| Placeholder `POSTGRES_PASSWORD` / `JWT_SECRET` | Straight out of `.env.example`. |
| A repeated-byte `ENCRYPTION_KEYS` entry | A test fixture that escaped. |
| `LOG_LEVEL=DEBUG` | Logs request internals. |

Every problem is reported at once rather than one restart at a time.

Two more settings matter once there is a proxy in front of the API:

- `TRUSTED_PROXY_HOPS` — how many reverse proxies sit in front. `X-Forwarded-For`
  is client-controlled, so with the default `0` it is ignored entirely and the
  direct peer is the client. Behind one load balancer, set `1`; otherwise every
  request shares the proxy's address and the rate limiter becomes one global
  bucket.
- `FORWARDED_ALLOW_IPS` — which peer may set forwarded headers at all. Keep it
  to the proxy's address; `*` trusts anyone who can reach the container.

## Security checklist

- [x] argon2id password hashing, transparent rehash on parameter upgrade
- [x] Short-lived JWT access tokens; opaque, rotating, revocable refresh tokens
- [x] Refresh-token reuse detection revoking every session
- [x] CSRF double-submit on cookie-authenticated endpoints
- [x] AES-256-GCM envelope encryption with versioned keys behind a KMS-ready interface
- [x] Secrets from environment only; `.env` gitignored, `.env.example` has placeholders
- [x] Rate limiting on auth endpoints, shared across workers via Postgres
- [x] Refresh rotation claimed atomically; a concurrent request is told apart
      from a replay by overlap, not by a grace window
- [x] CORS restricted to one origin; security headers on API and frontend
- [x] Audit log for signup, login, failures, refresh, reuse, logout
- [x] Log redaction filter for passwords, tokens and bearer headers
- [x] Pinned dependencies; `pip-audit` and `npm audit` wired into `make audit`
- [x] Tenant isolation test suite, including every AI route
- [x] AI tool calls validated against a registry; no model output reaches SQL
- [x] Findings verified against a retrieval ledger; an uncited source is refused
- [x] Revenue answers sealed with AES-256-GCM, AAD-bound to the business
- [x] Every AI tool call recorded with its arguments and result count
- [x] Social collection gated by a registry *and* robots.txt; a refusal disables the watch
- [x] No platform collected against its terms; unavailable ones explained, not faked
- [x] No engagement metrics collected or storable; asserted by test
- [x] Outbound SSRF guard: scheme and port allowlists, private/metadata
      address blocking on every resolved record, and every redirect hop
      re-validated before it is connected to
- [x] Response size cap enforced while streaming, not after buffering
- [x] `ENVIRONMENT=production` refuses development defaults at startup
- [ ] Upload limits, MIME/extension checks, zip-bomb protection — phase 6
