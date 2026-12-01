# Architecture

How Market Pulse is put together, and why. For *what is built versus what is
not*, read `IMPLEMENTATION.md`. For the publisher and licensing position on
each data source, read `docs/SOURCES.md`.

---

## The shape of the thing

```
                 config/*.yaml  (categories, regions, sources)
                        │  validated at startup; a bad file stops the process
                        ▼
  RSS / HTML / JSON ─► ingest ─► articles ─► tagger ─► events ─► insights
   (7 feeds, PPRA,      │                      │                   │
    exchange rate)      │                      │                   ▼
                        │                      │            insight_matches
                        ▼                      ▼                   │
                   fetch_log             event_categories          ▼
                                         event_inputs          FastAPI  ─►  Next.js
                                                                   │
  indicator collectors ─────────────────► market_indicators ───────┘
                                          indicator_values
```

Everything downstream of `articles` is derived and can be rebuilt by deleting
it and re-running the pipeline. `articles` is the only thing that cannot be
recovered, because it is a point-in-time copy of what a publisher syndicated.

---

## Frontend

Next.js 16 (App Router), TypeScript, Tailwind v4, no runtime dependencies
beyond React. Rendering is client-side for every signed-in page: the access
token lives in a module variable and is never written to `localStorage` or a
cookie, so there is nothing for a server render to authenticate with and
nothing for an XSS to steal. The one thing the server does read is the theme
cookie, which carries a display preference and no identity.

| Path | Purpose |
|---|---|
| `src/app/dashboard` | Executive overview: what needs a decision, then the standing picture |
| `src/app/intelligence` | The central feed — matched coverage and agent findings on two tabs |
| `src/app/search` | The archive, filterable on both classification axes plus geography, time and publisher |
| `src/app/ask` | The analyst: a question, and an answer split into what the sources said and what it inferred |
| `src/app/social` | Social findings, and every platform's status with its reason |
| `src/app/competitors` | Tracked rivals, their coverage, and model-suggested names awaiting a decision |
| `src/app/projects` | Announcements and tenders, in a list or on a map |
| `src/app/prices` | Rate table, comparisons and the full stored history per product |
| `src/app/trends` | Measured indicators, coverage volume, and the watchlist behind both |
| `src/app/reports` | Seven briefings, generated in the browser and printable to PDF |
| `src/app/alerts` | Two tabs: server-side rules with their inbox and the watchlist, and the original browser-local thresholded view |
| `src/app/profile` | The business profile, framed as the matching input, and editable |
| `src/app/settings` | Monitoring runs, collection sources, social watches, appearance, account |
| `src/app/onboarding` | The assistant, with the four-step wizard one click away |

`/feed`, `/opportunities`, `/risks`, `/market`, `/sources` and `/ai` are kept
as routes that forward to where their content now lives, so existing links and
bookmarks keep working.

### The shared layers

`components/app-shell.tsx` holds the sidebar, the top bar and the two guards
every signed-in page needs — no session redirects to `/login`, no business
redirects to `/onboarding` — so a new page cannot forget them.

`lib/workspace.tsx` loads the business, dashboard, AI status, configuration,
social status and the price and project summaries once, above every page, and
shares them through context. Before it existed, four pages each re-requested
the same endpoints on mount. It also derives the `Capabilities` the navigation
uses to decide which sections apply to this business: a section with nothing
pointing at it drops into a collapsed "Not monitored" group rather than
disappearing, because a route that silently vanishes leaves a reader who
expected it with nothing to find.

`lib/use-async.ts` is the one request hook. Its `loading` and `refreshing`
states are *derived* by comparing the key of the last settled result against
the key this render wants, rather than being set from inside the effect: a
populated panel dims on a refetch instead of blanking, and no dependency
change costs an extra render pass.

`components/intelligence.tsx` holds the rendering rules that the product's
honesty depends on: `origin !== "live"` is badged, evidence links are rendered
for every item, "Why this?" expands the stored match reasons, and an indicator
with no collector renders as "Integration pending" rather than as an empty
chart. `AnalysisBlock` is the boundary marker — everything above it was
collected from a named publisher, everything inside it was written by a model.

