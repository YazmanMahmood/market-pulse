"use client";

import { type ReactNode, useState } from "react";

import { Sparkline } from "@/components/charts/sparkline";
import { TimeSeriesChart } from "@/components/charts/time-series";
import { IconExternal, IconEyeOff, IconSparkle } from "@/components/icons";
import { Badge, EmptyState, Note, SourceLink, Swatch, Tag, type Tone } from "@/components/ui";
import { decimal, deadlineLabel, formatDate, hostOf, percent, relativeTime } from "@/lib/format";
import type {
  FeedItem,
  FinancialImpact,
  ImpactDirection,
  ImpactLevel,
  Indicator,
  Insight,
  InsightCategory,
  RecommendedAction,
} from "@/lib/api";

/* Re-exported so a page importing the card does not need two imports for
   the empty state that goes under it. */
export { EmptyState, formatDate };

export const CATEGORY_LABELS: Record<InsightCategory, string> = {
  opportunity: "Opportunity",
  risk: "Risk",
  market_trend: "Trend",
  regulatory_update: "Regulation",
  competitor_update: "Competitor",
  cost_change: "Cost",
  industry_intel: "Industry",
};

/**
 * Category colour comes from the validated categorical palette, assigned in
 * slot order and never cycled. The label is always present, so the swatch
 * never carries the meaning on its own — which is also what lets the
 * lower-contrast slots be used here at all.
 */
export const CATEGORY_SLOT: Record<InsightCategory, number> = {
  opportunity: 0,
  risk: 1,
  cost_change: 2,
  regulatory_update: 3,
  market_trend: 4,
  competitor_update: 5,
  industry_intel: 6,
};

export const CATEGORY_COLOUR: Record<InsightCategory, string> = {
  opportunity: "var(--color-s1)",
  risk: "var(--color-s2)",
  cost_change: "var(--color-s3)",
  regulatory_update: "var(--color-s4)",
  market_trend: "var(--color-s5)",
  competitor_update: "var(--color-s6)",
  industry_intel: "var(--color-s7)",
};

export const IMPACT_LABELS: Record<ImpactLevel, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};

export const IMPACT_TONE: Record<ImpactLevel, Tone> = {
  critical: "critical",
  high: "serious",
  medium: "neutral",
  low: "neutral",
};

export function CategoryBadge({ category }: { category: InsightCategory }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold">
      <Swatch colour={CATEGORY_COLOUR[category]} />
      {CATEGORY_LABELS[category]}
    </span>
  );
}

export function ImpactBadge({ level }: { level: ImpactLevel }) {
  return (
    <Badge tone={IMPACT_TONE[level]} solid={level === "critical" || level === "high"}>
      {IMPACT_LABELS[level]} impact
    </Badge>
  );
}

/**
 * What KIND of thing happened, independently of the industry.
 *
 * The second classification axis, and the one that crosses industries: the
 * same label appears on a cement price rise and a diesel notification, so a
 * reader scanning for cost moves can find both. Absent when the classifier
 * could not place the story, which is honest for a background piece and is
 * why there is no "other" badge to fall back on.
 */
export function EventBadge({ insight }: { insight: Insight }) {
  if (!insight.event_taxonomy_key) return null;
  return (
    <Tag title="What kind of event this is, across every industry">
      {insight.event_taxonomy_label ?? insight.event_taxonomy_key.replace(/_/g, " ")}
    </Tag>
  );
}

/**
 * Marks anything that is not a real collection result.
 *
 * Nothing in this product fabricates intelligence, but the schema allows
 * sample rows for local evaluation, so the badge exists and the UI renders
 * it whenever `origin !== "live"`.
 */
export function OriginBadge({ origin }: { origin: string }) {
  if (origin === "live") return null;
  return (
    <Tag title="Not a live collection result — seeded for evaluation">sample data</Tag>
  );
}

const URGENCY_LABELS: Record<string, string> = {
  now: "Now",
  this_week: "This week",
  this_month: "This month",
  monitor: "Monitor",
};

