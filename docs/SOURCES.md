# Data sources

Every source here was fetched and confirmed before it was added, and each
entry records what we take, what we store, and what the publisher's terms
actually say. Nothing is collected from a source not listed here.

**Last verified: 2026-11-30.**

---

## The storage rule

For news we store the **headline, the publisher's own RSS summary, the link,
and the publication date**. We do not store article bodies. That is enforced
in two places: `publisher_policy: rss_only` in `config/sources.yaml` rejects
`store_full_text: true` at config-validation time, and `ResolvedSource`
recomputes the flag so it is false unless the policy is `open`.

RSS exists to be syndicated, and a headline plus the publisher's own standfirst
with a link back is the use it was published for. An article body is not.

---

## The tier rule

Every entry also declares a `tier`, and the field is **required with no
default** because the one thing a default would buy is not having to decide.

| Tier | What it means |
|---|---|
| `official` | The body that made the decision, publishing it itself: a regulator, a ministry, a statistics bureau. The primary record. |
| `wire` | A national news agency with its own reporters and a correction policy. |
| `national` | An established national newspaper or broadcaster with a named business desk. |
| `trade` | A sector publication or association bulletin. Narrower, often better informed on its beat, less edited. |
| `aggregator` | Republishes other outlets' copy. Useful for recall, never for attribution. |

The tier is authority and never moves. Whether a feed is currently
*delivering* is measured separately from the collector's own record, and the
two are shown as two numbers — see `app/matching/credibility.py` for why
combining them into one would hide the question a reader actually has.

---

## News feeds

| Key | Publisher | Feed | Items | Lang | Policy |
|---|---|---|---|---|---|
| `dawn_business` | Dawn | `/feeds/business` | 30 | en | `rss_only` |
| `dawn_home` | Dawn | `/feeds/home` | 24 | en | `rss_only` |
| `brecorder_business_finance` | Business Recorder | `/feeds/business-finance` | 30 | en | `rss_only` |
| `brecorder_markets` | Business Recorder | `/feeds/markets` | 30 | en | `rss_only` |
| `brecorder_latest` | Business Recorder | `/feeds/latest-news` | 30 | en | `rss_only` |
| `tribune_business` | The Express Tribune | `/feed/business` | 24 | en | `open` |
| `thenews_business` | The News International | `/rss/1/4` | 50 | en | `open` |
| `nation_business` | The Nation | `/rss/business` | 100 | en | `rss_only` |
| `geo_business` | Geo News | `/rss/1/3` | 20 | en | `rss_only` |
| `pakobserver_business` | Pakistan Observer | `/category/business/feed/` | 10 | en | `rss_only` |
| `app_business` | Associated Press of Pakistan | `/category/business/feed/` | 10 | en | `rss_only` |
| `propakistani_business` | ProPakistani | `/category/business/feed/` | 10 | en | `rss_only` |
| `express_urdu_business` | Express (Urdu) | `/business/feed/` | 33 | ur | `rss_only` |
| `urdupoint_all` | UrduPoint | `/rss/urdupoint.rss` | 100 | ur | `rss_only` |
| `jang_national` | Daily Jang | `/rss/1/1` | 50 | ur | `rss_only` |
| `pakistangulfeconomist` | Pakistan & Gulf Economist | `/feed/` | 12 | en | `rss_only` |

Tiers: `app_business` is `wire`; `urdupoint_all` is `aggregator`;
`pakistangulfeconomist` is `trade`; the rest are `national`.

### Pakistan & Gulf Economist — added 2026-11-30

A weekly trade publication covering Pakistani banking, energy, textiles and
agriculture. Filed `trade` rather than `national`: narrower than a daily,
better informed on its own beat, with less editing behind it.

robots.txt allows everything current — the long `Disallow` list is archive
years (`/issue1999/` through `/2016/`) and paginated indexes, none of which
the feed links to — and asks for `Crawl-delay: 30`. `app/ingest/http.py`
already honours a crawl delay that exceeds its own default, so nothing was
added to support it. Verified by a live poll: 12 items stored, 304 on the
re-poll.

### Urdu feeds need no translation step