### The CSP needs a nonce, so it lives in middleware

The App Router inlines three scripts into every document — the Turbopack
bootstrap and two `self.__next_f.push(...)` calls carrying the RSC payload.
A static `script-src 'self'` blocks all three, and the failure mode is not a
degraded page: nothing hydrates, so nothing on it is interactive.
Development hid it, because the dev branch of the old policy allowed
`'unsafe-inline'`.

`src/middleware.ts` mints a nonce per request, sets it on both the request
and the response `Content-Security-Policy` header, and Next stamps it onto
every script tag it emits. The policy is set there and nowhere else: a
browser enforces every CSP header it receives rather than merging them, so a
second static copy in `next.config.ts` would re-block exactly the scripts the
nonce allows. The headers that need no per-request value stay in the static
config, where they also cover static assets.

### Two themes, one token layer

Every colour resolves to a variable in `app/globals.css`, so dark mode is a
redefinition rather than a second set of components. The choice is stored in a
readable cookie and stamped onto `<html>` by the root layout during the server
render. That is what avoids a flash without the blocking inline `<script>` the
usual trick needs — which this app's CSP (`script-src 'self'`, no
`unsafe-inline` in production) would refuse outright.

The cookie name lives in `lib/theme-cookie.ts`, deliberately outside the
`"use client"` module: across the RSC boundary every export of a client module
becomes a client reference, so a server component importing the constant from
there would read a cookie named after a proxy.

### Why no chart library

`components/charts/` is five files of hand-drawn SVG: a time-series chart with
a crosshair and range filter, horizontal bars, stacked bars, sparklines, and a
marker map. Together they are smaller than the loader a charting package would
ship, and they carry the behaviour this data actually needs — a gap in
collection drawn as a gap rather than interpolated across, a single
observation drawn as a dot rather than as an empty panel, and a flat series
given a band so it does not collapse onto one pixel. A library would have been
weight for behaviour we would then have had to configure back in.

The map is a coarse national outline with the catalog's real city
coordinates, captioned as approximate. Markers are area-proportional, and a
city the data never mentions has no marker.

---

## Backend

Python 3.12, FastAPI, SQLAlchemy 2.x, Pydantic v2.

```
app/
  api/v1/        auth, ai (incl. ask), businesses, catalog, intelligence
                 (incl. search), impact, prices, projects, social, watch
  catalog/       YAML loaders + schemas (categories, regions, sources)
  core/          settings, security, crypto, logging, rate limiting, deps
  db/models/     44 tables
  ingest/        http, robots, rss, pipeline, collectors/
  matching/      keywords, geography, tagger, business_events, credibility,
                 textsearch, dedupe, relevance
  intelligence/  the Groq layer: profile, onboarding, config, tools,
                 orchestrator, ask, search, watchlist, alerting
  social/        compliant social collection: base, connectors, watches, collect, analyse
  pipeline/      insights, opportunities, analyst, projects, competitors
  providers/     swappable backends: llm/, competitors/, storage/
  scheduler/     APScheduler runner
  schemas/       request/response models
  seed/          plans, indicator definitions
```

### Configuration is data, not code

Categories, regions and sources are YAML. Nothing in Python enumerates them —
adding an industry means adding `config/categories/<key>.yaml`. The loaders
validate on first read and raise `CatalogError` naming the offending file, so
a typo stops the process at startup instead of producing a feed that silently
matches nothing.

Two validations in particular exist because the failure would otherwise be
invisible:

* a `foreign_marker` that collides with a Pakistani place is rejected, because
  listing "Hyderabad" as foreign would silently delete domestic coverage;
* a source with `publisher_policy: rss_only` may not set `store_full_text`,
  so the policy cannot be defeated by editing one line of YAML.

---

## Data ingestion

### One outbound HTTP path

`app/ingest/http.py` is the only place the application makes outbound
requests. It enforces, for every caller: an identifying user agent, a
robots.txt check, a per-host delay, conditional requests, a response size cap,
and backoff that honours `Retry-After`. A collector cannot opt out.

