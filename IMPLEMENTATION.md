# Implementation status

Last updated: 2026-11-25

What is built, what is not, and where the product would mislead someone who
assumed otherwise. Read **Known limitations** before demoing this.

For the design, see `ARCHITECTURE.md`. For every data source and its terms,
see `docs/SOURCES.md`.

---

## Verified end to end

The pipeline has been run against live sources. These are real figures from a
real run on 2026-11-25, not targets:

| Stage | Result |
|---|---|
| Feeds polled | **17 sources** (15 RSS + 2 listing), **711 articles stored** |
| Conditional requests | `dawn_home` returned **304 Not Modified** on re-poll |
| Re-poll idempotence | second pass: **0 new**, 100% duplicates |
| Official listings | FBR ticker **11 rows**, MNFSR tenders **4 rows**, parsed from HTML |
| Tagging | 711 articles → **90 tagged**, the rest correctly rejected |
| Consolidation | 90 events → **95 insights** across 6 categories |
| AI analyst | **27 insights analysed**, ~1,000 prompt + ~900 completion tokens each |
| Analyst resilience | 1 insight lost to sustained Groq 429 → logged, left at `rules-1`, retried next run |
| Opportunities | 200 tenders read → **11 relevant**, the rest ignored |
| Indicators | **USD/PKR live**; 9 still pending |
| Matching | 2 businesses × 190 insights → **59 matched items**, each with reasons |

The Groq layer has been run against the live endpoint, on 2026-11-25:

| Stage | Result |
|---|---|
| Conversational onboarding | **10 turns**, adaptive follow-ups, profile **97.6% complete**; "skip" on revenue honoured and recorded |
| Catalog mapping | free text → `transport` / `goods_transporter` / `karachi`, **confidence 0.95**, with a stored rationale |
| Configuration | **v1** generated in the same request as the business; 5 commodities, 4 departments, interval **6 h** |
| Five-industry test | 5 configurations, **mean commodity overlap 0.0** across all 10 pairs; intervals 6 / 12 / 24 h chosen per business |
| Tool calling | **6 calls** per pass, every one validated, recorded in `ai_tool_calls` with its arguments and row count |
| Source verification | a finding citing a URL the run did not retrieve is **refused**, in tests and in the handler |
| Cost | configuration ~2,500 in / ~900 out; a full monitoring pass ~14,400 in / ~1,500 out |

Driven through the browser on 2026-11-26, signup to finding, against the
running app:

| Step | Result |
|---|---|
| Signup → onboarding | lands on the assistant; the opening question costs no model call |
| First answer | one sentence → **7 fields** extracted, mapped to `transport` / `goods_transporter` at **99% confidence** |
| Follow-ups | industry-specific, and referred back to the user's own route ("competitors on the Karachi-Punjab corridor") |
| "skip" | honoured, recorded, never asked again, and shown as skipped on the profile |
| Finish setup | business created and configuration **v1** generated in the same request, 12 h interval |
| Monitoring pass | **6 tool calls, 3 rows, 1 finding, 0 rejected**, 15,924 tokens |
| Cross-sector retrieval | the agent searched `category_keys: ["fuel"]` for a **transport** business and the diesel story reached it -- the defect that made this impossible is fixed |
| The finding | Dawn's petrol/diesel notification, judged **low impact** because diesel was unchanged, with its assumption stated and the publisher, date and URL copied from the retrieved row |

Tests: **402 passing**, 18 skipped (those need PostgreSQL). `ruff` and
`ruff format` clean, `mypy --strict` clean on 105 files, `tsc --noEmit`,
`eslint` and `next build` clean.

---

## Completed

### Authentication and security
- argon2id hashing with transparent rehash; short-lived JWTs; opaque,
  rotating, revocable refresh tokens with reuse detection
- CSRF double-submit, AES-256-GCM envelope encryption with versioned keys
- rate limiting, single-origin CORS, security headers, log redaction, audit log
- **tenant isolation proven by tests** for both business data and the
  intelligence feed: one owner cannot read, enumerate or dismiss another's
  items, and an unknown id returns 404 rather than 403

### Configuration
- twelve categories (construction, transport, manufacturing, fuel, food,
  education, retail, agriculture, automotive, healthcare, technology,
  import/export), English and Urdu
- 7 provinces, 20 cities, 84 foreign-story markers
- feed registry with per-publisher policy
- validated at load; a malformed file stops the process and names itself
- adding a category or a source is a YAML change, nothing in code enumerates them

### Onboarding
- conversational assistant (see the Groq layer below), offered first
- four-step wizard; cost inputs pre-filled from config and editable. Kept, not
  deprecated: it is what the assistant falls back to when no model is
  configured, and it is the only path that needs none

