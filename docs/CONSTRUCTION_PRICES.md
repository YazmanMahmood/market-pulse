# Construction prices — source audit and collection

All 58 supplied sources were visited on **2026-11-25** with the application's
own HTTP client, which reads `robots.txt` through the RFC 9309 matcher in
`app/ingest/robots.py` before every request. Nothing behind authentication, a
paywall, a CAPTCHA or an anti-bot wall was touched, and no search-engine
result page was read for prices.

**Four sources publish machine-readable rates.** The other fifty-four do not,
and each is listed below with the reason, so none of this has to be
re-investigated from scratch.

---

## What is collected

| Key | Source | Rows | Type | Verification |
|---|---|---|---|---|
| `apnaghar` | apnagharbuilders.com/material-rates | 56 | observed ranges across 10 material groups | aggregator |
| `kamran_steel` | kamransteel.com | 8 | the mill's own grade rates | **primary** |
| `greyhisaab` | greyhisaab.com | 5 | ranges carrying an explicit city | aggregator |
| `finishes` | finishes.pk | 4 | headline rate plus the band behind it | aggregator |

Categories reached: cement, steel, bricks, aggregate (sand/crush), tiles,
marble, paint, glass, pipes, cables.

### Aggregator is not a synonym for source

Three of the four republish figures they credit to other sites
(`checkprice.pk`, `pricedaan.pk`, `gloriousbuilders.com`, `lifecables.com`,
`icons.com.pk`, …). That credit line is stored verbatim in
`material_prices.upstream_attribution`, and the observation is typed
`aggregated_range` / `aggregator` rather than being presented as a quotation.
Kamran Steel publishes its own mill rates and is the one `primary` source in
the set. The distinction is carried through to the UI, which labels every
figure with what kind of claim it is.

### Dates are not rounded up

These pages date figures either fully ("29 Oct 2026") or by month
("Oct 2026"). A month-only value sets `published_text` and leaves
`published_on` null — turning "Oct 2026" into the 1st would assert a day the
publisher never gave.

---

## Sources that were reachable but publish no usable prices

| Source | Finding |
|---|---|
| **garmala.com/equipment** | Reachable, and its JSON-LD is well-formed — but all ten `Offer` objects quote the identical `"Rs. 25,000 / day"`, and each `name` is the *shop*, not the machine. That is a template default, not a rental rate. Ingesting it would put a fabricated number in the database under a real source's name, so the collector is registered and **disabled**, with that reason in code. |
| **checkprice.pk** | The landing page carries gold, USD and petrol rates, not construction materials. Its construction pages are what other sites credit; a dedicated collector would need those sub-pages mapped first. **Manual integration.** |
| **brighto.com** | A 60 MB page — over the 8 MB response cap, and too large to poll. Paint prices are likely inside its JSON-LD catalogue. **Manual integration.** |
| **pbs.gov.pk** | Reachable. Publishes CPI and SPI as monthly **PDF** press releases; `/cpi` redirects to a PDF. Reading it needs a PDF step this product does not have. |
| **pnd.punjab.gov.pk** | Reachable, and the figures on it are development-scheme budgets in millions ("Rs 36,036.195 million"), not material rates. Not a price source. |
| mapia.pk, constructionbaazar.com, thekeydaar.com, costband.com | Reachable, no rates in the served HTML (client-rendered or behind a form). |
| mapleleafcement, bestway, amrelisteel, mughalsteel, aghasteel, ittefaqsteel | Corporate sites. Cement and steel makers in Pakistan do not publish ex-mill prices; Kamran Steel is the exception. |
| berger, nipponpaint, dulux, master.com.pk, pakistancables, fast-cables, ghaniglass, tariqglass | Brochure and product-catalogue sites, no prices served. |
| ppra.punjab.gov.pk, lda.gop.pk, punjab.gov.pk | Reachable; tender notices, no schedule-of-rates document in the served HTML. |

---

## Sources that could not be accessed

| Source | Reason |
|---|---|
| **olx.com.pk** | HTTP 503 — anti-bot. Not retried or worked around. |
| **facebook.com/marketplace** | `robots.txt` disallows it, and it needs a logged-in session. |
| 6 × `google.com/search?q=…` | Google's `robots.txt` disallows `/search`. Search snippets are also excluded by the brief's own rule, so these were never a price source. Faisal Sanitary, Porta Sanitary, Frontier Ceramics, Popular Pipes and GM Cables therefore have **no source at all** in the supplied list. |
| fccl.com.pk, mastertiles.com, pec.org.pk, nha.gov.pk | HTTP 403. |
| sonex.com.pk | HTTP 404. |
| luckycement.com, cheratcement.com, askaricement.com, ffsteel.com, shabbirtiles.com, nuroa.com.pk, dadex.com | DNS failure, connection reset or timeout — the host did not answer. |
| ratehub.buildcostify.com, ppra.org.pk | `robots.txt` returns an HTML page rather than a robots file. The client treats an unreadable robots as **disallow**, because an HTML error page is not permission. |

### "Blocked" and "unverifiable" are different things

Of the sources above that the client refused, only Facebook and Google
actually *disallow* us. The rest were refused because their `robots.txt`
could not be read at all, and this client fails closed. That is the correct
default — assuming permission from a broken response is how a crawler ends up
somewhere it was not wanted — but it means those hosts may well be
collectable once they are reachable again.

---

## Machinery rentals: nothing usable in the list

Excavators, loaders, bulldozers, cranes, rollers, dump trucks, mixers and
generators were all requested. None of the six machinery sources yields real
per-machine rates: Garmala is the template default described above,
ratehub.buildcostify is robots-unverifiable, ConstructionBaazar and
TheKeydaar serve no rates, and OLX and Facebook Marketplace are closed to us.
**No machinery prices are stored**, and the schema is ready for them
(`PriceType.RENTAL_RATE` exists) whenever a source is found. Rental terms —
period, operator, fuel — would need to be part of `specification` so that
only equivalent terms are compared.

---

## How a price is compared

`material_prices` is append-only. Nothing updates a stored figure.

1. The observation's identity is built from **category, brand, name,
   specification, unit and city**, normalised (`identity_key`).
2. The newest existing observation for that identity is fetched.
3. `percent_change = ((new - previous) / previous) * 100`, with the absolute
   difference and both timestamps stored alongside.
4. `movement` is `increased`, `decreased`, `unchanged`, or `new_record` when
   there is no history.

A different unit, brand, grade or city is a **different product**, so it gets
its own series rather than being diffed — a per-kg rate compared against a
per-tonne rate would produce a percentage that means nothing.
`tests/unit/test_material_prices.py` pins each of those cases.

### Re-reading an unchanged page is not an observation

`content_hash` covers the figure, both ends of its range, the source URL and
the source's own checked date. A repeat poll of unchanged content produces
the same hash and is rejected by
`uq_material_prices_observation`, so the table does not grow on a schedule.
When a source restates the same price under a *new* checked date, that is a
real reading and is stored as `unchanged` with a zero percent change.

---

## Running it

```bash
cd backend
.venv/Scripts/python scripts/pipeline.py                 # prices run in the pipeline
.venv/Scripts/python scripts/pipeline.py --skip-prices   # everything else only
```

Adding a source means writing a parser in `app/ingest/prices/sources.py` and
registering it in `PRICE_COLLECTORS`. A source that is reachable but
unusable should be registered `enabled=False` with the reason in
`unavailable_reason`, as Garmala is — a silent absence just gets
re-investigated next quarter.