`app/ingest/robots.py` follows RFC 9309: 2xx parses and obeys, 4xx means no
rules published so everything is allowed, and 5xx or a network failure blocks
the host for a cooling-off period. A 200 response whose body is HTML is
treated as unavailable — a WAF error page parses as an empty rule set, which
would otherwise read as "allow everything".

### Feeds

`poll_source` is transaction-bounded and always leaves a `fetch_log` row,
successful or not, so a source that stops producing is a query rather than a
guess. Articles deduplicate on `url_hash` (sha256 of the canonicalised URL)
and then on `content_hash`. Each insert takes a savepoint, so losing a race on
the unique index discards one row instead of the whole batch.

### Collectors

`app/ingest/collectors/` holds non-feed sources behind one interface: a
function that takes the HTTP client and returns `Observation`s, plus a
`CollectorSpec` saying whether it can currently run. `record()` is the only
thing that writes, and it flips `is_live` only after a real observation has
been stored — so the UI never promises a chart it cannot draw.

---

## Matching and analysis

The pipeline is rule-based and every number it produces is explainable. That
is a deliberate constraint, not a placeholder: the product's claim is that a
user can check it.

**`matching/keywords.py`** compiles every catalog term into one alternation
regex. Matches must be standalone, so "sand" does not match "thousand".

**`matching/geography.py`** drops foreign stories before scoring. Every source
is a Pakistani outlet carrying world news, and the commodity vocabulary is
identical, so a Spanish general strike scores as a construction story on the
word "housing". A story is foreign when a marker appears in the *headline* and
nothing Pakistani appears anywhere — asymmetric so that "Oman to supply
petroleum products to PSO" is kept.

**`matching/tagger.py`** scores an article per category and applies the gate
that keeps the feed usable: a category is assigned only when the article names
the industry or a sector-specific entity, or mentions two different inputs.
Cross-sector bodies (the Bureau of Statistics, the Competition Commission)
carry `cross_sector: true` and contribute score without deciding membership,
because a PBS release about textile exports is not food news.

**`matching/dedupe.py`** decides whether two headlines describe one event.
Fuzzy similarity alone is unsafe here: *"Govt cuts petrol price by Rs3"* and
*"Govt raises petrol price by Rs8"* score 80.4, against 85.2 for a genuine
duplicate pair. Five points do not separate "fell" from "rose", so the
**figures decide first** — if both headlines quote amounts and share none,
they are different events whatever the prose similarity.

**`pipeline/insights.py`** turns events into the items users read, folding
multiple write-ups of one event into a single insight that carries every
source. Candidates are narrowed by industry and time but deliberately *not*
by insight category, because classification depends on which phrase a given
publisher happened to use.

**`pipeline/opportunities.py`** requires a tender's *title* to name a tracked
input. The buyer is who is spending, not what is being bought — scoring the
organisation matched office stationery to fuel because the buyer was the
Atomic *Energy* Commission.

**`matching/business_events.py`** files a story a second time, on an axis
that crosses industries. See below.

**`matching/relevance.py`** scores insight against business profile. Industry
is a hard gate; inputs, regions and impact are weights, and a watched topic
is a fourth weight. Every match stores its reasons, and the API returns them.

The gate has exactly one exception, added with the watchlist: a watch topic
that **names a specific organisation** and appears in the **headline** carries
a story past it. Naming a company is an instruction, not a heuristic — the
gate exists because the catalog's vocabulary is generic enough to be
accidental ("crush" is an aggregate and a cricket result), and "Attock
Refinery" is neither. Requiring the headline is what keeps the exception
narrow: a company named in passing in a summary is how a feed fills with
stories that merely mention someone. A keyword or topic watch never crosses
the gate; it only adds weight inside the industry.

---

## Two classification axes

`config/categories/*.yaml` says **whose** news a story is. `config/event_taxonomy.yaml`
says **what kind of thing happened**, and the two are orthogonal.

The second axis exists because the first cannot be searched across. The
twelve category files between them declare 72 event types, and they are
largely synonyms: `input_price_change` in construction,
`commodity_price_change` in agriculture, `fuel_price_change` in fuel and
`price_revision` in retail are four keys for one concept, none of which can
be filtered on over the whole archive. Before the second axis, "show me every
supply disruption" and "alert me on any price notification" could not be
expressed at all.

