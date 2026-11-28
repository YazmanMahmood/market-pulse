"use client";

import { useState } from "react";

import { AnalysisBlock } from "@/components/intelligence";
import { IconExternal, IconEyeOff } from "@/components/icons";
import { Badge, Note, SourceLink, type Tone } from "@/components/ui";
import { formatDate, hostOf, ratio, relativeTime } from "@/lib/format";
import type { Finding, FindingStance, ImpactLevel } from "@/lib/api";

/**
 * A finding card.
 *
 * The layout is the argument. What a publisher reported sits at the top,
 * unqualified, with its source. Everything the model concluded sits below a
 * labelled divider, in a tinted block, and carries its assumptions. A
 * reader who stops halfway has read only facts; a reader who goes on knows
 * exactly where the reading starts.
 *
 * `positive_impact` and `negative_impact` are shown side by side when both
 * are present, because most real developments cut both ways and picking one
 * for the reader loses the half they needed.
 */

export const STANCE_LABEL: Record<FindingStance, string> = {
  opportunity: "Opportunity",
  threat: "Threat",
  mixed: "Mixed",
  neutral: "Noted",
};

export const STANCE_TONE: Record<FindingStance, Tone> = {
  opportunity: "good",
  threat: "critical",
  mixed: "serious",
  neutral: "neutral",
};

const IMPACT_LABEL: Record<ImpactLevel, string> = {
  low: "Low impact",
  medium: "Medium impact",
  high: "High impact",
  critical: "Critical",
};

export function StanceBadge({ stance }: { stance: FindingStance }) {
  return (
    <Badge tone={STANCE_TONE[stance]} solid>
      {STANCE_LABEL[stance]}
    </Badge>
  );
}

export function FindingCard({
  finding,
  onDismiss,
}: {
  finding: Finding;
  onDismiss?: (id: string) => void;
}) {
  const [showWorking, setShowWorking] = useState(false);
  const { facts, interpretation } = finding;
  const bothWays = Boolean(interpretation.positive_impact && interpretation.negative_impact);

  return (
    <article className="card card-hover print-break p-4 sm:p-5">
      {/* --- Collected. The publisher's report, unqualified. --- */}
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <StanceBadge stance={interpretation.stance} />
        <Badge
          tone={
            interpretation.impact_level === "critical"
              ? "critical"
              : interpretation.impact_level === "high"
                ? "serious"
                : "neutral"
          }
        >
          {IMPACT_LABEL[interpretation.impact_level]}
        </Badge>
        {interpretation.affected_cities.length > 0 ? (
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {interpretation.affected_cities.join(", ")}
          </span>
        ) : null}
        <span
          className="ml-auto shrink-0 text-[11px]"
          style={{ color: "var(--color-ink-muted)" }}
          title={formatDate(facts.happened_on)}
        >
          {relativeTime(facts.happened_on)}
        </span>
      </header>

      <h3 className="mt-2.5 text-[15px] leading-snug font-semibold tracking-[-0.01em]">
        {facts.what_happened}
      </h3>

      <p className="mt-1.5 text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
        Reported by {facts.who_announced ?? facts.source_name} &middot;{" "}
        <SourceLink href={facts.source_url} className="inline-flex items-center gap-1">
          {hostOf(facts.source_url)}
          <IconExternal size={10} />
        </SourceLink>
      </p>

      {/* --- Interpretation. Everything below here was written by a model. --- */}
      <AnalysisBlock producer={interpretation.producer} model={interpretation.model}>
        <p className="mt-2 text-[13px] leading-relaxed">{interpretation.why_it_matters}</p>

        {interpretation.positive_impact || interpretation.negative_impact ? (
          <div className={`mt-3 grid gap-3 ${bothWays ? "sm:grid-cols-2" : ""}`}>
            {interpretation.positive_impact ? (
              <Impact
                label="Could help"
                tone="var(--color-good-ink)"
                text={interpretation.positive_impact}
              />
            ) : null}
            {interpretation.negative_impact ? (
              <Impact
                label="Could hurt"
                tone="var(--color-critical-ink)"
                text={interpretation.negative_impact}
              />
            ) : null}
          </div>
        ) : null}

        {interpretation.recommended_action ? (
          <p
            className="mt-3 rounded-md border px-2.5 py-2 text-[13px] leading-relaxed"
            style={{
              borderColor: "var(--color-hairline)",
              backgroundColor: "var(--color-surface)",
            }}
          >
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
            <div>
              <p className="font-semibold">Evidence</p>
              <ul className="mt-1 space-y-0.5">
                {facts.evidence.map((item, index) => (
                  <li key={index}>
                    {item.kind ?? "source"}
                    {item.tool ? ` via ${item.tool}` : ""}
                    {item.url ? (
                      <>
                        {" — "}
                        <SourceLink href={item.url}>{hostOf(item.url)}</SourceLink>
                      </>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
            <Note>
              Written by {interpretation.producer}
              {interpretation.model ? ` (${interpretation.model})` : ""} from the source above and
              your business profile. The headline, publisher and date are copied from what the
              platform collected; everything in this panel is inference.
            </Note>
          </div>
        ) : null}
      </AnalysisBlock>
    </article>
  );
}

function Impact({ label, tone, text }: { label: string; tone: string; text: string }) {
  return (
    <div
      className="rounded-md border px-2.5 py-2"
      style={{ borderColor: "var(--color-hairline)", backgroundColor: "var(--color-surface)" }}
    >
      <p className="text-[11px] font-semibold" style={{ color: tone }}>
        {label}
      </p>
      <p className="mt-0.5 text-[12px] leading-relaxed">{text}</p>
    </div>
  );
}

export function FindingList({
  findings,
  onDismiss,
  empty,
}: {
  findings: Finding[];
  onDismiss?: (id: string) => void;
  empty: React.ReactNode;
}) {
  if (findings.length === 0) return <>{empty}</>;
  return (
    <div className="stagger space-y-2.5">
      {findings.map((finding) => (
        <FindingCard key={finding.id} finding={finding} onDismiss={onDismiss} />
      ))}
    </div>
  );
}