### Ingestion
- single outbound HTTP path enforcing user agent, robots.txt, per-host delay,
  conditional requests, size cap and `Retry-After` backoff
- RFC 9309 robots handling, including treating an HTML "robots.txt" as unavailable
- RSS/Atom parsing with three real-world summary defects handled: bare-URL
  summaries (Dawn), headline-repeated-as-summary and headline-prefixed
  summaries with no separator (The News)
- two-key deduplication (canonical URL, then content hash), savepoint per row
- `fetch_log` row per poll, success or failure; failure quarantine after 10

### Matching
- single compiled scanner over the whole catalog, standalone-match enforced
- geography gate dropping foreign stories while keeping Pakistani ones that
  name a foreign counterparty
- category gate requiring an industry word, a sector-specific entity, or two
  distinct inputs; `cross_sector` entities contribute score but cannot decide
- numeric-aware duplicate detection, so "cuts by Rs3" never merges with
  "raises by Rs8"
- relevance scoring with stored, user-visible reasons

### Intelligence
- insights consolidating multiple write-ups of one event, preserving sources
- PPRA opportunities with real references and deadlines, values left null
- market indicators with `is_live` gating and per-indicator attribution
- API: dashboard, feed, opportunities, risks, insight detail, dismiss,
  indicators, source health
- UI: sidebar shell, dashboard, feed, opportunities, risks, market, sources,
  profile — with evidence links, origin badges and "Why am I seeing this?"

### Groq intelligence layer
- **Conversational onboarding.** One model call per turn; the assistant picks
  the next question from the fields still unanswered, in the industry's own
  vocabulary. Only what a message actually said is recorded, a catalog key
  outside `config/categories/` is dropped, skipping is a first-class answer,
  and a failed turn hands the typed text back rather than losing it.
- **Intelligence configuration.** One call per business turning the profile
  into a validated, versioned document: industries, commodities, competitors,
  departments, sources, indicators, regulatory areas, project and tender
  categories, threats, opportunities, regions, search terms and a monitoring
  interval. Catalog keys are intersected with the loader; the interval is
  clamped to 6-168 hours.
- **Tool calling.** Nine backend functions behind a registry
  (`app/intelligence/tools.py`). The tenant is never a parameter, an unknown
  name is refused with the real list returned, arguments are Pydantic-validated
  with `extra="forbid"` and clamped, eight of nine only read, and every call
  lands in `ai_tool_calls` with its arguments, row count and any refusal.
- **The retrieval ledger.** Every row a search returns is recorded by
  canonical URL. A saved finding takes its headline, publisher and date from
  that ledger entry and only its reading from the model; a citation the run
  never retrieved is rejected and counted.
- **Findings.** `intelligence_findings` keeps collected columns and written
  columns apart, and the API returns them as two objects so a client cannot
  render one as the other.
- **Encryption.** Revenue range and history are sealed with the existing
  envelope cipher, AAD-bound to the business, and travel only to the owner's
  own profile and the impact prompt.
- **Cost control.** A pass needs a configuration, an elapsed interval and a
  moved watermark before it spends a token; findings dedupe per business on
  URL plus headline. A skip is recorded with its reason.

### Social intelligence
- **Compliance as a gate, not a document.** `config/social.yaml` lists every
  platform with its status, method, basis, limitations and the date its terms
  were read. `assert_collectable` runs in the collector loop before a
  connector is constructed; the schema rejects `status: unavailable` beside
  an automated method at startup; and every fetch still passes the
  robots-aware crawler. Two independent gates must agree.
- **Two platforms collect without a key**: Mastodon hashtag timelines (the
  documented public API, permitted by robots.txt) and ordinary site RSS.
  Search discovery needs an operator key for a licensed index. The other
  seven are manual-link only, with the reason shown in the UI.
- **A refusal disables the watch** with its reason, rather than being
  retried. Every pass -- including the refused ones -- leaves a
  `social_collection_runs` row.
- **Bounded storage**: a 400-character excerpt cut on a word boundary, never
  the post body. No engagement metrics on any table, asserted by test.
- **Industry-aware watches** derived from the business's intelligence
  configuration; nothing in `app/social/` names an industry. A watch that
  cannot be answered is not created, and manual watches survive a
  regeneration.
- **A prefilter in front of the model**, scored on the business's own
  vocabulary with the news tagger's geography gate, so a hashtag stream of
  other people's hobbies does not cost a model call each.