The taxonomy has 37 types in seven groups. It is shorter than Contify's
published 76 on purpose: a type belongs here only if it is detectable from
what this platform actually stores — a headline plus roughly 300 characters
of publisher summary, or a notice board's row text. Patent filings, insider
trading and executive compensation depend on filings we do not collect, and
listing them would produce a filter that is always empty, which reads as
"this never happens in Pakistan" rather than as "we cannot see it". The
schema enforces the rule: a type with no detection phrase fails at load.

### How a story is placed

Two routes, tried in that order, and the row records which answered.

1. **The industry mapping.** Every category event type now declares a
   `taxonomy:` key, written by hand against that industry's own vocabulary.
   Where it fires it is the better answer. `catalog/events.py` refuses to
   start if a declaration is missing or points at a key that does not exist,
   because that failure is otherwise invisible: the story would classify
   under its industry and silently vanish from every cross-industry filter.
2. **The taxonomy's own phrases.** An article that matched an industry but
   none of its event vocabulary — common for background pieces — gets a
   second scan from a separate compiled alternation. This is what reaches the
   twelve types no industry file names: a contract award, an acquisition, a
   results announcement, a recall.

`events.event_taxonomy_evidence` stores the route and the matching phrases,
so "why is this filed as a supply shortage?" is answerable from the row.
The key is **copied onto `insights`** rather than joined through `event_id`,
because that column is nullable and is cleared when an event is deleted, and
a consolidated insight absorbs several events while keeping one `event_id`.

A story neither route can place is left **null**, not filed under a
catch-all. A catch-all would be the largest bucket inside a week and would
read as a classification. Measured on a live run: 54 of 135 events placed,
29 by the mapping and 25 by the scanner.

### Where the credibility number comes from

`matching/credibility.py` keeps two things apart that a single score would
conflate.

**Authority** is declared in `config/sources.yaml` as a `tier` — `official`,
`wire`, `national`, `trade`, `aggregator` — and does not change. A
fortnightly OGRA notification is the primary record of that price; a
newspaper's write-up is a report of the record; an aggregator's re-post is
neither. The field is required per source with no default, because the only
thing a default would buy is not having to decide.

**Reliability** is measured from the `sources` row the collector maintains:
is this feed delivering. They are reported as two numbers because the
question a reader actually has — "is coverage thin because nothing happened,
or because we lost the feed?" — can only be answered by seeing the second one
alone. They combine only for ranking, and reliability can cost at most 0.35,
so a week of 500s from a regulator never makes a re-posting site the better
source for its notices.

Nothing here reads an article. It answers "whose word is this?", which is a
question the stored data can answer, and not "is this true", which it cannot.

---

## Search, and the two scopes

`intelligence/search.py` answers the question the feed cannot: *what has
happened, and who said so*, over everything collected rather than over what
is new and matched.

`matching/textsearch.py` was lifted out of the agent's tool registry so both
callers share it. That is the point rather than tidiness: a query typed into
the search box and the identical query the agent issues on the user's behalf
must return the same rows, and two copies of a ranking rule drift.

One query, then Python. The candidate pool is fetched with the filters SQL
can do portably — scope, text, dates — and regions, commodities, source tier
and all six facet counts are computed over that pool in memory. The
alternative was eight round trips that could disagree with each other. The
cost is `POOL_LIMIT`, and a query that exceeds it says so.

Facets are **leave-one-out**: the count beside a value is what you get if you
add it to the filters already applied. Counting with the filter still applied
gives every unselected value zero; counting with no filters promises rows the
other filters exclude. Neither is the number the reader is reading.

Three awkward outcomes are reported rather than smoothed:
`truncated_by_relevance` when the score cliff cut a text search short,
`pool_exhausted` when more matched than one search reads, and `market_total`
when a personalised search found nothing but the market archive did not.
That last one is the most useful: *nothing happened* and *nothing reached
you* look identical, and only the second is something the reader can fix.

---

## Alerting

