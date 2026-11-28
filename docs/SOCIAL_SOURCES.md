# Social sources: what is collected, and on what basis

Every platform in `backend/config/social.yaml`, why it is set the way it is,
and what it cannot see. **Positions checked 26 November 2026.** These terms
change; re-check before enabling anything, and update `checked_on` when you do.

The short version: of eleven platforms a business would name, **two can be
collected** without an API key. The other nine each have an official,
credentialed API, and a connector is implemented for every one of them --
they stay off until the operator supplies that platform's key, and the UI
says which key, where to get it, and what it costs or requires.

**Nothing is scraped, ever.** Where a platform forbids automated collection
in its terms, the route this product takes is the platform's own API, under
terms the key holder accepts. That is a stronger and clearer permission than
robots.txt gives, because the platform decided who may read what and issued
the key saying so.

---

## Summary

| Platform | Works now | Route | Credential | Cost / eligibility |
|---|---|---|---|---|
| **Mastodon / Fediverse** | **yes** | documented public hashtag API | none | free |
| **Public blogs, forums, trade press** | **yes** | the site's own RSS | none | free |
| **Manual links** | **yes** | a person pastes a URL | none | free |
| Search discovery | key | licensed index (Brave) | `SOCIAL_SEARCH_API_KEY` | paid; free tier withdrawn Feb 2026 |
| YouTube | key | Data API v3 (videos + comments) | `SOCIAL_YOUTUBE_API_KEY` | free, 10,000 quota units/day |
| Reddit | key | Data API over OAuth2 | `SOCIAL_REDDIT_CLIENT_ID` + secret | free; **public access closes March 2027** |
| X (Twitter) | key | API v2 recent search | `SOCIAL_X_BEARER_TOKEN` | pay-per-use; **no free tier since Feb 2026** |
| Facebook | key | Graph API, Page posts | `SOCIAL_META_ACCESS_TOKEN` | free; **your own Pages only** |
| Instagram | key | Graph API, Business media | `SOCIAL_META_ACCESS_TOKEN` | free; **your own accounts only** |
| LinkedIn | key | Posts API for your organisation | `SOCIAL_LINKEDIN_ACCESS_TOKEN` | partner approval; **your own org only** |
| TikTok | key | Research API | `SOCIAL_TIKTOK_CLIENT_KEY` + secret | **non-profit researchers only** |

Three of those carry a limitation worth reading twice before planning around
them:

* **Meta and LinkedIn are not competitor-monitoring routes.** A Page access
  token is granted by that Page's administrator, and a LinkedIn organisation
  scope covers organisations you administer. They monitor *your own*
  accounts. A competitor would have to grant you access.
* **TikTok's Research API is for academics.** Approval requires a non-profit
  research institution and an ethics committee. A commercial business almost
  certainly does not qualify.
* **Reddit's route has an expiry date.** Public Data API access is scheduled
  to close in March 2027, after which the connector starts refusing and the
  platform returns to manual links.

**Implemented but untested against live credentials.** None of these keys
exist on this machine, so the credentialed connectors are written against the
documented endpoints and have not been exercised end to end. After adding a
key, run one collection and read the run log before trusting it.

---

## How the boundary is enforced

`config/social.yaml` is not documentation that code happens to agree with. It
is the gate:

1. **The registry decides.** `app.catalog.social.assert_collectable` is called
   before a connector is constructed, in the collector loop. A connector is
   never in a position to decide whether it may run.
2. **The schema forbids the contradiction.** A platform with
   `status: unavailable` cannot declare an automated `method` — the validator
   rejects the file at startup, so "unavailable" cannot quietly come to mean
   "unavailable but we collect it anyway".
3. **robots.txt is checked again underneath.** Every connector fetches through
   `app.ingest.http.PoliteClient`, which reads robots.txt before each request
   with no opt-out. Two independent gates have to agree before anything is
   fetched. This is how the YouTube position was found: the connector was
   written, the registry said supported, and the fetcher refused.
4. **A refusal disables the watch.** A 401, 403, a robots rule or a terms
   change marks the watch disabled with the reason and stops polling it.
   Nothing retries something a platform has declined.

### What is stored, and what is not

* A **bounded excerpt**, not the post. Capped at 400 characters by the
  registry and truncated on a word boundary. Findings quote a line and link
  to the original.
* **No engagement metrics anywhere.** No likes, shares, views, followers or
  reply counts. None of the permitted interfaces supply them, and a nullable
  column would invite someone to fill it by guessing — so there is no column,
  and a test asserts none appears.
* **No dates we were not given.** A post with no published date is stored
  with none and rendered "date not published", never backfilled with the
  collection time.
* Posts are deduplicated on the canonical URL and **shared between tenants**;
  the private part is the per-business reading of them.

---

## The collected platforms

### Mastodon / Fediverse — collected

**Method.** `GET /api/v1/timelines/tag/{hashtag}` on one instance, no
authentication. The documented public API.

**Basis.** Mastodon publishes this endpoint for public consumption, the
software is open source, and `mastodon.social/robots.txt` disallows only
`/media_proxy/`, `/interact/` and `/api/v1/instance/domain_blocks` for
general agents — not the timelines API. Its robots.txt blocks a named list of
AI *training* crawlers; we are not in that list and do not train on the
content.