const DIRECTION_LABELS: Record<ImpactDirection, string> = {
  cost_up: "Costs up",
  cost_down: "Costs down",
  demand_up: "Demand up",
  demand_down: "Demand down",
  neutral: "Little effect",
  unclear: "Unclear",
};

/** The headline figure: a range when one is supported, a band otherwise. */
function impactMagnitude(impact: FinancialImpact): string {
  const { revenue_change_pct_low: low, revenue_change_pct_high: high } = impact;
  if (low !== null && high !== null) {
    return `${percent(low, 0)} to ${percent(high, 0)} on revenue`;
  }
  if (impact.magnitude_band === "unquantifiable") return "size not quantifiable";
  return `${impact.magnitude_band} effect`;
}

/**
 * The boundary between what was collected and what was inferred.
 *
 * Everything above this marker came from a named publisher; everything
 * inside it was written by a model. The tinted plane, the label and the
 * assumptions toggle exist so the two cannot be mistaken for one another at
 * a glance — which matters more here than anywhere else in the product.
 */
export function AnalysisBlock({
  producer,
  model,
  children,
  compact = false,
}: {
  producer: string;
  model?: string | null;
  children: ReactNode;
  compact?: boolean;
}) {
  return (
    <section
      className={`mt-3.5 rounded-lg border ${compact ? "p-3" : "p-3.5"}`}
      style={{
        backgroundColor: "var(--color-sunken)",
        borderColor: "var(--color-hairline)",
      }}
    >
      <p
        className="flex items-center gap-1.5 text-[10px] font-semibold tracking-[0.08em] uppercase"
        style={{ color: "var(--color-ink-muted)" }}
      >
        <IconSparkle size={12} />
        AI analysis · {producer}
        {model ? <span className="font-normal normal-case opacity-80">({model})</span> : null}
      </p>
      {children}
    </section>
  );
}