`alerts` is written by three independent producers — the monitoring agent,
the social reader, and now a rule engine — and read as one inbox, because an
owner wants one place to look. `alert_deliveries` is a separate table rather
than columns on `alerts` for exactly that reason: only the third producer has
a rule behind it, and nullable columns on the shared table would invite the
other two to fill them with something plausible.

`alert_rules` holds every filter as a list, and **an empty list does not
filter**. That is the only reading under which a rule created with nothing
filled in does something useful, and it is why `max_per_day` sits on the same
form: a rule with no filters is "everything at or above this impact", which
is a reasonable thing to want and an unreasonable thing to leave uncapped.

A pass is **idempotent without a watermark**. It evaluates matches from the
last seven days that have no alert row for this (business, insight) pair. A
watermark that advances past a crash loses the gap silently and one that does
not advance replays it; keying on the alert's own existence makes a re-run
cost a query and produce nothing. One insight yields at most one alert, and
the daily cap is counted from `alerts` rather than from a counter, so
clearing a counter cannot defeat it.

---

## The analyst, asked a question

`intelligence/ask.py` reuses `orchestrator.plan_and_retrieve` unchanged, with
a different prompt. That is the design: the tool registry, the tenant filter
that is not a parameter, the Pydantic validation, the withheld write tool and
the retrieval ledger are the same code on both paths, so an answer cannot
reach a row the monitoring agent could not reach.

What is new is the shape of the answer, and it is deliberately not prose.

**Facts and estimates are separate fields.** A fact is attributed to a
retrieved row and carries that row's URL; an estimate is the model's own
inference and carries its reasoning and assumptions. They travel as two
arrays and render as two visually distinct blocks. Interleaving them would
read better and would remove the only thing that lets a reader judge either —
the same reason `intelligence_findings` splits collected columns from written
ones.

**A citation the run did not retrieve is dropped**, and the count is
returned so a stripped answer is visible as one. If every citation fails
verification the answer is withheld rather than served with a caveat.

**An empty ledger never reaches the model.** When retrieval finds nothing,
the endpoint answers from code. A model asked to answer with no evidence will
answer from its training, and the result is indistinguishable from
intelligence.

**History replays prose, not citations.** A claim has to be supported by what
*this* question retrieved; replaying earlier citations would let an answer
inherit a source the current run never saw, which is precisely what the
ledger exists to prevent.

---

## Database

PostgreSQL 16 with `vector`, `citext` and `pg_trgm`. 52 tables; migrations
`0001` to `0014` under Alembic.

`Insight` is one table behind opportunities, risks, cost changes and
regulatory updates. They differ by `category` and by which optional columns
are filled, so a UI tab is a filtered query rather than a parallel pipeline.

Insights are market-wide and shared between tenants — a petrol notification is
the same fact for everyone. What is private is *which* insights reached a
business and why, which is exactly what `insight_matches` holds.

### Postgres-only types with SQLite variants

`db/base.py` defines `UUIDType`, `CITextType`, `JSONBType`, `text_array()` and
`vector_column()`. PostgreSQL DDL is unchanged; the variant applies only on
SQLite, which lets the whole pipeline run locally without Docker. What the
variants do *not* reproduce is the operators — no GIN containment, no vector
distance — so queries needing those are written portably or guarded.

`tests/unit/test_schema_matches_models.py` renders DDL from both the models
and the migrations and diffs them, so a hand-written migration cannot silently
diverge.

---

## AI processing

Groq is the orchestration layer. One key, one client, five uses: the
onboarding assistant, the configuration builder, the market analyst, project
extraction, and the per-business monitoring agent. `providers/llm/` is still
the only place an outbound inference request is made, and it is still not
Groq-specific — the base URL, key and model come from settings.

```
 registration
      │
      ▼
 conversational onboarding ──► business_profiles ──► intelligence_configs
 (app/intelligence/onboarding)   (what they said)      (what to watch, versioned)
      │                                                      │
      ▼                                                      ▼
  businesses + business_regions + business_inputs      monitoring agent
  (catalog keys, so the existing matcher runs)       (app/intelligence/orchestrator)
                                                             │
                                        plan ──► tools ──► rows ──► analyse
                                                             │
                                                   intelligence_findings
                                                   + ai_tool_calls (audit)
                                                   + alerts (in-app)
```