**Only hashtag timelines.** Several large instances gate the unauthenticated
*public* timeline behind a login. Working around that would be bypassing an
access restriction, so those are not used.

**The honest limitation, measured.** Coverage of Pakistani business topics is
very thin, and generic commodity hashtags collide with hobby communities: a
live run of `#bricks` returned Lego, ceramics and architecture photography.
Of 127 posts collected across 15 hashtags for two businesses, the prefilter
kept 27 as worth a model call and the model wrote 3 findings. That ratio is
the realistic one.

Set the instance with `SOCIAL_MASTODON_INSTANCE`. Changing it changes whose
federated view you see, not whether reading it is allowed.

### Public blogs, forums and trade press — collected

**Method.** The site's own RSS/Atom feed, through the same path as the news
crawler, so robots.txt, the per-host delay, conditional requests and the size
cap all apply.

**Limitation.** Only sites that publish a feed, and there is no discovery
step without a search provider — feed URLs are added per business. This is
the most promising source for this product and the least populated, because
it needs someone to name the feeds.

### Search discovery — needs a key

**Method.** A licensed search index. Brave Search API is implemented, with
the key in `SOCIAL_SEARCH_API_KEY` and sent as `X-Subscription-Token`.

**Why not Google or Bing directly.** Both prohibit automated querying of
their result pages in their terms, and the compliant alternatives closed:
Microsoft retired the Bing Search APIs in **August 2025**, and Google ended
whole-web Custom Search JSON queries in **January 2026**. There is no
SERP-scraping fallback in this codebase and there should not be one.

**Limitations.** Brave removed its free tier in February 2026; a paid plan
with monthly credits is required, and attribution is a condition of the free
credits. For walled gardens the index returns what the platform allowed it to
see — usually a title and a snippet, not the post. The connector does not
then fetch the page for more.

### Manual links — always available

A person pastes a public URL they are entitled to read. Nothing is fetched on
a timer: a `link` watch is skipped by the collector by design. This is the
compliant fallback for every platform below, and the only way their content
enters the product.

---

## The unavailable platforms

### YouTube

`youtube.com/robots.txt` contains `Disallow: /feeds/videos.xml` under
`User-agent: *`. The per-channel Atom feed is published for human-driven feed
readers; this platform is a scheduled server-side collector, and the fetcher
honours robots.txt for every collector with no opt-out.

**This was found by running it, not by reading about it.** The connector was
written on the assumption that an official feed with no access control was
ordinary feed consumption; the first live call was refused. The connector is
kept in the tree and is unreachable — the registry refuses first and
robots.txt would refuse again — because the position is about robots.txt
rather than about the code.

*Compliant alternative:* the YouTube Data API with a key, governed by its own
terms rather than by robots.txt.

### Reddit

No compliant automated route remains, and this changed recently enough to be
worth stating precisely:

* **May 2026** — unauthenticated `.json` endpoints began returning 403.
* **13 November 2026** — RSS feeds withdrawn, described by Reddit as a
  scraping surface.
* **March 2027** — remaining public Data API access scheduled to close.
* robots.txt blocks crawlers that will not agree to its AI terms.

*Compliant alternative:* license the Data API from Reddit, or add threads as
manual links.

### X (Twitter)

The current terms prohibit crawling and scraping without prior written
consent and specify liquidated damages per million posts accessed. Earlier
terms deferred to robots.txt; these do not. Third-party front ends do not
change the position — they are subject to the same terms.

*Compliant alternative:* the official API, or manual links.

### Facebook and Instagram

Meta's terms prohibit automated collection without written permission, and
robots.txt disallows substantially all crawling. **A page being publicly
readable does not make automated collection permitted** — this is the single
most common misunderstanding in this area.

*Compliant alternative:* the Graph API with a page access token the page
owner grants.

### LinkedIn

The user agreement prohibits scraping and automated data collection, and
LinkedIn enforces it actively. The *hiQ* litigation concerned the Computer
Fraud and Abuse Act, not LinkedIn's contract, which still binds anyone using
the service — a distinction often lost in summaries of that case.

*Compliant alternative:* an official Marketing Developer Platform integration.

### TikTok

The terms prohibit automated scraping of platform data.

*Compliant alternative:* the Research API, for those who qualify.

---

## Rate limits and caching

* Six-hourly collection, set per platform in the registry (`poll_minutes`).
* A per-host delay of at least 5 seconds, slower than the news crawler.
* At most 25 items per poll per watch.
* Conditional requests where the source supports them.
* Deduplication on the canonical URL, so re-reading a feed stores nothing new.
* A prefilter in front of the model, so a hashtag stream full of other
  people's hobbies does not cost a model call each.

## What still needs manual configuration

| Thing | How | Without it |
|---|---|---|
| `SOCIAL_SEARCH_API_KEY` | A Brave Search API key | Search discovery is off and says so |
| `SOCIAL_MASTODON_INSTANCE` | Defaults to `mastodon.social` | Uses the default instance |
| Web feed watches | Add per business on the social page | No blog or forum coverage |
| Manual links | Paste public URLs | Nothing from the prohibited platforms |
