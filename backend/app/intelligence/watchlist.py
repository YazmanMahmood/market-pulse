"""Watch topics: what an owner asked to be watched, in their own words.

The platform's two existing sources of "what to look for" are the industry
catalog and the configuration a model writes from the onboarding
conversation. Neither is editable by the person who knows the business. This
module is the third, and it is the only one the owner controls.

Matching is the same literal, phrase-level matching the rest of the product
uses, for the same reason: a term either appears in the publisher's words or
it does not, and the term that matched is recorded so the resulting claim
can be traced. Nothing here infers or expands -- "PSO" does not match
"Pakistan State Oil" unless the owner adds both, which is a limitation worth
having over a synonym table nobody can audit.

Normalisation is deliberately shallow: case, whitespace and the Unicode
dashes a CMS substitutes. It is *not* stemmed. An owner who types "cement
bags" and means "cement" has said something slightly different, and the
honest response is to match what they typed and show them the match count,
not to guess wider and be unable to explain the result.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.enums import NAMED_PARTY_WATCH_KINDS, WatchKind, WatchOrigin
from app.db.models.watch import WatchTopic
from app.matching.keywords import is_standalone_match
from app.text.normalize import fold_separators

#: Shorter than this and a term matches half the archive. The same floor the
#: catalog scanner uses, and for the same reason.
MIN_TERM_LENGTH = 3
MAX_TERM_LENGTH = 160

#: A business cannot watch more than this. Not a licensing limit: every
#: active term is scanned against every candidate insight on every matching
#: pass, and a list long enough to match everything is the same as no list.
MAX_ACTIVE_TOPICS = 60


def normalise_term(value: str) -> str:
    """The folded form stored in `term` and scanned for.

    The same fold the event-taxonomy scanner uses, so a supplier an owner
    types as "Agha-Steel" matches a headline that spells it with a space.
    """
    return fold_separators(value)


@dataclass(frozen=True, slots=True)
class TopicHit:
    """One watched term found in one story."""

    topic_id: object
    kind: WatchKind
    label: str
    term: str
    #: True when the term was in the headline rather than only the summary.
    in_title: bool

    @property
    def is_named_party(self) -> bool:
        return self.kind in NAMED_PARTY_WATCH_KINDS

    @property
    def reaches_past_the_industry_gate(self) -> bool:
        """Whether this hit alone justifies showing a cross-industry story.

        Both conditions are required and neither is negotiable. The kind
        must name a specific organisation, because "diesel" appearing in a
        healthcare story is a coincidence and "Attock Refinery" is not. And
        it must be in the headline, because a company named in passing in a
        summary is how a feed fills with stories that merely mention
        someone. See `matching/relevance` for what the exception costs.
        """
        return self.is_named_party and self.in_title


@dataclass(frozen=True, slots=True)
class Watchlist:
    """A business's active topics, loaded once per matching run."""

    topics: tuple[WatchTopic, ...] = ()

    @classmethod
    def load(cls, session: Session, business_id: object) -> Watchlist:
        rows = session.scalars(
            select(WatchTopic)
            .where(WatchTopic.business_id == business_id, WatchTopic.active.is_(True))
            .order_by(WatchTopic.kind, WatchTopic.term)
        ).all()
        return cls(topics=tuple(rows))

    def __bool__(self) -> bool:
        return bool(self.topics)

    def scan(self, title: str | None, summary: str | None) -> list[TopicHit]:
        """Every watched term that appears in this story."""
        folded_title = normalise_term(title or "")
        folded_summary = normalise_term(summary or "")
        hits: list[TopicHit] = []

        for topic in self.topics:
            in_title = _contains(folded_title, topic.term)
            if not in_title and not _contains(folded_summary, topic.term):
                continue
            hits.append(
                TopicHit(
                    topic_id=topic.id,
                    kind=topic.kind,
                    label=topic.label,
                    term=topic.term,
                    in_title=in_title,
                )
            )
        return hits

    @property
    def notifying_terms(self) -> frozenset[str]:
        return frozenset(topic.term for topic in self.topics if topic.notify)


def _contains(haystack: str, term: str) -> bool:
    """`term` appears in `haystack` as a standalone phrase.

    The standalone check is the same one the catalog scanner applies: "sand"
    must not match "thousand", and a watched supplier called "Agha Steel"
    must not match inside a longer word. `str.find` in a loop rather than a
    compiled pattern because a watchlist is tens of terms, not thousands,
    and the terms change whenever the owner edits them.
    """
    if not haystack or not term:
        return False
    start = haystack.find(term)
    while start != -1:
        if is_standalone_match(haystack, start, start + len(term)):
            return True
        start = haystack.find(term, start + 1)
    return False