### Two paths, two sets of rules

`LLMClient` has exactly two entry points, and the difference between them is a
security boundary rather than a convenience.

`complete` **reads untrusted text and gets no tools.** Every step that touches
a publisher's words — the analyst, project extraction, the final analysis of
retrieved rows — goes through it. No `tools` field is ever put in its payload,
`response_format` is always `json_schema` with `strict: true`, and the reply is
validated into a Pydantic model before anything is stored.

`complete_with_tools` **may request functions but is not handed scraped text.**
It sees the tenant's own profile and configuration — material the owner wrote
about themselves — and decides which backend functions to ask for. It executes
nothing: it returns a name and an argument string, and the registry does the
rest.

### The tool registry

`app/intelligence/tools.py` holds nine functions: `search_news`,
`search_commodity_prices`, `search_government_notifications`,
`search_projects`, `search_competitors`, `search_tenders`,
`get_historical_prices`, `get_business_profile` and
`save_intelligence_findings`. There is no path from model output to SQL text.
Five properties are enforced in code, not in the prompt:

* **The tenant is not a parameter.** Every query filters on the business the
  caller resolved from the access token or the scheduler's own loop. No tool
  accepts a business id, and a test asserts none ever grows one.
* **An unknown name is refused**, with the list of real names returned so the
  model can correct itself.
* **Arguments are validated by Pydantic with `extra="forbid"`**, then clamped.
  A limit above the ceiling fails rather than being silently reduced, because
  a model that believes it filtered when it did not reasons over the wrong set.
* **Eight of the nine only read.** The ninth writes rows for the caller's own
  business.
* **Every call is recorded** in `ai_tool_calls` — name, validated arguments,
  row count, duration, and the reason for any refusal.

### The retrieval ledger

This is the part that makes "it cannot fabricate a source" a property of the
code. Every row a search returns is recorded in the run's ledger, keyed by its
canonical URL. When a finding is saved, the model supplies *only* the reading;
the headline, publisher and date are copied from the ledger entry its
`source_url` matches. A citation the run never retrieved is rejected and
counted in `findings_rejected`.

So `intelligence_findings` splits down the middle: `what_happened`,
`who_announced`, `happened_on`, `source_name`, `source_url` and `evidence` are
copied from stored rows; `why_it_matters`, `positive_impact`,
`negative_impact`, `recommended_action`, `assumptions`, `stance`,
`impact_level` and `confidence` are written by the model. The API returns them
as two separate objects and the UI renders them differently, so a reader
cannot take one for the other.

### Not industry-specific

Nothing in `app/intelligence/` names an industry. The only industry knowledge
in the system stays in `config/categories/*.yaml`, and this layer reads it:
the onboarding assistant is given the catalog and must *choose* a key from it,
the configuration builder is given the same list, and a key outside it is
dropped rather than created. A business whose industry has no file keeps
`category_key = "unmapped"`, is told so, and matches nothing until an industry
is picked — which is honest, and better than filing a software house under
manufacturing because something had to be written.

### Cost control

The monitoring agent is the expensive component, so three checks run before
any call is made: the business must have a configuration; its own monitoring
interval (chosen by the model, clamped to 6–168 hours) must have elapsed; and
something must have been collected since the last run's watermark. A pass that
stops at any of them is recorded as `skipped` with the reason, so "nothing
happened" is a query rather than an absence of evidence. Findings dedupe per
business on the canonical URL plus headline, so a second pass that retrieves
the same article does not re-pay for the analysis.

---

## Social intelligence

The hard part of this feature is not collection. It is that **most of the
platforms a business would name cannot be collected at all**, and a product
that quietly shows an empty feed for LinkedIn is lying by omission. So the
compliance position is a first-class object rather than a comment.

`config/social.yaml` lists every platform with its status, its collection
method, the basis for reading it, what it cannot see, and the date someone
last read its terms. `app/catalog/social.py` loads it and exposes
`assert_collectable`, which is called in the collector loop *before* a
connector is constructed. Three properties follow:

