"use client";

import { useState } from "react";

import { Sparkline } from "@/components/charts/sparkline";
import { TimeSeriesChart, type RangeKey } from "@/components/charts/time-series";
import { IconArrowDown, IconArrowUp, IconMinus, IconPlus } from "@/components/icons";
import { Note, SourceLink, Tag } from "@/components/ui";
import { formatDate, formatDayMonth, money, percent } from "@/lib/format";
import type { PriceMovement, PriceObservation, PriceRow, PriceType } from "@/lib/api";

export { money as formatPkr };

/**
 * What kind of claim this number is.
 *
 * A mill's list rate, an aggregator's observed band and a government
 * schedule rate are three different things, and they must not be shown as
 * one undifferentiated "price".
 */
const PRICE_TYPE_LABELS: Record<PriceType, string> = {
  manufacturer_list: "Mill rate",
  market_rate: "Market rate",
  aggregated_range: "Observed range",
  government_schedule: "Schedule rate",
  supplier_quote: "Quotation",
  rental_rate: "Rental",
};

const MOVEMENT_LABELS: Record<PriceMovement, string> = {
  increased: "Up",
  decreased: "Down",
  unchanged: "Unchanged",
  new_record: "New",
};

/**
 * Movement is shown with an arrow, a word and a number — never colour
 * alone. Red/green is exactly the pair a colourblind reader cannot
 * separate, and a price moving the wrong way is not a detail to lose.
 *
 * Rising input costs are bad news, so "up" is the alarming colour here.
 * That is the opposite of a stock ticker and deliberate: this table is read
 * by the buyer, not the seller.
 */
export function MovementTag({
  observation,
  showWord = true,
}: {
  observation: PriceObservation;
  showWord?: boolean;
}) {
  const { movement, percent_change: pct } = observation;
  const tone =
    movement === "increased"
      ? "var(--color-critical-ink)"
      : movement === "decreased"
        ? "var(--color-good-ink)"
        : "var(--color-ink-muted)";

  return (
    <span
      className="inline-flex items-center gap-1 text-[12px] font-medium whitespace-nowrap"
      style={{ color: tone }}
    >
      {movement === "new_record" ? (
        <IconPlus size={11} strokeWidth={2.4} />
      ) : movement === "increased" ? (
        <IconArrowUp size={11} strokeWidth={2.4} />
      ) : movement === "decreased" ? (
        <IconArrowDown size={11} strokeWidth={2.4} />
      ) : (
        <IconMinus size={11} strokeWidth={2.4} />
      )}
      {showWord ? <span>{MOVEMENT_LABELS[movement]}</span> : null}
      {pct !== null && movement !== "new_record" ? (
        <span className="tnum">{percent(pct)}</span>
      ) : null}
    </span>
  );
}

/** The figure, plus the band behind it when the source published one. */
export function PriceFigure({ observation }: { observation: PriceObservation }) {
  const { price, price_low: low, price_high: high } = observation;
  return (
    <span className="inline-flex flex-col items-end">
      <span className="tnum text-[15px] font-semibold">{money(price, observation.currency)}</span>
      {low !== null && high !== null ? (
        <span className="tnum text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
          range {money(low, observation.currency)}–{money(high, observation.currency)}
        </span>
      ) : null}
    </span>
  );
}

export function PriceTypeTag({ observation }: { observation: PriceObservation }) {
  return (
    <Tag title={`Verification: ${observation.verification}`}>
      {PRICE_TYPE_LABELS[observation.price_type]}
      {observation.verification === "primary" ? " · primary" : ""}
    </Tag>
  );
}

/**
 * One product row. Expands to its full stored history — every observation,
 * never overwritten, which is what the whole table exists to preserve.
 */
export function PriceRowCard({
  row,
  onOpenHistory,
}: {
  row: PriceRow;
  onOpenHistory?: (productId: string) => void;
}) {
  const { product, latest } = row;

  return (
    <article className="card card-hover print-break p-3.5">
      <div className="flex flex-wrap items-start gap-x-3 gap-y-1.5">
        <div className="min-w-0 flex-1">
          <h3 className="text-[14px] leading-snug font-semibold">{product.name}</h3>
          <p
            className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[11px]"
            style={{ color: "var(--color-ink-muted)" }}
          >
            <span>{product.unit}</span>
            <span aria-hidden>·</span>
            <span className="capitalize">{product.city}</span>
            {product.brand ? (
              <>
                <span aria-hidden>·</span>
                <span>{product.brand}</span>
              </>
            ) : null}
            {product.specification ? (
              <>
                <span aria-hidden>·</span>
                <span>{product.specification}</span>
              </>
            ) : null}
          </p>
        </div>
        <div className="text-right">
          <PriceFigure observation={latest} />
          <div className="mt-0.5 flex justify-end">
            <MovementTag observation={latest} />
          </div>
        </div>
      </div>

      {latest.previous_price !== null ? (
        <Note className="tnum mt-2">
          was {money(latest.previous_price, latest.currency)}
          {latest.price_difference !== null
            ? ` (${latest.price_difference > 0 ? "+" : ""}${latest.price_difference.toLocaleString("en-PK")})`
            : ""}
          {latest.previous_observed_at ? ` on ${formatDayMonth(latest.previous_observed_at)}` : ""}
        </Note>
      ) : null}

      <div className="mt-2.5 flex flex-wrap items-center gap-2">
        <PriceTypeTag observation={latest} />
        <SourceLink href={latest.source_url}>{latest.source_name}</SourceLink>
        {latest.published_text ? (
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            checked {latest.published_text}
          </span>
        ) : null}
        {row.observation_count > 1 && onOpenHistory ? (
          <button
            type="button"
            onClick={() => onOpenHistory(product.id)}
            className="link no-print ml-auto text-[11px] font-medium"
          >
            History ({row.observation_count})
          </button>
        ) : null}
      </div>

      {latest.upstream_attribution ? (
        <Note className="mt-1.5">
          {latest.source_name} credits: {latest.upstream_attribution}
        </Note>
      ) : null}
    </article>
  );
}

