"use client";

import { useState } from "react";

import { MiniBars } from "@/components/charts/sparkline";
import { StackedBars, type StackLayer } from "@/components/charts/stacked-bars";
import { AnalysisBlock } from "@/components/intelligence";
import { IconExternal, IconEyeOff } from "@/components/icons";
import { Badge, Note, SourceLink, Tag, type Tone } from "@/components/ui";
import { formatDate, formatDayMonth, hostOf, ratio, relativeTime } from "@/lib/format";
import type {
  CompetitorActivity,
  FindingStance,
  SocialEvent,
  SocialFinding,
  SocialPlatform,
  SocialSentiment,
} from "@/lib/api";

/**
 * Social intelligence rendering.
 *
 * Two rules the components below exist to keep.
 *
 * **A post and a reading are never the same block.** What someone actually
 * posted sits at the top with its author, date and link; everything the
 * model concluded sits in a labelled panel underneath. The excerpt shown is
 * the bounded one the backend stored, not a copy of the post.
 *
 * **An unavailable platform explains itself.** `PlatformNotice` renders the
 * reason a source cannot be collected, because showing nothing would imply
 * a quiet week on LinkedIn rather than a platform whose terms forbid us
 * reading it.
 *
 * Nothing here displays likes, shares or follower counts, because none are
 * collected and the types have no field for them.
 */

const SENTIMENT_LABEL: Record<SocialSentiment, string> = {
  positive: "Reads positive",
  negative: "Reads negative",
  mixed: "Reads mixed",
  neutral: "Reads neutral",
  unclear: "No clear sentiment",
};

const SENTIMENT_TONE: Record<SocialSentiment, Tone> = {
  positive: "good",
  negative: "critical",
  mixed: "serious",
  neutral: "neutral",
  unclear: "neutral",
};

/** Fixed layer order for the sentiment chart, so columns stay comparable. */
export const SENTIMENT_LAYERS: StackLayer[] = [
  { key: "positive", label: "positive", colour: "var(--color-good)" },
  { key: "negative", label: "negative", colour: "var(--color-critical)" },
  { key: "mixed", label: "mixed", colour: "var(--color-serious)" },
  { key: "neither", label: "neither", colour: "var(--color-grid)" },
];

export const CATEGORY_LABEL: Record<string, string> = {
  competitor_announcement: "Competitor",
  new_product_or_service: "New product",
  pricing_or_promotion: "Pricing",
  customer_complaint: "Complaint",
  industry_discussion: "Industry talk",
  project_announcement: "Project",
  opportunity: "Opportunity",
  negative_signal: "Negative signal",
  regulatory_discussion: "Regulation",
  supply_chain: "Supply chain",
  threat: "Threat",
  not_relevant: "Not relevant",
};

const STANCE_TONE: Record<FindingStance, Tone> = {
  opportunity: "good",
  threat: "critical",
  mixed: "serious",
  neutral: "neutral",
};

