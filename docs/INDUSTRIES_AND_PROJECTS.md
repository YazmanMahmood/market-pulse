# Industries, projects and competitors

Three changes of direction, and what each one does and does not do.

---

## 1. The platform is industry-agnostic

It already was, structurally. `category_key` has always been a config-driven
string validated against YAML at write time, never a database enum, and the
catalog loader reads whatever is in `backend/config/categories/` — "nothing
in the code enumerates categories" is the first comment in every one of those
files. **Shaheen Builders was never hardcoded**: a search for it finds a test
fixture and a placeholder in an onboarding input, and nothing else.

What was actually missing was *industries*. There were four. There are now
twelve:

| Key | Industry | Key | Industry |
|---|---|---|---|
| `construction` | Construction & building materials | `retail` | Retail & wholesale |
| `transport` | Transport & logistics | `agriculture` | Agriculture & agri-business |
| `manufacturing` | Manufacturing & industry | `automotive` | Automotive |
| `fuel` | Fuel & energy | `healthcare` | Healthcare & pharma |
| `food` | Food & grocery | `technology` | Technology & IT services |
| `education` | Education | `trade` | Import & export |

Each carries its own subcategories, cost inputs with English **and Urdu**
keywords, the organisations whose announcements move that market, and event
types mapped to the product tab they belong on.

**Measured effect on real data.** Re-running the tagger over the 711 already
collected articles took tagged events from 90 to 180 and insights from 95 to
182. Every one of the twelve matched something, Urdu included — the tagger
reads `keywords_ur` and lowers its term-length floor for Urdu, so no
translation step was needed.

Two tests used to freeze the four-category list as a literal. They now derive
the expected set from the directory, because a hardcoded list would turn
every new industry file into a failing test — the opposite of what the suite
should protect.

### The business profile got wider

`businesses` now carries `description`, `products_services`,
`target_customers` and `suppliers`. The catalog keys say which industry a
business is in; these say what it actually *does*, which is what lets the
impact analyst tell a cement supplier apart from a builder filed under the
same category. All four are optional — a business that skips them still
works, the analyst just has less to reason with.

---

## 2. Project announcements, and what they mean for *you*

Two tables, and the split between them is the multi-tenant rule made
physical:

* **`project_announcements`** is a public fact — a motorway section approved,
  a refinery upgrade announced. Stored once, shared by every tenant, because
  it is the same event for all of them.
* **`project_impacts`** is private analysis — one business's reading of that
  fact. Unique on `(project, business)`.

That is why the same refinery upgrade comes back as **mixed / medium** for a
Karachi fuel trader (opportunity: steadier diesel and LPG supply; risk:
competition from the refiner's own retail network) and **neutral / low** for
a Lahore builder, from one stored row.

### Extraction is a filter first

Most news is not a project announcement, so the schema's first field is
`is_project` and "no" is the common answer. A keyword prefilter runs before
the model, because the model is the expensive step: in a real run, 128 items
were considered, 16 reached the model, 4 were projects and 10 were correctly
rejected.

### Three rules it holds to

**A proposal is not a project under way.** `status` is extracted from what the
report says, and `proposed` / `approved` / `tendered` /
`under_construction` stay distinct. In a real run two LPG items came back as
`proposed` and the refinery upgrades as `announced`.

**No invented figures.** An investment amount is recorded only when the
report states one, and the original phrase is kept beside it — one row holds
`5.7 ارب ڈالر` exactly as the Urdu source printed it. Nothing is
currency-converted, because "Rs 36 billion" and "$500 million" are different
claims and converting one into the other would be inventing a rate.

**Not every project is a threat.** `mixed` is a first-class answer and the
prompt says so: a new housing scheme is demand for a supplier and
competition for a builder at the same time. `neutral` is encouraged too —
an Amazon Autos launch in the UK came back neutral/low for both demo
businesses rather than being forced into a connection.

### Deduplication

Two passes, because one is not enough:

1. An exact hash of the title's significant words plus the city.
   **Organisation is deliberately not in the key** — one paper named the
   announcing body and another did not, which split a single refinery upgrade
   into two rows during a real run.
2. A fuzzy pass using `same_story`, the headline matcher the insight pipeline
   already uses, scoped to one category. This is what catches "LPG plant"
   against "LPG plant with storage and terminal facilities". It refuses to
   merge two headlines that quote conflicting figures.

---

## 3. Competitors: tracked, not guessed

**There is no automated competitor discovery, deliberately.**

Two things rule it out. The catalog's per-industry `entities` are the
organisations whose announcements move a market — for construction those are
Lucky Cement, Amreli Steels and the like, which are a builder's **suppliers**,
not its rivals. And the brief's own rule is the right one: two firms sharing
an industry does not make them competitors. Generating a list from either
signal would be fabrication dressed as intelligence.

So a competitor enters the system when its owner names it. What the platform
adds is the part that can be done honestly: every article already collected
is searched for that name, and each hit is stored with the publisher, the URL
and the date it ran.

**Verified on real data.** Tracking three real firms against the 711 stored
articles produced five sourced mentions — a PSO supply agreement with Oman,
a government-to-government arrangement, a fuel-theft incident, and a Millat
Tractors product launch — each with its publisher and date.

Matching is conservative: names are compared on word boundaries against a
suffix-stripped normalised form, so "Shaheenabad" does not match "Shaheen
Builders", and a competitor whose name is only generic trade words
("Builders", "National") is tracked but never auto-matched.

---

## Running it

```bash
cd backend
.venv/Scripts/python scripts/pipeline.py                    # everything
.venv/Scripts/python scripts/pipeline.py --skip-projects    # no extraction or assessment
.venv/Scripts/python scripts/pipeline.py --project-limit 30 # cap model calls this run
```

Adding an industry is a YAML file in `backend/config/categories/`. Nothing in
Python needs to change, and no migration is required.