### Background jobs
- APScheduler process with six jobs: collection 30m, indicators 6h,
  opportunities 12h, **analysis 2h** (market analyst, project extraction and
  per-business project impact), **intelligence 1h** (the Groq monitoring
  agent, which then lets each business's own interval decide) and **social
  6h** (public social and web collection, then reading it per business). All use
  `max_instances=1`, `coalesce=True`, with an advisory lock on PostgreSQL. The
  model-backed jobs exit immediately when no model is configured, and
  `social` collects even without one -- only its analysis step is skipped

---

## Not started

- **Embeddings and semantic dedupe.** The pgvector column exists and is
  unused; consolidation is still title-similarity based.
- **Per-business tailoring of the *rules* analyst.** `pipeline/analyst.py`
  still runs once per insight at market level. The Groq monitoring agent is
  the per-business path and writes to `intelligence_findings`; the two are
  separate products on the same data and the feed does not merge them yet.
- **PDF reading.** Official sources link to PDFs (FBR SROs, PBS press
  releases) and only the link text is read. PBS CPI cannot be collected
  without this.
- **Competitor intelligence.** Schema exists; no discovery, no matching, no UI.
- **What-if analysis.** Schema for financial uploads exists; no parsing, no
  scenario engine, no UI.
- **Daily recommendations.** `recommendations` table exists and is unwritten.
  AI findings carry a `recommended_action` each, which is not the same thing.
- **Alert delivery.** A high-impact finding now queues an in-app `Alert` row
  honouring the business's `min_impact` preference. Nothing *sends*: email and
  WhatsApp have no provider configured, and no pending row is written for a
  channel that cannot deliver.
- **Payments.** Plans are display-only.
- **Password recovery.**
- **Celery/Redis**, Playwright/Scrapy — APScheduler and httpx cover current needs.

---

## Known limitations

**The product covers twelve industries, and nothing outside them.**
`config/categories/` ships twelve files and adding a thirteenth is a YAML
change. A business whose industry matches none of them completes onboarding,
keeps `category_key = "unmapped"`, is told so on its profile, and matches
nothing until an industry is picked. That is deliberate -- filing a software
house under manufacturing would be worse -- but it is a dead end for the owner
until someone writes the file.

**AI findings are limited by what the archive contains, not by the model.**
The five-industry test is specific about this: the stored archive is 51 fuel,
31 trade and 24 food insights against 4 transport, so a haulier's monitoring
pass has almost nothing of its own industry to read. Two consequences, one
fixed and one not:

* A configuration that listed only the business's own industry made the fuel
  news a haulier needs *unreachable*, because a diesel notification is filed
  under `fuel`. The configuration prompt now asks for every industry the
  business is exposed to, and the planning prompt says to search by terms
  before narrowing. **This fix has not been re-measured end to end** -- the
  run that exposed it was rolled back, as the demo always is.
* Thin coverage of an industry still produces thin findings, and that is the
  honest outcome. A run that reads fourteen rows and writes one finding is
  working; a run that wrote five from the same fourteen would not be.

**The agent's searches are keyword matching, not a search engine.** There is
no `tsvector` column and no index: a term becomes its content words, the SQL
is a recall filter (`ILIKE` on any word, which is all that runs identically on
PostgreSQL and SQLite), and the ranking is done in Python by how much of a
single term a row covers, with whole-word matching and a score cliff so a
query nothing answers returns two good rows rather than ten padded ones.
Measured against the stored archive: "diesel price" returns five relevant
stories out of five, "cement price" returns one row because the archive holds
no cement price story, and "karachi port" returns tender notices that mention
Karachi alongside the ones that matter. The model filters again in the
analysis step and `nothing_relevant` is a first-class answer, so the cost of
the remaining imprecision is tokens rather than wrong findings -- but a real
index is the fix, and this is where it goes.

Two defects in this layer were found by running it rather than by reading it,
and both are worth recording because neither was visible in a test:

* **A configuration that listed only the business's own industry.** A diesel
  notification is filed under `fuel`, so a haulier's search for it came back
  empty. Both prompts now say so and
  `test_a_term_search_crosses_industries_but_a_key_filter_does_not` pins it.
* **The onboarding schema asked for two fields where one would do.** Each
  update offered `text` and `items` so a list could come back as a list.
  Strict JSON-schema mode requires every declared property in `required`, so a
  model filling only the one that applied omitted the other and Groq rejected
  the whole reply with `json_validate_failed` -- losing the turn, not just the
  field. It is now one string, and the list fields are split from it, which is
  also what an owner types. Found by driving the real signup flow in a browser;
  no test caught it, because the stub never omitted a key.
* **Phrase search against a substring match.** The model searched
  "ogra diesel notification" and no headline contains that phrase, so six tool
  calls found nothing in an archive that held four matching stories. Word
  tokenisation and the ranking above are the fix.

**Social coverage is thin, and the reason is structural.** Of eleven
platforms a business would name, two can be collected without a key. The open
ones carry very little Pakistani business discussion and their generic
hashtags collide with hobby communities -- a live `#bricks` poll returned
Lego, ceramics and architecture photography. Measured across two businesses:
15 hashtags watched, **127 posts collected, 27 passed the prefilter, 3 became
findings**. One of those was a real Pakistani diesel price change. That ratio
is the realistic one; the page reports it rather than padding the feed.

The two routes that would change this are both configuration, not code: a
licensed search key (`SOCIAL_SEARCH_API_KEY`), and web feed watches for
Pakistani trade press and forums, which have to be named by a person because
there is no discovery step without a search provider.

**Three defects in this layer were found by running it**, and none by reading
the code:

* **YouTube is not collectable.** Implemented and registered as supported on
  the reasoning that an official feed behind no access control is ordinary
  feed consumption. The first live call was refused:
  `youtube.com/robots.txt` disallows `/feeds/videos.xml` for all agents. Now
  registered unavailable; the connector stays, unreachable.
* **The first prefilter kept German traffic reports.** Built from every word
  in the configuration, it let a single generic match -- "construction",
  "driver" -- carry a post through, and removed 4 of 76. Tiering it into
  places, named competitors and topics, with two topic words required, took
  it to 13 of 76.
* **An Indian fuel levy was reported to a Karachi haulier.** The post said
  "the Centre" and named no country; the geography gate found no marker and
  the model read it as Pakistani. Fixed by extracting the linked domain
  (`english.mathrubhumi.com`, buried among the spaces Mastodon inserts into
  long URLs) into the prompt and requiring the country to be identified
  before any policy finding. Verified: the story is now rejected and the
  Pakistani one kept with `location: Pakistan`.

**Sentiment is a reading, not a measurement.** No permitted source supplies
reactions, so nothing counts them. `sentiment` is the model's judgement of
the text, `unclear` is an accepted answer, and the trend chart is labelled as
a count of findings rather than of likes.

**The findings have not been evaluated.** Same gap as the market analyst:
the tests pin the *contract* -- tenant isolation, ledger verification, dedupe,
refusal of an unretrieved citation -- not the quality of the judgement. There
is no gold set and no regression harness over finding text.

**The onboarding assistant needs a model.** With `LLM_ENABLED=false`, or when
Groq is rate-limited, `/ai/onboarding/message` returns 503 and the UI falls
back to the original four-step form. The form writes no `business_profiles`
row, so a business set up that way has no conversational profile and no
intelligence configuration until one is added from the profile page.

**Recall is low, deliberately.** 90 of 711 articles matched. The gates are
tuned for precision because one irrelevant item at the top of a feed costs
more trust than a missed marginal story. Weak-but-real items are lost: a
single industry word in a summary (score 0.39) falls below the 0.45 floor.

**Most indicators are not live.** One of ten. The other nine render as
"Integration pending" and draw nothing. SBP is blocked by a TLS-fingerprint
WAF; PBS publishes CPI only as a monthly PDF; and the domain supplied for
OGRA is not the regulator. See `docs/SOURCES.md` for all three.

**No article bodies are stored**, so matching runs on a headline plus roughly
300 characters. This is a publisher-terms decision, and it caps how well the
tagger can ever do.

**Urdu keyword lists are unreviewed.** Chosen from trade-press usage; no
native speaker has checked them. Every Urdu match depends on this vocabulary.

**Untagged articles are re-examined every run.** 175 articles are re-scored on
each pass. That is wanted — a config change should pick up old articles — but
it is O(n) and will need a watermark or a re-tag queue as the archive grows.

**Impact and confidence mean two different things now.** On a `rules-1` row,
`confidence` is how strongly text matched the catalog. On an `llm-1` row it
is the model's confidence in its own reading, and `impact_level` is the
model's judgement rather than a match strength. `producer` is the only way to
tell which you are looking at — the UI badges it, and any analysis over these
columns has to group by it.

**The revenue estimate is an inference and nothing more.** It is produced by
a language model from a headline and a short excerpt, with no access to the
business's actual figures — there is no accounting integration. Most
estimates come back `unquantifiable`, which is the honest answer and the one
the prompt asks for by name. It is stored under `producer = 'llm-1'`, always
carries its assumptions, and is rendered in a separately labelled panel. It
should not be fed into anything that treats it as a measurement.

**The analyst has not been evaluated.** There is no gold set and no
regression harness over its output. The tests pin the *contract* — schema
validation, no tools, assumptions required, failures contained — not the
quality of the judgement. Bumping `PRODUCER` re-runs everything, which is the
only current way to compare two prompts.

**Groq free-tier rate limits bite, and they bite the new layer hardest.**
A full run hits 429s; the client retries with jittered backoff honouring
`Retry-After`, and an insight that still fails is left at `rules-1` for the
next run. The monitoring agent costs more per business than the analyst does
per insight -- up to six planning turns plus one analysis call -- and the
five-industry demo took roughly ten minutes of wall clock for five businesses,
most of it in backoff.

The limit that bites is **tokens per minute, not requests per day**: the tier
this was run on allows 1,000 requests an hour but only **8,000 tokens a
minute**. The first measured monitoring pass spent ~13,500 prompt tokens,
which cannot fit inside that window at all -- so it 429'd, and every retry
429'd for the same reason, which looks like an outage and is really a prompt
that is too big. The cause was the planning loop: every turn resends the whole
exchange, so each uncapped tool result was paid for again on each later turn.
`MAX_TOOL_RESULT_CHARS` now caps what the planner carries (cut on a row
boundary, with the count reported so a short answer is not mistaken for a
complete one), the full rows stay server-side in the retrieval ledger for the
analysis step, and summaries were trimmed from 400 to 240 characters.
Configuration generation is ~2,500 prompt + ~900 completion tokens and fits
comfortably. On a paid tier none of this is visible; on this one it is the
difference between a pass that runs and a pass that cannot.

**Running on SQLite locally.** PostgreSQL is the target. Docker is not
installed on this machine and pgvector cannot be compiled here, so the app
runs against SQLite via `DATABASE_URL_OVERRIDE`. Consequences:
- `alembic upgrade head` has **never been executed against a real database**
- the 18 `needs_db` integration tests have never run
- pgvector, CITEXT and JSONB behaviour are untested
The schema-drift test keeps models and migrations in agreement, and the
Postgres-only columns carry SQLite variants, but this remains the single
largest piece of unverified ground in the project.

**Publisher terms.** Dawn and Business Recorder block named AI crawlers and
comment "No AI training". We are not in that list and store no bodies, but
get written permission before charging for this. See `docs/SOURCES.md`.

**Sample data.** The schema supports `origin='sample'` rows for local
evaluation and the UI badges them. The current database contains **none** —
every row came from a real collection run.

---

## Required credentials

None are configured, and nothing silently degrades: each missing integration
reports itself as unavailable.

| Variable | Enables | Without it |
|---|---|---|
| `LLM_ENABLED`, `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` | Summaries, analyst, classification | Rule-based output only |
| (none needed) | USD/PKR | Already live via a key-less endpoint |
| SBP data agreement | Official M2M and policy rate | Collector stays disabled |
| (not yet defined) WhatsApp Business API | WhatsApp alerts | Channel exists, cannot be enabled |
| (not yet defined) payment gateway | Subscriptions | Plans display-only |

No key is read from code. All come from the environment; `.env` is gitignored
and `.env.example` holds placeholders only.

---

## Bugs fixed during this phase

Recorded because each was found by running the thing against real data, and
each would have been invisible in a demo:

- **"Pakistan Bureau of Statistics" filed textile exports under food.** A
  cross-sector body was acting as a category-deciding entity. Fixed with
  `cross_sector: true`, which contributes score but cannot open the gate.
- **A Spanish general strike was tagged as construction** on the word
  "housing", and Sri Lankan equities on "real estate". Fixed by the geography
  gate.
- **Near-duplicate merging would have combined a price cut with a price
  rise** (80.4 vs 85.2 similarity). Fixed by comparing quoted figures first.
- **Two write-ups of one petrol notification split into two feed items**
  because only one used a phrase that triggered classification. Fixed by not
  narrowing consolidation candidates on the classification result.
- **Office stationery matched to fuel** because the buyer was the Atomic
  *Energy* Commission. Fixed by scoring tender titles only, and requiring an
  input match.
- **A consolidated event was reprocessed on every run**, since no insight
  pointed at it. Fixed by excluding event ids already present in evidence.
- **`IntegrityError` on one article rolled back the whole poll.** Fixed with
  a savepoint per row.
- **Tests inherited the developer's `.env`** once settings learned to read the
  repository root, turning the schema-drift test into a SQLite one that failed
  on CITEXT. Fixed by clearing steering variables in `conftest`.
- **A stale `size='SMALL'` row** (enum name, not value) broke every query
  touching businesses. Normalised; SQLite had not enforced the CHECK that
  PostgreSQL would have.