* A connector cannot grant itself permission, because it is not the thing
  that decides.
* `status: unavailable` with an automated `method` fails at startup. The
  contradiction that would read as permission cannot be written down.
* robots.txt is checked again underneath by `ingest/http.py`, which no
  collector can opt out of. Two independent gates must agree.

That second gate is not theoretical: YouTube was implemented, registered as
supported, and refused on the first live call because
`youtube.com/robots.txt` disallows `/feeds/videos.xml` for all agents. It is
now registered unavailable, and the connector remains in the tree,
unreachable, because the position is about robots.txt rather than the code.

### What that leaves

Two keyless sources — Mastodon hashtag timelines and ordinary site RSS — plus
search discovery behind an operator-supplied key for a licensed index.
Scraping Google or Bing result pages breaches their terms, and the official
alternatives withdrew in 2025 and 2026, so there is no SERP fallback. Reddit,
X, Facebook, Instagram, LinkedIn, TikTok and YouTube are manual-link only.
`docs/SOCIAL_SOURCES.md` has each position and its date.

### Watches are derived, not configured

`social/watches.py` turns a business's intelligence configuration into
targets: its commodities become hashtags, its competitors become search
queries. Nothing in that file names an industry, so a haulier gets
`#highspeeddiesel` and `#motorwaytollcharges` while a builder gets `#cement`
and `#sandcrush`, from the same twenty lines. A hand-added watch is marked
`manual` and survives a regeneration; a generated one is replaced.

A watch that cannot be answered is not created. A configuration section like
`regulatory_changes` holds phrases, and joining one produces
`#gstsalestaxrateadjustmentsonconstructioninputs` — a tag nobody has typed,
which returns nothing forever and reads as an absent market rather than an
unusable query.

### A prefilter in front of the model

A public hashtag stream is mostly other people's hobbies: `#bricks` on the
Fediverse is Lego and architecture photography. Paying a model to reject a
hundred of those one at a time is spending a token budget to learn nothing,
so posts are filtered first against a vocabulary built from the business —
its cities, its tracked inputs, its named competitors. Geography is the
strongest signal and gets the same gate the news tagger uses; a single
generic topic word is not enough, because the first version of this filter
cheerfully kept German traffic reports.

Measured on a live run: 127 posts collected, 27 passed the filter, 3 became
findings. The filter is a cost guard, not a relevance judgement — the model
still rejects most of what reaches it, and it is meant to.

### Findings, and what cannot be in them

`social_findings` splits collected columns from written ones exactly as the
market findings do. There is **no column anywhere for likes, shares, views or
followers**, on any table. None of the permitted interfaces supply them, a
nullable column would invite someone to fill it by guessing, and a test
asserts no such column appears. "Sentiment" is the model's reading of the
text, `unclear` is a first-class answer, and a sentiment trend is labelled as
a count of findings rather than of reactions.

## Background jobs

`app/scheduler/runner.py` runs as its own process. APScheduler inside the API
would fire every job once per uvicorn worker; here there is one process, and
on PostgreSQL it additionally holds an advisory lock so a rolling restart or a
second copy cannot double-collect.

| Job | Interval | Why |
|---|---|---|
| `collection` | 30 min | Feeds carry conditional headers; an unchanged poll is nearly free |
| `indicators` | 6 h | The exchange rate refreshes once a day |
| `opportunities` | 12 h | PPRA's notice board turns over slowly |
| `analysis` | 2 h | The market analyst and project extraction. Offset from collection so the two do not compete for the same rate limit |
| `social` | 6 h | Public social and web collection, then reading it per business. Slower because the sources are not ours and the volume needed is low |
| `intelligence` | 1 h | Ticks hourly; each business's configuration decides whether it is due, so a daily tenant is skipped 23 times out of 24 for the price of three queries |

The last two exit immediately when no model is configured, so the scheduler
still runs the whole rule-based product on its own.

All three use `max_instances=1` and `coalesce=True`: a slow run is never
overlapped, and a scheduler that was down resumes with one run rather than
replaying every missed tick.

