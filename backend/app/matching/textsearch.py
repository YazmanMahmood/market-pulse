"""Word-level search over stored rows, and the ranking that makes it usable.

Extracted from `app/intelligence/tools.py`, where it was written for the
monitoring agent's `search_*` functions. The historical-search endpoint asks
exactly the same question of exactly the same tables, and two copies of a
ranking rule drift: a query typed into the search box would start returning a
different set from the identical query the agent issues on the user's behalf,
and only one of them would get the fix.

The design is unchanged and the reasoning for it is kept with each function.
In short: `ilike` on content words gives recall and runs identically on
PostgreSQL and SQLite; `coverage` gives precision in Python, where whole-word
matching is available; and `rank` applies a score cliff so a query nothing
answers returns two good rows rather than ten padded ones.

When the archive outgrows this -- the row counts are thousands, not millions
-- a `tsvector` column and a GIN index replace `any_term`, and `coverage`
stays as the re-ranker.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from sqlalchemy import false, or_

# Words that appear in most Pakistani business headlines, or that carry no
# meaning on their own. A term made only of these matches nothing rather than
# everything. Deliberately short: "price", "rate" and "duty" are *not* here,
# because in this corpus they are the signal.
STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "from",
        "with",
        "that",
        "this",
        "into",
        "over",
        "per",
        "its",
        "are",
        "was",
        "were",
        "has",
        "have",
        "new",
        "news",
        "latest",
        "update",
        "updates",
        "report",
        "reports",
        "pakistan",
        "pakistani",
        "pakistans",
    }
)

# Words that are the *subject* of half this archive. They are real search
# terms -- a price story is what most of these queries are after -- but a row
# matching one of them and nothing else has not answered the query. They count
# towards a row's score and cannot qualify it on their own; see `coverage`.
WEAK_WORDS = frozenset(
    {
        "price",
        "prices",
        "pricing",
        "rate",
        "rates",
        "cost",
        "costs",
        "market",
        "markets",
        "business",
        "industry",
        "sector",
        "government",
        "govt",
        "increase",
        "increases",
        "decrease",
        "rise",
        "rises",
        "fall",
        "falls",
        "hike",
        "cut",
        "cuts",
        "import",
        "imports",
        "export",
        "exports",
        "supply",
        "demand",
        "policy",
        "news",
        "company",
    }
)

# Letters, digits and the Arabic block, so Urdu terms tokenise too.
WORD_SPLIT = re.compile(r"[^\w؀-ۿ]+", re.UNICODE)


@lru_cache(maxsize=2048)
def standalone_pattern(word: str) -> re.Pattern[str]:
    """`word` as a whole word, not as part of a longer one.

    The same rule `matching/keywords.py` applies, for the same reason: "sand"
    must not match "thousand", "cut" must not match "circuit", and "rate" must
    not match "corporate". The SQL filter stays a loose `ILIKE` -- word
    boundaries are not portable across PostgreSQL and SQLite -- so this is
    what turns that recall set into an answer.
    """
    return re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.UNICODE)


def tokenise(terms: list[str]) -> list[list[str]]:
    """Each search term as its list of content words.

    The model searches the way a person would -- "ogra diesel notification",
    "import duty on packaging film" -- and a literal `ILIKE '%...%'` on a
    phrase like that matches nothing, because no headline contains those
    exact words in that exact order. The first end-to-end run spent six tool
    calls finding zero rows in an archive that held the story.

    So a term becomes its words, and a row matches when it contains any of
    them. Recall comes from the SQL; precision comes from `coverage`, which
    ranks a row by how much of a *single* term it covers, so a headline
    matching all three words of "ogra diesel notification" outranks one that
    merely says "price".
    """
    groups: list[list[str]] = []
    for term in terms:
        words = [
            word
            for word in WORD_SPLIT.split(term.lower())
            if len(word) >= 3 and word not in STOPWORDS
        ]
        if words:
            groups.append(words)
    return groups


def any_term(column: Any, terms: list[str]) -> Any:
    """Any content word of any term appears in `column`.

    `ilike` rather than a full-text index: this has to run identically on
    PostgreSQL and on the SQLite development database, and the row counts
    here are thousands, not millions. When that stops being true, a `tsvector`
    column and a GIN index replace this one function.
    """
    words = sorted({word for group in tokenise(terms) for word in group})
    if not words:
        # Every term was stopwords. Matching everything would be the wrong
        # answer to a query that asked for nothing.
        return false()
    return or_(*[column.ilike(f"%{word}%") for word in words])


def coverage(groups: list[list[str]], *texts: str | None) -> int:
    """How well a row answers the query: the best single term's coverage.

    Scored per term rather than over all words together, because "diesel
    price" and "port congestion" are two different questions and a row that
    answers one of them completely is more useful than one that half-answers
    both. A complete term match scores an extra point so it sorts first.

    A row must match at least one *distinctive* word to score at all. Without
    that rule, "wheat support price" qualified a story about soybeans, on the
    word "price" alone -- which in a business-news archive is barely a filter.
    Weak words still add to the score once something distinctive has matched,
    so "cement price" still outranks "cement" on a story about both.
    """
    haystack = " ".join(text.lower() for text in texts if text)
    best = 0
    for group in groups:
        matched = [word for word in group if standalone_pattern(word).search(haystack)]
        if not any(word not in WEAK_WORDS for word in matched):
            continue
        best = max(best, len(matched) + 1 if len(matched) == len(group) else len(matched))
    return best


def rank(
    rows: list[Any],
    groups: list[list[str]],
    text_of: Callable[[Any], tuple[str | None, ...]],
    *,
    limit: int,
) -> list[Any]:
    """Best coverage first, and only what is close to the best.

    Two rules, and the second is the one that matters. Rows are ranked by
    coverage, *and then* anything scoring more than one point below the best
    row is dropped -- even if that leaves fewer rows than were asked for.

    Without the cliff, a `limit` of ten is a promise to return ten rows, so a
    query like "cement price lahore" that nothing really answers comes back
    padded with stories that merely say "Lahore". The model then spends real
    tokens reading them, and the honest answer -- that the archive has no
    cement price story -- arrives looking like four weak ones. Returning three
    good rows and stopping is the better failure.

    With no terms the query was not a search, so the rows come back in the
    order the database gave them -- which every caller has already ordered by
    recency.
    """
    if not groups:
        return rows[:limit]
    scored = [(coverage(groups, *text_of(row)), index, row) for index, row in enumerate(rows)]
    hits = [entry for entry in scored if entry[0] > 0]
    if not hits:
        return []
    best = max(entry[0] for entry in hits)
    hits = [entry for entry in hits if entry[0] >= best - 1]
    hits.sort(key=lambda entry: (-entry[0], entry[1]))
    return [row for _score, _index, row in hits[:limit]]
