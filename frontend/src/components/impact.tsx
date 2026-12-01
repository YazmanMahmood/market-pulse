"use client";

import { type ReactNode, useState } from "react";

import { TimeSeriesChart, type TimeSeries } from "@/components/charts/time-series";
import { Badge, Card, DataRow, Note, Panel, SourceLink, Stat, Tag, type Tone } from "@/components/ui";
import type {
  EstimateBasis,
  EventImpactDirection,
  ForecastCheck,
  ImpactAccuracy,
  ImpactEvent,
  ImpactScenario,
  ImpactSeries,
  ImpactSupplyLink,
  MoneyTotal,
  SupplyStatus,
} from "@/lib/api";
import { EMPTY, countOf, formatDate, moneyShort, percent, relativeTime } from "@/lib/format";

/**
 * Impact dashboard pieces.
 *
 * One rule runs through all of them and is worth stating once: **a null
 * money value is not a zero**. It means no turnover was on file to compute
 * against, and the component renders `INSUFFICIENT` — the words, not a dash
 * and not `PKR 0` — with the reason underneath. Every component here that
 * can receive a null amount does this, because the one that forgets is the
 * one that invents a number.
 *
 * The second rule: anything estimated says so. Projections carry an
 * "Estimate" badge, a confidence figure and a range; collected facts carry
 * a source link and a date. They are never rendered in the same visual
 * register, so a reader can tell at a glance which half they are looking at.
 */

export const INSUFFICIENT = "Insufficient data";

const DIRECTION_TONE: Record<EventImpactDirection, Tone> = {
  positive: "good",
  negative: "critical",
  neutral: "neutral",
};

const DIRECTION_LABEL: Record<EventImpactDirection, string> = {
  positive: "Opportunity",
  negative: "Risk",
  neutral: "Neutral",
};

const SUPPLY_TONE: Record<SupplyStatus, Tone> = {
  healthy: "good",
  watch: "warning",
  strained: "serious",
  disrupted: "critical",
  unknown: "neutral",
};

const SUPPLY_LABEL: Record<SupplyStatus, string> = {
  healthy: "Healthy",
  watch: "Watch",
  strained: "Strained",
  disrupted: "Disrupted",
  unknown: "Not assessed",
};

const HORIZON_LABEL: Record<string, string> = {
  immediate: "Days",
  short_term: "Weeks",
  medium_term: "1–6 months",
  long_term: "6 months+",
};