export function SocialCard({
  finding,
  onDismiss,
}: {
  finding: SocialFinding;
  onDismiss?: (id: string) => void;
}) {
  const [showWorking, setShowWorking] = useState(false);
  const { facts, interpretation } = finding;

  return (
    <article className="card card-hover print-break p-4 sm:p-5">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Tag>{facts.platform}</Tag>
        <Tag>{CATEGORY_LABEL[interpretation.category] ?? interpretation.category}</Tag>
        <Badge tone={SENTIMENT_TONE[interpretation.sentiment]}>
          {SENTIMENT_LABEL[interpretation.sentiment]}
        </Badge>
        {interpretation.location ? (
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {interpretation.location}
          </span>
        ) : null}
        <span
          className="ml-auto shrink-0 text-[11px]"
          style={{ color: "var(--color-ink-muted)" }}
          title={facts.posted_at ? formatDate(facts.posted_at) : undefined}
        >
          {facts.posted_at ? relativeTime(facts.posted_at) : "date not published"}
        </span>
      </header>

      {/* What was actually posted. */}
      <p className="mt-2.5 text-[13px] leading-relaxed">{facts.excerpt ?? facts.title}</p>
      <p className="mt-1.5 text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
        {facts.author_handle ? `@${facts.author_handle}` : (facts.author_name ?? "unknown author")}
        {facts.source_name ? ` on ${facts.source_name}` : null} &middot;{" "}
        <SourceLink href={facts.source_url} className="inline-flex items-center gap-1">
          {hostOf(facts.source_url)}
          <IconExternal size={10} />
        </SourceLink>
      </p>

      {/* Everything below here was written by a model. */}
      <AnalysisBlock producer={interpretation.producer} model={interpretation.model}>
        <p className="mt-2 text-[13px] leading-relaxed">{interpretation.summary}</p>

        {interpretation.business_impact ? (
          <p className="mt-2.5 text-[12px] leading-relaxed">
            <span className="font-semibold">Could mean: </span>
            {interpretation.business_impact}
          </p>
        ) : null}
        {interpretation.recommended_action ? (
          <p className="mt-1.5 text-[12px] leading-relaxed">
            <span className="font-semibold">Suggested: </span>
            {interpretation.recommended_action}
          </p>
        ) : null}

        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1">
          <button
            type="button"
            onClick={() => setShowWorking((open) => !open)}
            aria-expanded={showWorking}
            className="link text-[11px]"
          >
            {showWorking ? "Hide the working" : "What is this based on?"}
          </button>
          <span className="tnum text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            importance {ratio(interpretation.importance)}
          </span>
          {interpretation.confidence !== null ? (
            <span className="tnum text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
              confidence {ratio(interpretation.confidence)}
            </span>
          ) : null}
          {onDismiss ? (
            <button
              type="button"
              onClick={() => onDismiss(finding.id)}
              className="no-print ml-auto inline-flex items-center gap-1 text-[11px]"
              style={{ color: "var(--color-ink-muted)" }}
            >
              <IconEyeOff size={12} />
              Dismiss
            </button>
          ) : null}
        </div>

        {showWorking ? (
          <div
            className="animate-fade mt-3 space-y-2 text-[12px]"
            style={{ color: "var(--color-ink-soft)" }}
          >
            {interpretation.assumptions.length > 0 ? (
              <div>
                <p className="font-semibold">Assumptions</p>
                <ul className="mt-1 list-inside list-disc space-y-0.5">
                  {interpretation.assumptions.map((assumption, index) => (
                    <li key={index}>{assumption}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            <p>
              Collected from {facts.platform}
              {facts.method ? ` by ${facts.method.replace(/_/g, " ")}` : null} on{" "}
              {formatDate(facts.collected_at)}. The quoted text is a bounded excerpt stored under
              that source&rsquo;s terms, not a copy of the whole post.
            </p>
            <Note>
              Written by {interpretation.producer}
              {interpretation.model ? ` (${interpretation.model})` : null}. No engagement data is
              collected from any source, so nothing here counts likes, shares or followers.
            </Note>
          </div>
        ) : null}
      </AnalysisBlock>
    </article>
  );
}

/**
 * Why a platform shows nothing.
 *
 * A source that cannot be collected legally or reliably is shown as
 * unavailable with the limitation, never as an empty feed that implies we
 * looked and found nothing.
 */
export function PlatformNotice({ platform }: { platform: SocialPlatform }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="card p-4">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="text-[13px] font-semibold">{platform.label}</span>
        <Badge
          tone={
            platform.status === "supported"
              ? "good"
              : platform.status === "key_required"
                ? "warning"
                : "neutral"
          }
          solid
        >
          {platform.collectable
            ? "monitored"
            : platform.status === "key_required"
              ? "needs a key"
              : "unavailable"}
        </Badge>
        {platform.watch_count > 0 ? (
          <span className="tnum ml-auto text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {platform.watch_count} watched
          </span>
        ) : null}
      </div>

      <p className="mt-1.5 text-[12px] leading-relaxed" style={{ color: "var(--color-ink-muted)" }}>
        {platform.unavailable_reason ?? platform.limitations}
      </p>

      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="link mt-2 text-[11px]"
      >
        {open ? "Hide detail" : "On what basis?"}
      </button>

      {open ? (
        <div
          className="animate-fade mt-2 space-y-1.5 text-[11px]"
          style={{ color: "var(--color-ink-soft)" }}
        >
          <p>{platform.basis}</p>
          {platform.stores.length > 0 ? (
            <p>
              <span className="font-semibold">Stored: </span>
              {platform.stores.join(", ").replace(/_/g, " ")}
            </p>
          ) : null}
          {platform.never_stores.length > 0 ? (
            <p>
              <span className="font-semibold">Never stored: </span>
              {platform.never_stores.join(", ").replace(/_/g, " ")}
            </p>
          ) : null}
          <Note>Terms last checked {formatDate(platform.checked_on)}.</Note>
        </div>
      ) : null}
    </div>
  );
}

/** A day-by-day sentiment mix. Counts findings, never reactions. */
export function SentimentBars({
  points,
  height = 110,
}: {
  points: {
    day: string;
    positive: number;
    negative: number;
    mixed: number;
    neutral: number;
    unclear: number;
  }[];
  height?: number;
}) {
  if (points.length === 0) return null;

  return (
    <div>
      <StackedBars
        height={height}
        unit="posts"
        dateLabels
        layers={SENTIMENT_LAYERS}
        columns={points.map((point) => ({
          key: point.day,
          values: {
            positive: point.positive,
            negative: point.negative,
            mixed: point.mixed,
            neither: point.neutral + point.unclear,
          },
        }))}
      />
      <Note className="mt-1">
        How many posts read each way per day. Not a count of likes or shares &mdash; none of the
        permitted sources publish those.
      </Note>
    </div>
  );
}

/**
 * A grouped report: several posts about one development.
 *
 * The thing to show above a feed, because it is the unit a reader can act
 * on. `finding_count` plus the date span is the change-over-time part: five
 * posts in an hour and five over a fortnight are different developments,
 * and a count alone cannot tell them apart.
 */
export function ReportCard({
  event,
  onDismiss,
}: {
  event: SocialEvent;
  onDismiss?: (id: string) => void;
}) {
  const sameDay = event.first_seen.slice(0, 10) === event.last_seen.slice(0, 10);

  return (
    <article className="card card-hover print-break p-4">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Badge tone={STANCE_TONE[event.stance]} solid>
          {event.stance}
        </Badge>
        <Tag>{CATEGORY_LABEL[event.category] ?? event.category}</Tag>
        {event.competitor_name ? <Tag>{event.competitor_name}</Tag> : null}
        {event.alerted_at ? <Badge tone="warning">alerted</Badge> : null}
        <span
          className="tnum ml-auto shrink-0 text-[11px]"
          style={{ color: "var(--color-ink-muted)" }}
        >
          {event.finding_count} post{event.finding_count === 1 ? "" : "s"}
          {sameDay
            ? ` on ${formatDayMonth(event.first_seen)}`
            : ` · ${formatDayMonth(event.first_seen)} to ${formatDayMonth(event.last_seen)}`}
        </span>
      </header>

      <h3 className="mt-2 text-[14px] leading-snug font-semibold">{event.title}</h3>
      <p className="mt-1 text-[13px] leading-relaxed" style={{ color: "var(--color-ink-soft)" }}>
        {event.summary}
      </p>

      {onDismiss ? (
        <button
          type="button"
          onClick={() => onDismiss(event.id)}
          className="no-print mt-2.5 inline-flex items-center gap-1 text-[11px]"
          style={{ color: "var(--color-ink-muted)" }}
        >
          <IconEyeOff size={12} />
          Dismiss report
        </button>
      ) : null}
    </article>
  );
}

/**
 * One competitor's activity per week.
 *
 * A rival getting louder is the question a feed cannot answer, so this is a
 * count per week rather than a list of posts. A competitor with no activity
 * is still shown at zero: absence of noise is information, and hiding the
 * row would look like we had stopped watching.
 */
export function CompetitorActivityRow({ activity }: { activity: CompetitorActivity }) {
  return (
    <li
      className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-4 py-3 not-first:border-t"
      style={{ borderColor: "var(--color-hairline)" }}
    >
      <span className="min-w-0 flex-1 truncate text-[13px] font-medium">{activity.name}</span>
      {!activity.confirmed ? (
        <Tag title="Suggested from your profile; confirm it on the competitors page">
          suggested
        </Tag>
      ) : null}
      {activity.top_category ? (
        <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
          {CATEGORY_LABEL[activity.top_category] ?? activity.top_category}
        </span>
      ) : null}

      <MiniBars
        values={activity.weekly}
        width={72}
        height={20}
        label={`${activity.name}: ${activity.weekly.join(", ")} posts per week, oldest first`}
        titleFor={(index, value) =>
          `week ${index + 1} of ${activity.weekly.length}: ${value} post${value === 1 ? "" : "s"}`
        }
      />

      <span
        className="tnum w-16 shrink-0 text-right text-[12px]"
        style={{ color: "var(--color-ink-muted)" }}
      >
        {activity.findings} post{activity.findings === 1 ? "" : "s"}
      </span>
    </li>
  );
}