function AnalystPanel({ insight }: { insight: Insight }) {
  const [showAssumptions, setShowAssumptions] = useState(false);
  const impact = insight.financial_impact;
  const actions: RecommendedAction[] = insight.recommended_actions ?? [];

  if (!insight.why_it_matters && !impact && actions.length === 0) return null;

  return (
    <AnalysisBlock producer={insight.producer}>
      {insight.why_it_matters ? (
        <p className="mt-2 text-[13px] leading-relaxed">{insight.why_it_matters}</p>
      ) : null}

      {impact ? (
        <div
          className="mt-3 rounded-md border p-2.5"
          style={{
            borderColor: "var(--color-hairline)",
            backgroundColor: "var(--color-surface)",
          }}
        >
          <p className="flex flex-wrap items-baseline gap-x-1.5">
            <span className="text-[13px] font-semibold">{DIRECTION_LABELS[impact.direction]}</span>
            <span className="text-[13px]" style={{ color: "var(--color-ink-soft)" }}>
              — {impactMagnitude(impact)}
            </span>
          </p>

          <p className="mt-1 text-[12px] leading-relaxed" style={{ color: "var(--color-ink-soft)" }}>
            {impact.basis}
          </p>

          {impact.assumptions.length > 0 ? (
            <>
              <button
                type="button"
                onClick={() => setShowAssumptions((open) => !open)}
                aria-expanded={showAssumptions}
                className="link mt-2 text-[11px]"
              >
                {showAssumptions ? "Hide assumptions" : `Assumptions (${impact.assumptions.length})`}
              </button>
              {showAssumptions ? (
                <ul className="animate-fade mt-1.5 space-y-1">
                  {impact.assumptions.map((assumption) => (
                    <li
                      key={assumption}
                      className="text-[11px] leading-relaxed"
                      style={{ color: "var(--color-ink-soft)" }}
                    >
                      · {assumption}
                    </li>
                  ))}
                </ul>
              ) : null}
            </>
          ) : null}

          <Note className="mt-2">An estimate, not a measured figure.</Note>
        </div>
      ) : null}

      {actions.length > 0 ? (
        <ul className="mt-3 space-y-2">
          {actions.map((action) => (
            <li key={action.action} className="flex gap-2">
              {action.urgency ? (
                <Badge
                  tone={action.urgency === "now" ? "critical" : "neutral"}
                  solid
                  className="mt-px shrink-0"
                >
                  {URGENCY_LABELS[action.urgency] ?? action.urgency}
                </Badge>
              ) : null}
              <div className="min-w-0">
                <p className="text-[13px] leading-snug">{action.action}</p>
                {action.rationale ? (
                  <Note className="mt-0.5">{action.rationale}</Note>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      ) : null}
    </AnalysisBlock>
  );
}

export function InsightCard({
  item,
  onDismiss,
}: {
  item: FeedItem;
  onDismiss?: (id: string) => void;
}) {
  const [showWhy, setShowWhy] = useState(false);
  const { insight } = item;
  const deadline = deadlineLabel(insight.opportunity_deadline);

  return (
    <article className="card card-hover print-break p-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <CategoryBadge category={insight.category} />
        <ImpactBadge level={insight.impact_level} />
        <EventBadge insight={insight} />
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
        <p className="mt-1.5 text-[13px] leading-relaxed" style={{ color: "var(--color-ink-soft)" }}>
          {insight.summary}
        </p>
      ) : null}

      {insight.opportunity_reference || deadline ? (
        <div className="mt-2.5 flex flex-wrap items-center gap-2 text-[11px]">
          {deadline ? (
            <Badge tone={deadline === "closed" ? "neutral" : "accent"} solid>
              {deadline}
            </Badge>
          ) : null}
          {insight.opportunity_reference ? (
            <span className="font-mono" style={{ color: "var(--color-ink-muted)" }}>
              {insight.opportunity_reference}
            </span>
          ) : null}
        </div>
      ) : null}

      <AnalystPanel insight={insight} />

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
        {/* Provenance is not optional chrome: it is how a user checks us. */}
        {insight.evidence.length > 0 ? (
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
            {insight.evidence.map((source, index) => (
              <SourceLink
                key={`${source.url ?? source.source_name}-${index}`}
                href={source.url}
                className="inline-flex items-center gap-1"
              >
                {source.source_name}
                {source.url ? <IconExternal size={10} /> : null}
              </SourceLink>
            ))}
          </div>
        ) : (
          <Note>no source recorded</Note>
        )}

        <div className="no-print ml-auto flex items-center gap-3">
          {item.reasons.length > 0 ? (
            <button
              type="button"
              onClick={() => setShowWhy((open) => !open)}
              aria-expanded={showWhy}
              className="text-[11px] transition-colors hover:text-[var(--color-ink)]"
              style={{ color: "var(--color-ink-muted)" }}
            >
              {showWhy ? "Hide" : "Why this?"}
            </button>
          ) : null}
          {onDismiss ? (
            <button
              type="button"
              onClick={() => onDismiss(insight.id)}
              className="inline-flex items-center gap-1 text-[11px] transition-colors hover:text-[var(--color-ink)]"
              style={{ color: "var(--color-ink-muted)" }}
            >
              <IconEyeOff size={12} />
              Dismiss
            </button>
          ) : null}
        </div>
      </div>

      {showWhy ? (
        <div
          className="animate-fade mt-2.5 rounded-lg p-2.5"
          style={{ backgroundColor: "var(--color-sunken)" }}
        >
          <ul className="space-y-1">
            {item.reasons.map((reason) => (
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
          <Note className="mt-2">
            Relevance {Math.round(item.relevance * 100)}% · matched by {insight.producer}
          </Note>
        </div>
      ) : null}
    </article>
  );
}

export function IndicatorCard({
  indicator,
  showChart = true,
}: {
  indicator: Indicator;
  showChart?: boolean;
}) {
  // An indicator with no collector must not look like a chart that failed to
  // load. It says what is missing and what would fix it.
  if (!indicator.is_live || !indicator.latest) {
    return (
      <div className="card p-4">
        <div className="flex items-baseline justify-between gap-2">
          <p className="text-[13px] font-semibold" style={{ color: "var(--color-ink-soft)" }}>
            {indicator.label}
          </p>
          <Tag>{indicator.unit}</Tag>
        </div>
        <p className="mt-3 text-[13px]" style={{ color: "var(--color-ink-muted)" }}>
          Integration pending
        </p>
        <Note className="mt-1">
          No collector is configured for {indicator.source_name} yet, so there is nothing to plot.
        </Note>
      </div>
    );
  }

  const change = indicator.change_percent;
  const direction =
    change === null || Math.abs(change) < 0.005 ? "flat" : change > 0 ? "up" : "down";
  const series = indicator.series.map((point) => ({ at: point.observed_on, value: point.value }));

  return (
    <div className="card p-4">
      <div className="flex items-baseline justify-between gap-2">
        <p className="min-w-0 truncate text-[13px] font-semibold">{indicator.label}</p>
        <span className="shrink-0 text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
          {indicator.unit}
        </span>
      </div>

      <div className="mt-1.5 flex items-end justify-between gap-3">
        <div className="flex items-baseline gap-2">
          <span className="tnum text-[26px] leading-none font-semibold tracking-[-0.02em]">
            {decimal(indicator.latest.value)}
          </span>
          {change !== null ? (
            <span
              className="tnum flex items-center gap-0.5 text-[13px] font-medium"
              style={{
                color:
                  direction === "flat"
                    ? "var(--color-ink-muted)"
                    : direction === "up"
                      ? "var(--color-serious-ink)"
                      : "var(--color-good-ink)",
              }}
            >
              <span aria-hidden>
                {direction === "up" ? "▲" : direction === "down" ? "▼" : "—"}
              </span>
              {percent(change, 2)}
            </span>
          ) : null}
        </div>
        {!showChart && indicator.series.length > 1 ? (
          <Sparkline values={indicator.series.map((point) => point.value)} />
        ) : null}
      </div>

      {indicator.previous ? (
        <Note className="tnum mt-1">
          previous {decimal(indicator.previous.value)} on {formatDate(indicator.previous.observed_on)}
        </Note>
      ) : (
        <Note className="mt-1">first observation — no history to compare against yet</Note>
      )}

      {showChart && indicator.series.length > 1 ? (
        <TimeSeriesChart
          series={[{ key: indicator.key, label: indicator.label, points: series, area: true }]}
          unit={indicator.unit}
          height={132}
        />
      ) : null}

      <div
        className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[11px]"
        style={{ color: "var(--color-ink-muted)" }}
      >
        <span>
          {indicator.series.length} point{indicator.series.length === 1 ? "" : "s"}
        </span>
        <span aria-hidden>·</span>
        <span>updated {formatDate(indicator.last_updated)}</span>
        <span aria-hidden>·</span>
        {indicator.source_url ? (
          <SourceLink href={indicator.source_url}>{indicator.source_name}</SourceLink>
        ) : (
          <span>{indicator.source_name}</span>
        )}
      </div>
    </div>
  );
}

export function FeedList({
  items,
  empty,
  onDismiss,
}: {
  items: FeedItem[];
  empty: ReactNode;
  onDismiss?: (id: string) => void;
}) {
  if (items.length === 0) return <>{empty}</>;
  return (
    <div className="stagger space-y-2.5">
      {items.map((item) => (
        <InsightCard key={item.insight.id} item={item} onDismiss={onDismiss} />
      ))}
    </div>
  );
}

/** Compact one-line form, for dashboard panels that list rather than read. */
export function InsightRow({ item }: { item: FeedItem }) {
  const { insight } = item;
  return (
    <li
      className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2.5 not-first:border-t"
      style={{ borderColor: "var(--color-hairline)" }}
    >
      <Swatch colour={CATEGORY_COLOUR[insight.category]} />
      <span className="min-w-0 flex-1 truncate text-[13px]">{insight.title}</span>
      <span className="shrink-0 text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
        {hostOf(insight.source_url) !== "—" ? hostOf(insight.source_url) : insight.source_name}
      </span>
      <span className="shrink-0 text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
        {relativeTime(insight.published_at)}
      </span>
    </li>
  );
}