/** A signed percentage, with its sign kept. `percent()` would drop it. */
export function signedPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return EMPTY;
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(digits)}%`;
}

/** A signed PKR amount, or the words that mean we do not know. */
export function signedMoney(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return INSUFFICIENT;
  const sign = value > 0 ? "+" : "-";
  return `${sign}${moneyShort(Math.abs(value))}`;
}

function toneForValue(value: number | null | undefined): Tone {
  if (value === null || value === undefined || value === 0) return "neutral";
  return value > 0 ? "good" : "critical";
}

/**
 * A money tile.
 *
 * Takes the whole `MoneyTotal` rather than a number so it can say what the
 * total does not cover: "across 4 of 7 events" is the difference between a
 * figure a reader can act on and one that quietly treats three events as
 * worth nothing.
 */
export function MoneyStat({
  total,
  label,
  caption,
  unavailableReason,
}: {
  total: MoneyTotal;
  label: string;
  caption?: ReactNode;
  unavailableReason?: string | null;
}) {
  const available = total.amount !== null;
  const covered = total.priced_events + total.unpriced_events;

  return (
    <Card>
      <div className="flex flex-col gap-1">
        <span className="text-[11px] uppercase tracking-wide" style={{ color: "var(--color-ink-muted)" }}>
          {label}
        </span>
        <span
          className="text-xl font-semibold tabular-nums"
          style={{
            color: available
              ? `var(--color-${toneForValue(total.amount) === "good" ? "good" : toneForValue(total.amount) === "critical" ? "critical" : "ink"})`
              : "var(--color-ink-muted)",
          }}
        >
          {available ? signedMoney(total.amount) : INSUFFICIENT}
        </span>

        {available && total.low !== null && total.high !== null ? (
          <span className="text-[11px] tabular-nums" style={{ color: "var(--color-ink-muted)" }}>
            Range {signedMoney(total.low)} to {signedMoney(total.high)}
          </span>
        ) : null}

        {available && total.unpriced_events > 0 ? (
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            Across {total.priced_events} of {covered} events; the rest have no turnover to
            price against.
          </span>
        ) : null}

        {!available && unavailableReason ? (
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {unavailableReason}
          </span>
        ) : null}

        {caption ? (
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {caption}
          </span>
        ) : null}
      </div>
    </Card>
  );
}

/** The supply-chain health indicator. */
export function SupplyHealth({
  status,
  score,
  linksAffected,
  maxDelayDays,
}: {
  status: SupplyStatus;
  score: number | null;
  linksAffected: number;
  maxDelayDays: number | null;
}) {
  const known = score !== null;

  return (
    <Card>
      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-2">
          <span
            className="text-[11px] uppercase tracking-wide"
            style={{ color: "var(--color-ink-muted)" }}
          >
            Supply chain
          </span>
          <Badge tone={SUPPLY_TONE[status]}>{SUPPLY_LABEL[status]}</Badge>
        </div>

        {known ? (
          <>
            <span className="text-xl font-semibold tabular-nums">{score.toFixed(0)}/100</span>
            <div
              className="h-1.5 w-full overflow-hidden rounded-full"
              style={{ background: "var(--color-surface-sunken)" }}
            >
              <div
                className="h-full rounded-full transition-all"
                style={{
                  width: `${Math.max(2, Math.min(100, score))}%`,
                  background: `var(--color-${SUPPLY_TONE[status] === "good" ? "good" : SUPPLY_TONE[status] === "critical" ? "critical" : "warning"})`,
                }}
              />
            </div>
            <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
              {linksAffected === 0
                ? "No individual suppliers or materials flagged."
                : `${linksAffected} supplier${linksAffected === 1 ? "" : "s"}, route${linksAffected === 1 ? "" : "s"} or material${linksAffected === 1 ? "" : "s"} flagged`}
              {maxDelayDays ? ` · up to ${maxDelayDays.toFixed(0)} days of added delay` : ""}
            </span>
          </>
        ) : (
          <>
            <span className="text-base font-medium" style={{ color: "var(--color-ink-muted)" }}>
              {INSUFFICIENT}
            </span>
            <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
              No analysed event in this window said anything about supply. That is not the
              same as a healthy supply chain.
            </span>
          </>
        )}
      </div>
    </Card>
  );
}

/** Convert an API series to the chart's shape, preserving its kind. */
export function toTimeSeries(series: ImpactSeries[]): TimeSeries[] {
  return series.map((item, index) => ({
    key: item.key,
    label: item.label,
    slot: (index % 8) + 1,
    points: item.points.map((point) => ({ at: point.at, value: point.value })),
  }));
}

/**
 * A chart with its provenance attached.
 *
 * The `estimated` flag is not styling: it puts the word "Estimate" on the
 * panel and the sources underneath, so a projection cannot be mistaken for
 * a measurement by someone scrolling.
 */
export function ChartPanel({
  title,
  hint,
  series,
  estimated = false,
  unit,
  height = 200,
  emptyNote,
  action,
}: {
  title: string;
  hint?: ReactNode;
  series: ImpactSeries[];
  estimated?: boolean;
  unit?: string;
  height?: number;
  emptyNote?: string;
  action?: ReactNode;
}) {
  const sources = Array.from(
    new Set(series.map((item) => item.source).filter((source): source is string => !!source)),
  );

  return (
    <Panel
      title={
        <span className="flex items-center gap-2">
          {title}
          <Badge tone={estimated ? "warning" : "neutral"}>
            {estimated ? "Estimate" : "Observed"}
          </Badge>
        </span>
      }
      hint={hint}
      action={action}
      footer={
        sources.length ? (
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {estimated ? "Projected from" : "Collected from"}: {sources.join(", ")}
          </span>
        ) : null
      }
    >
      <TimeSeriesChart
        series={toTimeSeries(series)}
        unit={unit ?? series[0]?.unit ?? undefined}
        height={height}
        showLegend={series.length > 1}
        emptyNote={
          emptyNote ??
          (estimated
            ? "No estimates in this window yet."
            : "Not enough observations to plot yet.")
        }
      />
    </Panel>
  );
}

/** The three scenarios, as a compact band. */
export function ScenarioBand({ scenarios }: { scenarios: ImpactScenario[] }) {
  if (!scenarios.length) return null;
  const order = ["worst", "most_likely", "best"];
  const sorted = [...scenarios].sort(
    (a, b) => order.indexOf(a.name) - order.indexOf(b.name),
  );

  return (
    <div className="grid gap-2 sm:grid-cols-3">
      {sorted.map((scenario) => (
        <div
          key={scenario.name}
          className="rounded-md border p-2"
          style={{ borderColor: "var(--color-border)" }}
        >
          <div className="flex items-baseline justify-between gap-2">
            <span
              className="text-[11px] uppercase tracking-wide"
              style={{ color: "var(--color-ink-muted)" }}
            >
              {scenario.name === "most_likely" ? "Most likely" : scenario.name}
            </span>
            {scenario.probability !== null ? (
              <span className="text-[10px] tabular-nums" style={{ color: "var(--color-ink-muted)" }}>
                {percent(scenario.probability * 100, 0)}
              </span>
            ) : null}
          </div>
          <div
            className="text-sm font-semibold tabular-nums"
            style={{
              color:
                toneForValue(scenario.revenue_pct) === "good"
                  ? "var(--color-good)"
                  : toneForValue(scenario.revenue_pct) === "critical"
                    ? "var(--color-critical)"
                    : "var(--color-ink)",
            }}
          >
            {signedPercent(scenario.revenue_pct)}
          </div>
          {scenario.narrative ? (
            <p className="mt-1 text-[11px] leading-snug" style={{ color: "var(--color-ink-soft)" }}>
              {scenario.narrative}
            </p>
          ) : null}
        </div>
      ))}
    </div>
  );
}

/** One affected supplier, route or material. */
export function SupplyLinkRow({ link }: { link: ImpactSupplyLink }) {
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-2 border-b py-2 last:border-b-0"
      style={{ borderColor: "var(--color-border)" }}
    >
      <div className="flex min-w-0 flex-col">
        <div className="flex items-center gap-2">
          <span className="truncate text-sm font-medium">{link.name}</span>
          <Tag>{link.kind}</Tag>
          {link.observed ? <Badge tone="neutral">Observed price</Badge> : null}
        </div>
        {link.note ? (
          <span className="truncate text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {link.note}
          </span>
        ) : null}
        {link.alternative ? (
          <span className="text-[11px]" style={{ color: "var(--color-ink-soft)" }}>
            Alternative mentioned: {link.alternative}
          </span>
        ) : null}
      </div>

      <div className="flex shrink-0 items-center gap-3 text-right">
        {link.availability ? <Tag>{link.availability}</Tag> : null}
        {link.delay_days ? (
          <span className="text-[11px] tabular-nums" style={{ color: "var(--color-ink-muted)" }}>
            +{link.delay_days.toFixed(0)}d
          </span>
        ) : null}
        <span
          className="text-sm font-semibold tabular-nums"
          style={{
            color:
              link.change_pct === null
                ? "var(--color-ink-muted)"
                : link.change_pct > 0
                  ? "var(--color-critical)"
                  : "var(--color-good)",
          }}
        >
          {link.change_pct === null ? EMPTY : signedPercent(link.change_pct)}
        </span>
      </div>
    </div>
  );
}

function basisNote(basis: EstimateBasis, baselineNote: string | null): string | null {
  if (basis === "owner_revenue") {
    return baselineNote ? `Rupee figures computed ${baselineNote}.` : null;
  }
  if (basis === "no_revenue_baseline") {
    return "No turnover on file, so this is a percentage estimate only.";
  }
  return null;
}

/**
 * One event-by-event impact report.
 *
 * Laid out as two halves on purpose. The top is collected: what happened,
 * who said it, when, and a link to the source. The bottom is estimated, and
 * everything in it is marked — the badge, the confidence, the band, the
 * assumptions and the gaps. A reader should never have to guess which half
 * a number came from.
 */
export function EventImpactCard({ event }: { event: ImpactEvent }) {
  const [open, setOpen] = useState(false);
  const { facts, estimate } = event;
  const hasMoney = estimate.estimate_basis === "owner_revenue";

  return (
    <Card>
      <div className="flex flex-col gap-3">
        {/* --- Collected ------------------------------------------------ */}
        <div className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={DIRECTION_TONE[estimate.direction]}>
              {DIRECTION_LABEL[estimate.direction]}
            </Badge>
            <Tag>{estimate.severity}</Tag>
            <Tag>{HORIZON_LABEL[estimate.horizon] ?? estimate.horizon}</Tag>
          </div>
          <h3 className="text-sm font-semibold leading-snug">{facts.what_happened}</h3>
          <div
            className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px]"
            style={{ color: "var(--color-ink-muted)" }}
          >
            {facts.who_announced ? <span>{facts.who_announced}</span> : null}
            <SourceLink href={facts.source_url}>{facts.source_name}</SourceLink>
            <span>
              {facts.happened_on ? formatDate(facts.happened_on) : "date not published"}
            </span>
          </div>
        </div>

        {/* --- Estimated ------------------------------------------------ */}
        <div
          className="rounded-md border p-3"
          style={{ borderColor: "var(--color-border)", background: "var(--color-surface-sunken)" }}
        >
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-2">
              <Badge tone="warning">Estimate</Badge>
              <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                {percent(estimate.confidence * 100, 0)} confidence ·{" "}
                {relativeTime(estimate.analysed_at)}
              </span>
            </span>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <div className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                Revenue
              </div>
              <div className="text-base font-semibold tabular-nums">
                {signedPercent(estimate.revenue_pct)}
              </div>
              {estimate.revenue_pct_low !== null && estimate.revenue_pct_high !== null ? (
                <div className="text-[11px] tabular-nums" style={{ color: "var(--color-ink-muted)" }}>
                  {signedPercent(estimate.revenue_pct_low)} to{" "}
                  {signedPercent(estimate.revenue_pct_high)}
                </div>
              ) : null}
            </div>

            <div>
              <div className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                Value
              </div>
              <div
                className="text-base font-semibold tabular-nums"
                style={{ color: hasMoney ? undefined : "var(--color-ink-muted)" }}
              >
                {hasMoney ? signedMoney(estimate.revenue_amount_pkr) : INSUFFICIENT}
              </div>
              {hasMoney &&
              estimate.revenue_amount_low_pkr !== null &&
              estimate.revenue_amount_high_pkr !== null ? (
                <div className="text-[11px] tabular-nums" style={{ color: "var(--color-ink-muted)" }}>
                  {signedMoney(estimate.revenue_amount_low_pkr)} to{" "}
                  {signedMoney(estimate.revenue_amount_high_pkr)}
                </div>
              ) : null}
            </div>

            <div>
              <div className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                Operating cost
              </div>
              <div className="text-base font-semibold tabular-nums">
                {signedPercent(estimate.operating_cost_pct)}
              </div>
              {estimate.duration_note ? (
                <div className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                  {estimate.duration_note}
                </div>
              ) : null}
            </div>
          </div>

          <p className="mt-3 text-[13px] leading-relaxed" style={{ color: "var(--color-ink-soft)" }}>
            {estimate.reasoning}
          </p>

          <button
            type="button"
            onClick={() => setOpen((previous) => !previous)}
            className="mt-2 text-[11px] underline underline-offset-2"
            style={{ color: "var(--color-ink-muted)" }}
            aria-expanded={open}
          >
            {open ? "Hide working" : "Show scenarios, assumptions and actions"}
          </button>

          {open ? (
            <div className="mt-3 flex flex-col gap-3">
              <ScenarioBand scenarios={estimate.scenarios} />

              {event.supply_links.length ? (
                <div>
                  <div
                    className="mb-1 text-[11px] uppercase tracking-wide"
                    style={{ color: "var(--color-ink-muted)" }}
                  >
                    Supply chain
                  </div>
                  {event.supply_links.map((link) => (
                    <SupplyLinkRow key={link.id} link={link} />
                  ))}
                  {estimate.supply_note ? <Note>{estimate.supply_note}</Note> : null}
                </div>
              ) : null}

              {estimate.recommended_actions.length ? (
                <div>
                  <div
                    className="mb-1 text-[11px] uppercase tracking-wide"
                    style={{ color: "var(--color-ink-muted)" }}
                  >
                    What you could do
                  </div>
                  <ul className="flex list-disc flex-col gap-1 pl-4 text-[13px]">
                    {estimate.recommended_actions.map((action) => (
                      <li key={action}>{action}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {estimate.assumptions.length ? (
                <div>
                  <div
                    className="mb-1 text-[11px] uppercase tracking-wide"
                    style={{ color: "var(--color-ink-muted)" }}
                  >
                    Assumed, because the data did not say
                  </div>
                  <ul className="flex list-disc flex-col gap-1 pl-4 text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                    {estimate.assumptions.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {estimate.data_gaps.length ? (
                <div>
                  <div
                    className="mb-1 text-[11px] uppercase tracking-wide"
                    style={{ color: "var(--color-ink-muted)" }}
                  >
                    What is missing
                  </div>
                  <ul className="flex list-disc flex-col gap-1 pl-4 text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                    {estimate.data_gaps.map((gap) => (
                      <li key={gap}>{gap}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <DataRow
                label="Estimated by"
                value={`${estimate.producer}${estimate.model ? ` (${estimate.model})` : ""}`}
              />
              {basisNote(estimate.estimate_basis, estimate.baseline_note) ? (
                <Note>{basisNote(estimate.estimate_basis, estimate.baseline_note)}</Note>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </Card>
  );
}


/**
 * The forecasting track record.
 *
 * This panel exists to make the rest of the page falsifiable, so it has two
 * jobs it must not get wrong.
 *
 * **Nothing scored is not a 0% hit rate.** A business whose forecasts have
 * not come due yet has no track record; rendering a zero would read as
 * "always wrong". So `has_data` gates every figure, and the pending count is
 * shown instead.
 *
 * **The scope note is not decoration.** The hit rate covers input-price
 * forecasts — the ones that can be checked against independently collected
 * prices — and not the revenue estimates, for which no actual figures are
 * collected. It is rendered verbatim, next to the numbers rather than below
 * the fold, because a reader who takes this for the accuracy of the rupee
 * figures has been misled by the omission.
 */
export function ForecastAccuracy({ accuracy }: { accuracy: ImpactAccuracy }) {
  const [open, setOpen] = useState(false);

  const hitRate =
    accuracy.direction_hit_rate === null
      ? INSUFFICIENT
      : percent(accuracy.direction_hit_rate * 100, 0);

  return (
    <Panel
      title={
        <span className="flex items-center gap-2">
          Forecast accuracy
          <Badge tone="neutral">Measured</Badge>
        </span>
      }
      hint="How forecasts made in this window have done against prices collected since"
      action={
        accuracy.checks.length ? (
          <button
            type="button"
            onClick={() => setOpen((value) => !value)}
            className="text-[12px] underline underline-offset-2"
            style={{ color: "var(--color-ink-muted)" }}
          >
            {open ? "Hide scorecards" : `Show ${accuracy.checks.length} scorecards`}
          </button>
        ) : null
      }
      footer={
        <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
          {accuracy.scope_note}
        </span>
      }
    >
      {accuracy.has_data ? (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              value={hitRate}
              label="Direction called right"
              caption={`Across ${countOf(accuracy.scored, "scored forecast")}`}
              compact
            />
            <Stat
              value={
                accuracy.mean_absolute_error === null
                  ? INSUFFICIENT
                  : `${accuracy.mean_absolute_error.toFixed(1)} pts`
              }
              label="Average error"
              caption="Mean gap between forecast and actual"
              compact
            />
            <Stat
              value={
                accuracy.median_absolute_error === null
                  ? INSUFFICIENT
                  : `${accuracy.median_absolute_error.toFixed(1)} pts`
              }
              label="Median error"
              caption="Half the forecasts were closer than this"
              compact
            />
            <Stat
              value={signedPercent(accuracy.mean_signed_error, 1)}
              label="Bias"
              caption={
                accuracy.mean_signed_error === null
                  ? undefined
                  : accuracy.mean_signed_error > 0
                    ? "Forecasts ran high of what happened"
                    : "Forecasts ran low of what happened"
              }
              compact
            />
          </div>

          {accuracy.pending || accuracy.unverifiable ? (
            <Note>
              {accuracy.pending
                ? `${countOf(accuracy.pending, "forecast")} not yet due. `
                : ""}
              {accuracy.unverifiable
                ? `${countOf(accuracy.unverifiable, "forecast")} could not be checked, because no price was collected for the input afterwards. They are excluded from the figures above rather than counted as correct.`
                : ""}
            </Note>
          ) : null}

          {open ? (
            <Card className="mt-3">
              {accuracy.checks.map((check) => (
                <ForecastCheckRow key={check.id} check={check} />
              ))}
            </Card>
          ) : null}
        </>
      ) : (
        <Note>
          {accuracy.pending
            ? `${countOf(accuracy.pending, "forecast")} recorded, none due yet. Accuracy appears once their horizon has elapsed and a price has been collected to check them against — not before, because a score over nothing is not a track record.`
            : accuracy.scope_note}
        </Note>
      )}
    </Panel>
  );
}

/** One scored forecast, with the prediction and the observation adjacent. */
function ForecastCheckRow({ check }: { check: ForecastCheck }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b px-3 py-2.5 last:border-0"
      style={{ borderColor: "var(--color-hairline)" }}
    >
      <div className="min-w-0">
        <p className="truncate text-[13px] font-medium">{check.subject}</p>
        <p className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
          Forecast {formatDate(check.predicted_at)}
          {check.observed_at ? ` · checked against a price from ${formatDate(check.observed_at)}` : ""}
          {check.source_note ? ` · ${check.source_note}` : ""}
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-3 text-[12px]">
        <span title="What was forecast">
          <Badge tone="warning">Forecast {signedPercent(check.predicted_pct)}</Badge>
        </span>
        <span title="What was actually collected">
          <Badge tone="neutral">Actual {signedPercent(check.observed_pct)}</Badge>
        </span>
        <Badge tone={check.direction_correct ? "good" : "critical"}>
          {check.direction_correct ? "Direction right" : "Direction wrong"}
        </Badge>
      </div>
    </div>
  );
}

export { DIRECTION_LABEL, DIRECTION_TONE, HORIZON_LABEL, SUPPLY_LABEL, SUPPLY_TONE };