Celery and Redis are the intended destination. `register_jobs` is the seam.

---

## API

`/api/v1`, JSON only, `Content-Security-Policy: default-src 'none'`.

| Route | Purpose |
|---|---|
| `POST /auth/signup`, `/login`, `/refresh`, `/logout` | Session lifecycle |
| `GET /catalog` | Categories, regions, inputs for onboarding |
| `POST /businesses`, `GET|PATCH /businesses/me` | The profile |
| `GET /intelligence/dashboard` | One round trip for the landing page |
| `GET /intelligence/feed` | Matched insights, filterable, paginated |
| `GET /intelligence/opportunities` | Open tenders, region filter |
| `GET /intelligence/risks` | Risks and cost changes |
| `GET /intelligence/insights/{id}` | One item; marks it read |
| `POST /intelligence/insights/{id}/dismiss` | Hide it |
| `GET /intelligence/market/indicators` | Series for this industry |
| `GET /intelligence/sources` | Collection health, with each publisher's tier and standing |
| `GET /intelligence/search` | The archive, on both axes plus geography, time and tier, in two scopes |
| `GET /catalog/event-taxonomy` | The business-event axis, for the filter bar and the rule editor |
| `POST /ai/onboarding/start`, `/message`, `/complete` | The conversational setup |
| `GET\|PATCH /ai/profile` | The conversational profile (revenue to its owner only) |
| `GET /ai/config`, `/config/history`, `POST /ai/config/regenerate` | What is monitored |
| `GET /ai/findings`, `/findings/{id}`, `POST /ai/findings/{id}/dismiss` | Personalised findings |
| `GET /ai/runs`, `/ai/tool-calls` | What the agent did, and every query it asked for |
| `POST /ai/monitor` | Run a pass now (rate limited) |
| `GET /ai/status` | Whether the layer can run, and what it has produced |
| `GET /social/platforms` | Every platform, collectable or not, with the basis and the limitation |
| `GET\|POST\|DELETE /social/watches` | What this business watches publicly |
| `GET /social/feed`, `/trends`, `/runs` | Social findings, counts, and what collection did |
| `POST /social/collect` | Collect and analyse now (rate limited) |
| `POST /ai/ask` | Ask the analyst (rate limited); facts and estimates returned apart |
| `GET\|DELETE /ai/conversations`, `/conversations/{id}` | Earlier questions and their stored citations |
| `GET\|POST\|PATCH\|DELETE /watchlist` | What this business asked to be watched, by name |
| `GET\|POST\|PUT\|DELETE /alert-rules` | Standing rules over the event axis |
| `GET /alerts`, `POST /alerts/{id}/read`, `/read-all`, `/evaluate` | The inbox, and running the rules now |

### Tenant isolation

Every personalised read joins `insight_matches` on the business resolved from
the access token. No endpoint accepts a business id. Reading another tenant's
insight by id returns **404, not 403** — a 403 would confirm the id exists,
which is itself a cross-tenant leak. `tests/unit/test_intelligence_api.py`
asserts this for read, enumerate and dismiss.

---

## Security

* argon2id password hashing with transparent rehash on parameter change
* short-lived JWT access tokens; opaque, rotating, revocable refresh tokens
* refresh-token reuse detection revokes every session for the account
* CSRF double-submit on cookie-authenticated endpoints
* AES-256-GCM envelope encryption, versioned keys, `KeyProvider` KMS seam
* rate limiting on auth endpoints, CORS pinned to one origin, security headers
* log redaction for passwords, tokens and bearer headers
* audit log across signup, login, failure, refresh, reuse, logout, profile edits
* no secret is read from code; `.env` is gitignored and `.env.example` holds
  placeholders only

---

## Deployment

`docker-compose.yml` runs four services: `db` (pgvector/pgvector:pg16), `api`
(migrations then uvicorn), `scheduler` (its own process), and `web`.

Without Docker, `backend/scripts/init_local_db.py` builds the schema from the
models into SQLite and `DATABASE_URL_OVERRIDE` points at it. That path exists
for development only — against PostgreSQL the schema must come from
`alembic upgrade head`, so that what runs in production is what was reviewed.
