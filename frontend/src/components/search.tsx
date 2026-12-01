"use client";

import { useState } from "react";

import {
  CategoryBadge,
  EventBadge,
  ImpactBadge,
  OriginBadge,
} from "@/components/intelligence";
import { IconExternal } from "@/components/icons";
import { Badge, Chip, Note, SourceLink, Tag } from "@/components/ui";
import { formatDate, relativeTime } from "@/lib/format";
import type { FacetValue, SearchHit } from "@/lib/api";

/**
 * Rendering for historical search.
 *
 * The one rule this file exists to enforce is that **a result says where it
 * came from and how far that goes**. A search over an archive invites a
 * reader to treat every row as equally solid, and they are not: a
 * regulator's own notice board and a site that republishes other outlets'
 * copy are both in here, and the difference decides what you do next.
 *
 * So every card carries the publisher's tier and the measured reason behind
 * it — "official source" or "national source, 6 consecutive failures" — and
 * the tier is a filter rather than only a label, because the useful action
 * on noticing it is to narrow.
 */

const TIER_LABELS: Record<string, string> = {
  official: "Official",
  wire: "News agency",
  national: "National press",
  trade: "Trade press",
  aggregator: "Aggregator",
  unclassified: "Unclassified",
};

const TIER_TONE: Record<string, "good" | "accent" | "neutral" | "warning"> = {
  official: "good",
  wire: "accent",
  national: "neutral",
  trade: "neutral",
  aggregator: "warning",
  unclassified: "warning",
};

export function tierLabel(tier: string | null): string {
  if (!tier) return TIER_LABELS.unclassified;
  return TIER_LABELS[tier] ?? tier;
}

/** The publisher's standing, with the reason it holds, as one badge. */
export function CredibilityBadge({ hit }: { hit: SearchHit }) {
  const tier = hit.source_tier ?? "unclassified";
  return (
    <Badge tone={TIER_TONE[tier] ?? "neutral"} solid={tier === "official"}>
      <span title={hit.source_credibility_reason}>{tierLabel(hit.source_tier)}</span>
    </Badge>
  );
}

export function SearchResultCard({ hit }: { hit: SearchHit }) {
  const [showWhy, setShowWhy] = useState(false);
  const { insight } = hit;
  const hasReasons = hit.reasons.length > 0;

  return (
    <article className="card card-hover p-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <CategoryBadge category={insight.category} />
        <ImpactBadge level={insight.impact_level} />
        <EventBadge insight={insight} />
        <CredibilityBadge hit={hit} />
        <OriginBadge origin={insight.origin} />
        <span
          className="ml-auto shrink-0 text-[11px]"
          style={{ color: "var(--color-ink-muted)" }}
          title={formatDate(insight.published_at)}
        >
          {relativeTime(insight.published_at)}
        </span>
      </div>

      <h3 className="mt-2.5 text-[15px] leading-snug font-semibold tracking-[-0.01em]">
        {insight.title}
      </h3>

      {insight.summary && insight.summary !== insight.title ? (
        <p
          className="mt-1.5 text-[13px] leading-relaxed"
          style={{ color: "var(--color-ink-soft)" }}
        >
          {insight.summary}
        </p>
      ) : null}

      {insight.input_keys.length > 0 ? (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {insight.input_keys.map((key) => (
            <Tag key={key}>{key.replace(/_/g, " ")}</Tag>
          ))}
        </div>
      ) : null}

      <div
        className="mt-3.5 flex flex-wrap items-center gap-x-4 gap-y-2 border-t pt-2.5"
        style={{ borderColor: "var(--color-hairline)" }}
      >
        <SourceLink href={insight.source_url} className="inline-flex items-center gap-1">
          {insight.source_name}
          {insight.source_url ? <IconExternal size={10} /> : null}
        </SourceLink>
        <Note>{hit.source_credibility_reason}</Note>

        {hasReasons ? (
          <button
            type="button"
            onClick={() => setShowWhy((open) => !open)}
            aria-expanded={showWhy}
            className="ml-auto text-[11px] transition-colors hover:text-[var(--color-ink)]"
            style={{ color: "var(--color-ink-muted)" }}
          >
            {showWhy ? "Hide" : "Why this?"}
          </button>
        ) : (
          /* Market scope. Saying so matters: without it a reader assumes
             every row was matched to them and wonders why it is here. */
          <Note className="ml-auto">not matched to you — from the market archive</Note>
        )}
      </div>

      {showWhy ? (
        <div
          className="animate-fade mt-2.5 rounded-lg p-2.5"
          style={{ backgroundColor: "var(--color-sunken)" }}
        >
          <ul className="space-y-1">
            {hit.reasons.map((reason) => (
              <li
                key={reason.kind + reason.detail}
                className="text-[11px]"
                style={{ color: "var(--color-ink-soft)" }}
              >
                <span style={{ color: "var(--color-ink-muted)" }}>{reason.kind}:</span>{" "}
                {reason.detail}
              </li>
            ))}
          </ul>
          {hit.relevance !== null ? (
            <Note className="mt-2">Relevance {Math.round(hit.relevance * 100)}%</Note>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}

/**
 * One facet group.
 *
 * Counts are leave-one-out — what you would get if you added this value to
 * the filters already applied — so a selected value still shows its
 * siblings' real counts rather than zeroes. A group with nothing in it is
 * not rendered at all: an empty heading reads as a broken filter.
 */
export function FacetGroup({
  title,
  values,
  selected,
  onToggle,
  labelOf,
}: {
  title: string;
  values: FacetValue[];
  selected: string[];
  onToggle: (key: string) => void;
  labelOf?: (value: FacetValue) => string;
}) {
  if (values.length === 0) return null;
  return (
    <div>
      <p className="label mb-2">{title}</p>
      <div className="flex flex-wrap gap-1.5">
        {values.map((value) => (
          <Chip
            key={value.key}
            selected={selected.includes(value.key)}
            onClick={() => onToggle(value.key)}
            count={value.count}
          >
            {labelOf ? labelOf(value) : value.label}
          </Chip>
        ))}
      </div>
    </div>
  );
}