/** The stored series for one product. */
export function PriceHistoryPanel({
  observations,
  unit,
  label,
  currency = "PKR",
}: {
  observations: PriceObservation[];
  unit: string;
  label: string;
  currency?: string;
}) {
  const [showAll, setShowAll] = useState(false);
  const [range, setRange] = useState<RangeKey>("all");

  const points = observations.map((observation) => ({
    at: observation.collected_at,
    value: observation.price,
  }));
  const shown = showAll ? observations : observations.slice(-8);

  return (
    <div>
      {points.length > 1 ? (
        <>
          <div className="mb-1 flex justify-end">
            <RangePicker value={range} onChange={setRange} />
          </div>
          <TimeSeriesChart
            series={[{ key: "price", label, points, area: true }]}
            unit={`per ${unit}`}
            range={range}
            height={160}
            valueFormat={(value) => money(value, currency)}
            emptyNote="No observations inside this range. Widen it to see the stored history."
          />
        </>
      ) : (
        <Note>
          Only one observation so far — a line needs two. The next collection that finds a
          different figure will start the series.
        </Note>
      )}

      <ul className="mt-3 space-y-1">
        {[...shown].reverse().map((observation) => (
          <li key={observation.id} className="flex items-baseline gap-2 text-[11px]">
            <span className="tnum w-16 shrink-0" style={{ color: "var(--color-ink-muted)" }}>
              {formatDayMonth(observation.collected_at)}
            </span>
            <span className="tnum font-medium">{money(observation.price, observation.currency)}</span>
            <MovementTag observation={observation} showWord={false} />
          </li>
        ))}
      </ul>

      {observations.length > 8 ? (
        <button
          type="button"
          onClick={() => setShowAll((open) => !open)}
          className="link mt-2 text-[11px] font-medium"
        >
          {showAll ? "Show recent only" : `Show all ${observations.length}`}
        </button>
      ) : null}

      <Note className="mt-2">
        Every observation is kept, never overwritten. Readings come from{" "}
        {new Set(observations.map((observation) => observation.source_name)).size} source(s); the
        first stored reading was {formatDate(observations[0]?.collected_at)}.
      </Note>
    </div>
  );
}

/** A compact trend cell for a table row. */
export function PriceTrendCell({ row }: { row: PriceRow }) {
  return (
    <span className="inline-flex items-center gap-2">
      <Sparkline
        values={[row.latest.previous_price, row.latest.price].filter(
          (value): value is number => value !== null,
        )}
        width={48}
        height={18}
        colour={
          row.latest.movement === "increased"
            ? "var(--color-critical)"
            : row.latest.movement === "decreased"
              ? "var(--color-good)"
              : "var(--color-ink-muted)"
        }
      />
      <MovementTag observation={row.latest} showWord={false} />
    </span>
  );
}

export function RangePicker({
  value,
  onChange,
}: {
  value: RangeKey;
  onChange: (next: RangeKey) => void;
}) {
  const options: { value: RangeKey; label: string }[] = [
    { value: "30d", label: "30d" },
    { value: "90d", label: "90d" },
    { value: "1y", label: "1y" },
    { value: "all", label: "All" },
  ];

  return (
    <div
      role="group"
      aria-label="Time range"
      className="inline-flex rounded-lg p-0.5"
      style={{ backgroundColor: "var(--color-sunken)" }}
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          onClick={() => onChange(option.value)}
          aria-pressed={option.value === value}
          className="rounded-[0.4rem] px-2 py-1 text-[11px] font-medium transition-colors"
          style={
            option.value === value
              ? {
                  backgroundColor: "var(--color-surface)",
                  color: "var(--color-ink)",
                  boxShadow: "var(--shadow-raise)",
                }
              : { color: "var(--color-ink-muted)" }
          }
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