`express_urdu_business`, `urdupoint_all` and `jang_national` are Urdu. They
tag against `keywords_ur`, which every `config/categories/*.yaml` already
carries for each input, and `matching/keywords.py` lowers `MIN_TERM_LENGTH`
because Urdu words are frequently three characters. Nothing was added to
support them.

### Section numbers are not transferable between publishers

`/rss/1/4` is **Business** on The News International and **Sports** on Daily
Jang, which shares a publishing group with it. Jang publishes no business
feed, so `jang_national` polls `/rss/1/1` (National) instead. Every feed here
was confirmed by reading its channel title, never by pattern.

### Dawn and Business Recorder — read before launching commercially

Both publish a robots.txt whose first group names AI-training crawlers —
`GPTBot`, `ClaudeBot`, `anthropic-ai`, `CCBot`, `Google-Extended`,
`meta-externalagent` and others — under a `# No AI training` comment, with
`Disallow: /`. A separate `User-agent: *` group then permits most paths,
blocking only `/search`, print pages, author archives and
`/newspaper/*/20*`.

So, precisely:

* `MarketPulseBot` is **not** in the blocked list, and the feed paths are not
  disallowed to `*`. Polling them is compliant with robots.txt as written.
* The publishers have nonetheless **signalled that they do not want AI use of
  their content**, and this is an AI-adjacent product.

The position taken is: use the syndication feed as published, store no bodies,
link back for every item, and poll with conditional requests so an unchanged
feed costs them a 304. **Get written permission before charging money for
this.** Compliance with the letter of a robots file is not the same as
consent, and that distinction should be settled commercially, not technically.

### The Express Tribune and The News International

Both serve `User-agent: *` with an empty `Disallow`, i.e. nothing blocked.
They are marked `open`, which *permits* body extraction — but
`store_full_text` is still false for them, because full-text fetching would
multiply request volume roughly thirtyfold per feed for a marginal gain in
match quality. Turn it on per source if and when that trade changes.

> `rss/1/3` on The News is **Sports**, not Business. Business is `rss/1/4`.
> This was caught during verification and is the reason feeds are confirmed by
> reading their channel title rather than trusting a URL pattern.

---

## Market indicators

### `fx` — USD/PKR *(enabled)*

`https://open.er-api.com/v6/latest/USD` — exchangerate-api.com's free,
key-less endpoint, refreshed daily. Terms: <https://www.exchangerate-api.com/terms>.

Attribution matters here. This is an **interbank market reference rate**, not
the State Bank's official fixing. The two track closely — 276.55 versus
276.47 on 2026-11-24 — but they are different series and must never be
presented as each other. Exactly one collector owns `usd_pkr`, and the
indicator row carries the name and URL of whoever wrote it.

### `sbp` — M2M revaluation rate and policy rate *(implemented, disabled)*

`https://www.sbp.org.pk/ecodata/rates/m2m/M2M-Current.asp` publishes the
authoritative USD/PKR M2M revaluation rate and the policy rate. The parser is
written and unit-tested against a saved copy of the real page
(`tests/unit/test_collectors.py`), including the trap that the corridor
*floor* rate (11.00%) sits directly beside the policy rate (12.00%).

It is disabled because **the host answers 403 to this application's HTTP
client while serving the same URL to curl**, consistently, across every
combination of request headers tried. The block is on the TLS fingerprint,
not on anything a request can set. Options, in order of preference:

1. ask SBP for a data feed or an API key;
2. run the collector from an environment whose TLS stack is not fingerprinted;
3. leave it disabled.

Defeating the fingerprint was not attempted. A WAF answering 403 is the site
declining the request, and working around that is not something to ship.

`robots.txt` on that host also returns 403 — a WAF rule on that path rather
than a crawl directive. RFC 9309 treats an unavailable 4xx as "no rules
published".

### Not yet collected

`cpi_yoy`, `petrol`, `diesel`, `lpg`, `cement_bag`, `steel_rebar`,
`wheat_flour`, `sugar` are defined with `is_live=false`. The UI reports them
as "Integration pending". PBS (SPI weekly bulletin) and OGRA notifications are
the intended sources; neither publishes a machine-readable feed, so both need
a parser of the same kind as the SBP one.

---

## Public procurement

### `ppra` — active tenders *(enabled)*