def record_hits(session: Session, hits: list[TopicHit], *, now: datetime | None = None) -> None:
    """Note that these topics matched something.

    A watch that has never fired is the thing an owner most needs to see:
    without the counter, a mistyped supplier name is indistinguishable from
    a supplier who has not been in the news.
    """
    if not hits:
        return
    moment = now or datetime.now(UTC)
    for topic_id in {hit.topic_id for hit in hits}:
        topic = session.get(WatchTopic, topic_id)
        if topic is not None:
            topic.match_count += 1
            topic.last_matched_at = moment


# ---------------------------------------------------------------------------
# Editing
# ---------------------------------------------------------------------------


class WatchlistError(ValueError):
    """A topic could not be added, with a reason meant for the owner."""


def add_topic(
    session: Session,
    business_id: object,
    *,
    kind: WatchKind,
    label: str,
    notify: bool = False,
    origin: WatchOrigin = WatchOrigin.OWNER,
) -> WatchTopic:
    """Add one topic, or return the existing row for the same term.

    Idempotent on (business, kind, term) rather than erroring, because the
    thing an owner does after typing "Attock Refinery" and seeing nothing
    happen is type it again. An existing *generated* row is promoted to
    `owner` when a person adds the same term: the promotion is what stops
    the next configuration rebuild from deleting their entry.
    """
    text = " ".join((label or "").split())
    term = normalise_term(text)
    if len(term) < MIN_TERM_LENGTH:
        raise WatchlistError(
            f"'{text}' is too short to watch; a term of under {MIN_TERM_LENGTH} "
            "characters matches most of the archive"
        )
    if len(term) > MAX_TERM_LENGTH:
        raise WatchlistError(f"a watched term may be at most {MAX_TERM_LENGTH} characters")

    existing = session.scalar(
        select(WatchTopic).where(
            WatchTopic.business_id == business_id,
            WatchTopic.kind == kind,
            WatchTopic.term == term,
        )
    )
    if existing is not None:
        existing.label = text
        existing.notify = notify
        existing.active = True
        if origin is WatchOrigin.OWNER:
            existing.origin = WatchOrigin.OWNER
        return existing

    active = session.scalar(
        select(WatchTopic).where(WatchTopic.business_id == business_id, WatchTopic.active.is_(True))
    )
    if active is not None:
        count = len(Watchlist.load(session, business_id).topics)
        if count >= MAX_ACTIVE_TOPICS:
            raise WatchlistError(
                f"{MAX_ACTIVE_TOPICS} watched topics is the limit; every active term is "
                "scanned against every story, and a list this long stops narrowing anything"
            )

    topic = WatchTopic(
        business_id=business_id,
        kind=kind,
        label=text,
        term=term,
        notify=notify,
        origin=origin,
        active=True,
    )
    session.add(topic)
    session.flush()
    return topic


def sync_generated(
    session: Session, business_id: object, generated: dict[WatchKind, list[str]]
) -> int:
    """Replace the generated topics from the intelligence configuration.

    Owner-added rows are never touched -- the rule `social/watches.py`
    already follows. A generated row the new configuration no longer names
    is deleted rather than deactivated: nothing cites it, and leaving a
    growing list of dead rows behind every regeneration would make the
    owner's own entries hard to find.
    """
    wanted: set[tuple[WatchKind, str]] = set()
    for kind, labels in generated.items():
        for label in labels:
            term = normalise_term(label)
            if MIN_TERM_LENGTH <= len(term) <= MAX_TERM_LENGTH:
                wanted.add((kind, term))

    existing = session.scalars(
        select(WatchTopic).where(
            WatchTopic.business_id == business_id,
            WatchTopic.origin == WatchOrigin.GENERATED,
        )
    ).all()
    owned = {
        (topic.kind, topic.term)
        for topic in session.scalars(
            select(WatchTopic).where(
                WatchTopic.business_id == business_id,
                WatchTopic.origin == WatchOrigin.OWNER,
            )
        ).all()
    }

    changed = 0
    for topic in existing:
        if (topic.kind, topic.term) not in wanted:
            session.delete(topic)
            changed += 1

    have = {(topic.kind, topic.term) for topic in existing}
    for kind, labels in generated.items():
        for label in labels:
            term = normalise_term(label)
            if not (MIN_TERM_LENGTH <= len(term) <= MAX_TERM_LENGTH):
                continue
            if (kind, term) in have or (kind, term) in owned:
                continue
            have.add((kind, term))
            session.add(
                WatchTopic(
                    business_id=business_id,
                    kind=kind,
                    label=" ".join(label.split()),
                    term=term,
                    notify=False,
                    origin=WatchOrigin.GENERATED,
                    active=True,
                )
            )
            changed += 1

    session.flush()
    return changed