`https://epms.ppra.gov.pk/public/tenders/active-tenders`

PPRA is the federal procurement regulator, and this is the public notice board
that every government tender is legally required to appear on, published
precisely so suppliers can find and bid on it. Reading it is the intended use.

* `robots.txt` returns 404 — no restrictions published.
* The listing is server-rendered HTML; no browser automation is needed.
* ~1,900 active tenders; 4 pages (200 notices) are read per run, every 12h.

Only tenders whose **title** names a tracked input become opportunities.
`estimated_value_pkr` is always null because PPRA's listing publishes no
contract value — an estimate would be fabrication.

---

---

## Official sources (`kind: listing`)

These publish no feed. A `listing` source points at the notice board itself
and carries the XPath to read it; `app/ingest/listing.py` turns the rows into
the same `FeedItem`s the RSS path produces, so dedupe, tagging, consolidation
and the analyst are all shared. Only the anchor text, the href and a date
beside them are read -- no bodies, and no following links into the PDFs.

| Key | Body | Page | Rows | robots.txt |
|---|---|---|---|---|
| `fbr_notifications` | Federal Board of Revenue | homepage ticker | 11 | 404 (nothing published) |
| `mnfsr_notices` | Ministry of National Food Security & Research | homepage tenders | 4 | 404 (nothing published) |

An undated row is stored with `published_at = NULL`, never with today's date:
stamping "now" on an undated circular would present a 2019 notification as
this morning's news. A row selector that matches nothing is reported as a
parse failure rather than a healthy empty poll, so a site redesign surfaces
instead of silently ending collection.

### Pakistan Bureau of Statistics — added 2026-11-30

Previously recorded here and in `IMPLEMENTATION.md` as uncollectable, on the
reasoning that PBS publishes its releases as monthly PDFs and nothing in this
product reads a PDF. That is still true of the **documents**. What the earlier
reading missed is that the site runs WordPress and publishes an ordinary RSS
feed of release *announcements*, whose headlines carry the indicator and the
period:

    Weekly Sensitive Price Indicator (SPI) for the week ended on 26-11-2026

robots.txt is `User-agent: *` with an empty `Disallow`, so nothing is
excluded, and the feed returned 200 with ten items on the first live poll and
304 on the second.

**What this is and is not.** It is an index of what PBS published and when,
filed `official`. It is **not** the series: the headline names the indicator
but not the number, and reading the figure still needs the PDF step that does
not exist. An owner who learns the SPI was published on Friday can go and
read it, which is strictly better than not being told — and it is not the CPI
integration the roadmap wants, so the indicator stays `is_live: false`.

| Key | Publisher | Feed | Items | Lang | Tier | Policy |
|---|---|---|---|---|---|---|
| `pbs_releases` | Pakistan Bureau of Statistics | `/feed/` | 10 | en | `official` | `open` |

### Official sources checked and not added, 2026-11-30

Recorded so the next person does not spend the afternoon re-checking them.

| Source | Result |
|---|---|
| SECP | `403` on `/feed/` behind Cloudflare; robots.txt carries content signals, not a plain allow. Not collectable without an agreement. |
| OGRA | No feed; `/feed/` redirects to a 404 page. The notice board would need a `kind: listing` reader with XPath. |
| NEPRA | robots.txt allows everything, but there is no feed; same listing problem. |
| Ministry of Finance | No feed. |
| Ministry of Commerce | `403` behind a Cloudflare challenge. |
| State Bank of Pakistan | `403` from the TLS-fingerprinting WAF, as already recorded. Unchanged. |
| Board of Investment | No feed. |
| PSX (`dps.psx.com.pk`) | No robots.txt (404) and no feed; the announcements surface is an authenticated data product. |
| Punjab / Sindh / KP PPRA | No feeds; the provincial portals are search forms over a database. Each needs its own listing reader. |

The pattern is consistent and worth stating: **Pakistani official bodies
publish notice boards, not feeds.** Every one of them is reachable only by a
`kind: listing` reader with hand-written XPath per site, which is what
`fbr_notifications` and `mnfsr_notices` already are. That is the work the
next increment of source coverage consists of, and it is per-site and
fragile rather than general.

### The eight official sources that were asked for and are not here

Each was fetched on 2026-11-25. None were added, because this file's rule is
that a source is confirmed before it is configured.

| Source | Why not |
|---|---|
| **OGRA** | `ogra.org.pk` and `www.ogra.org.pk` are **not the regulator**. The site's own meta description reads "Independent informational website providing explanations, updates, and analysis about OGRA regulations". `ogra.gov.pk` does not resolve. Fuel prices are the highest-value input this product has, and taking them from a third-party explainer while labelling them OGRA would be exactly the fabrication this file exists to prevent. **Needs the correct URL before it can be added.** |
| **Petroleum Division** (`petroleum.gov.pk`) | TLS: `CERTIFICATE_VERIFY_FAILED`. `PoliteClient` verifies certificates and should keep doing so. |
| **Pakistan Information Department** (`pid.gov.pk`) | TLS: `CERTIFICATE_VERIFY_FAILED`. |
| **Pakistan Code** (`pakistancode.gov.pk`) | TLS: `CERTIFICATE_VERIFY_FAILED`. |
| **Pakistan Gazette** (`doe.gov.pk`) | Reachable, but `doe.gov.pk` serves the **Ministry of Energy (Petroleum Division)**, not the Gazette. Its homepage carries 3 dated links, none of them notifications. |
| **PBS** (`pbs.gov.pk`) | Reachable, but `/cpi` redirects to a PDF in `wp-content/uploads` and `/press-releases?page=0` is a 404. CPI arrives as a monthly PDF press release; reading it needs a PDF step this product does not have. Worth doing -- it is the inflation series -- but it is not an HTML listing. |
| **FBR SRO archive** | The homepage ticker is configured above. The SRO listing itself (`/categ/sros/`) answers 200 with a "UserMessage" placeholder, and `/notifications` redirects to an error path. No stable listing URL was found. |
| **Punjab Portal** (`punjab.gov.pk`) | Reachable (200), but the homepage exposes no dated notification list -- 279 links, 2 of which carry a date, none of them notices. |

### robots.txt compliance was wrong before this was written

`app/ingest/robots.py` used to delegate to `urllib.robotparser`, and the
module docstring claimed that parser implemented "longest-match precedence".
It does not, and two defects followed:

* **No wildcards.** `RuleLine.applies_to` is a bare `str.startswith`, so
  `Disallow: /*/feed/` never fires.
* **First match wins.** A group opening with `Allow: /` neutered every
  `Disallow` below it, contrary to RFC 9309 section 2.2.2.

Together they turned a file forbidding feed access into a full allow. The
matcher is now written out in that module and pinned by
`tests/unit/test_robots_rfc9309.py`. **ARY News is the concrete case**: it
disallows `/*/feed/` and `/feed/` to everyone, so `arynews.tv` is not
collected, although the old code would have said it was permitted. The seven
feeds configured before this change were re-checked against the corrected
matcher and all seven remain allowed.

## What is deliberately not collected

* **Social media.** No scraping of Facebook, X, LinkedIn or Instagram. Terms
  prohibit it, and the signal-to-noise ratio does not justify the exposure.
* **Article bodies.** See the storage rule above.
* **Anything behind a login or a paywall.**
* **Competitor data beyond public announcements.** The competitor module
  (not yet built) is scoped to publicly announced developments with a source
  link, never inferred revenue, market share or strategy.

---

## Adding a source

1. Fetch it by hand. Confirm it returns items and read its channel title —
   do not trust the URL pattern.
2. Read its `robots.txt` and its terms. Record what they say here.
3. Add it to `backend/config/sources.yaml` with the right
   `publisher_policy`.
4. `python scripts/ingest.py --sync` then `--once --source <key>`.

For a source with no feed, set `kind: listing` and add a `listing:` block
with at least `row:` (XPath). `link:`, `title:` and `date:` are optional and
relative to the row; without them the row's first anchor supplies the link
and title, and the date is taken from the row's own text. The config
validator rejects `kind: listing` without a `listing:` block, and a
`listing:` block on an RSS source, so a half-converted entry fails at load
rather than polling a notice board as if it were a feed.

The registry validates that the feed host matches the declared domain, because
robots.txt and the per-host rate limiter both key on `domain`.
