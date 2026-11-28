"use client";

import { useId, useMemo, useState } from "react";

import { formatDayMonth } from "@/lib/format";
import { SERIES_COLOURS, axisNumber, niceTicks, useMeasuredWidth } from "./use-width";

export interface TimePoint {
  /** ISO date or datetime. Spacing on the x-axis is by real elapsed time. */
  at: string;
  value: number | null;
}

export interface TimeSeries {
  key: string;
  label: string;
  points: TimePoint[];
  /** Series slot 1–8. Omit and slots are assigned in order. */
  slot?: number;
  /** Draws the fill under the line. One series only; stacked fills mislead. */
  area?: boolean;
}

export type RangeKey = "30d" | "90d" | "1y" | "all";

export const RANGE_OPTIONS: { value: RangeKey; label: string; days: number | null }[] = [
  { value: "30d", label: "30d", days: 30 },
  { value: "90d", label: "90d", days: 90 },
  { value: "1y", label: "1y", days: 365 },
  { value: "all", label: "All", days: null },
];

const PAD = { top: 12, right: 14, bottom: 22, left: 46 };

/**
 * The oldest timestamp a range admits.
 *
 * Declared outside the component because it reads the clock, which is not
 * something a render should do: two renders a second apart would disagree.
 * Called from inside a memo, where the dependency list decides when the
 * window is recomputed.
 */
function rangeCutoff(range: RangeKey | undefined): number | null {
  if (!range || range === "all") return null;
  const days = RANGE_OPTIONS.find((option) => option.value === range)?.days;
  return days ? Date.now() - days * 86_400_000 : null;
}

/**
 * One or more series over time.
 *
 * Hand-drawn SVG rather than a charting dependency: this plots dated
 * numbers and answers "what was it on that day", and a library would be the
 * larger of the two. What it does carry that a quick sketch would not:
 *
 *  - x is real elapsed time, so a gap in collection shows as a gap rather
 *    than being closed up into a smooth line that was never observed;
 *  - a `null` value breaks the line instead of interpolating across it;
 *  - a single remaining point after a range filter draws as a dot with its
 *    date, not as an empty panel.
 */
export function TimeSeriesChart({
  series,
  unit,
  height = 180,
  range,
  showLegend,
  valueFormat = axisNumber,
  emptyNote = "Not enough observations to plot yet.",
}: {
  series: TimeSeries[];
  unit?: string;
  height?: number;
  /** Filters to the last N days before plotting. */
  range?: RangeKey;
  showLegend?: boolean;
  valueFormat?: (value: number) => string;
  emptyNote?: string;
}) {
  const clipId = useId();
  const [active, setActive] = useState<number | null>(null);
  const [containerRef, width] = useMeasuredWidth(260);

  const plotW = width - PAD.left - PAD.right;
  const plotH = height - PAD.top - PAD.bottom;

  const model = useMemo(() => {
    const cutoff = rangeCutoff(range);

    const prepared = series.map((item) => ({
      ...item,
      points: item.points
        .map((point) => ({ ...point, time: new Date(point.at).getTime() }))
        .filter((point) => Number.isFinite(point.time))
        .filter((point) => (cutoff === null ? true : point.time >= cutoff))
        .sort((a, b) => a.time - b.time),
    }));

    const times = prepared.flatMap((item) => item.points.map((point) => point.time));
    const values = prepared.flatMap((item) =>
      item.points.map((point) => point.value).filter((v): v is number => v !== null),
    );

    if (times.length === 0 || values.length === 0) return null;

    const minTime = Math.min(...times);
    const maxTime = Math.max(...times);
    const lo = Math.min(...values);
    const hi = Math.max(...values);

    // A flat series still needs a band, or every point lands on one pixel.
    const span = hi - lo || Math.abs(hi) * 0.04 || 1;
    const min = lo - span * 0.12;
    const max = hi + span * 0.12;

    const x = (time: number) =>
      PAD.left + (maxTime === minTime ? plotW / 2 : ((time - minTime) / (maxTime - minTime)) * plotW);
    const y = (value: number) => PAD.top + plotH - ((value - min) / (max - min)) * plotH;

    // The crosshair snaps to the union of every series' dates, so hovering
    // reads all of them at the same instant rather than per-line.
    const stops = Array.from(new Set(times)).sort((a, b) => a - b);

    return { prepared, x, y, minTime, maxTime, stops, ticks: niceTicks(lo, hi, 4) };
  }, [series, range, plotW, plotH]);

  if (!model) {
    return (
      <div ref={containerRef}>
        <p className="py-6 text-center text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
          {emptyNote}
        </p>
      </div>
    );
  }

  const { prepared, x, y, stops, ticks, minTime, maxTime } = model;
  const activeTime = active === null ? null : stops[active];

  function segmentsFor(points: { time: number; value: number | null }[]): string[] {
    // A break in the data is a break in the line. Joining across a null
    // would draw a trend through days nobody observed.
    const runs: string[] = [];
    let current: string[] = [];
    for (const point of points) {
      if (point.value === null) {
        if (current.length > 1) runs.push(current.join(" "));
        current = [];
        continue;
      }
      current.push(`${current.length ? "L" : "M"}${x(point.time)} ${y(point.value)}`);
    }
    if (current.length > 1) runs.push(current.join(" "));
    return runs;
  }

  const singlePoints = prepared.flatMap((item, index) => {
    const real = item.points.filter((point) => point.value !== null);
    return real.length === 1
      ? [{ key: item.key, slot: item.slot ?? index, point: real[0] as { time: number; value: number } }]
      : [];
  });

  return (
    <figure className="mt-1" ref={containerRef}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width={width}
        height={height}
        className="block touch-none"
        role="img"
        aria-label={`${prepared.map((item) => item.label).join(", ")} from ${formatDayMonth(
          new Date(minTime).toISOString(),
        )} to ${formatDayMonth(new Date(maxTime).toISOString())}`}
        onMouseLeave={() => setActive(null)}
        onMouseMove={(event) => {
          const box = event.currentTarget.getBoundingClientRect();
          const relative = ((event.clientX - box.left) / box.width) * width;
          // Nearest stop by pixel distance, not by index: unevenly spaced
          // dates would otherwise snap to the wrong one.
          let best = 0;
          let bestDistance = Infinity;
          stops.forEach((time, index) => {
            const distance = Math.abs(x(time) - relative);
            if (distance < bestDistance) {
              bestDistance = distance;
              best = index;
            }
          });
          setActive(best);
        }}
      >
        <defs>
          <clipPath id={clipId}>
            <rect x={PAD.left} y={PAD.top} width={plotW} height={plotH} />
          </clipPath>
        </defs>

        {/* Recessive grid: hairlines behind the data, never competing. */}
        {ticks.map((tick) => (
          <g key={tick}>
            <line
              x1={PAD.left}
              x2={width - PAD.right}
              y1={y(tick)}
              y2={y(tick)}
              stroke="var(--color-grid)"
              strokeWidth="1"
            />
            <text
              x={PAD.left - 7}
              y={y(tick) + 3}
              textAnchor="end"
              className="font-mono"
              fontSize="9"
              fill="var(--color-axis)"
            >
              {axisNumber(tick)}
            </text>
          </g>
        ))}

        <g clipPath={`url(#${clipId})`}>
          {prepared.map((item, index) => {
            const colour = SERIES_COLOURS[(item.slot ?? index) % SERIES_COLOURS.length];
            const runs = segmentsFor(item.points);
            const real = item.points.filter(
              (point): point is { at: string; value: number; time: number } => point.value !== null,
            );

            return (
              <g key={item.key}>
                {item.area && real.length > 1 ? (
                  <path
                    d={
                      `M${x(real[0].time)} ${PAD.top + plotH} ` +
                      real.map((point) => `L${x(point.time)} ${y(point.value)}`).join(" ") +
                      ` L${x(real[real.length - 1].time)} ${PAD.top + plotH} Z`
                    }
                    fill={colour}
                    opacity="0.08"
                  />
                ) : null}
                {runs.map((path, runIndex) => (
                  <path
                    key={runIndex}
                    d={path}
                    fill="none"
                    stroke={colour}
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    className="animate-in"
                  />
                ))}
                {real.length > 1 ? (
                  <circle
                    cx={x(real[real.length - 1].time)}
                    cy={y(real[real.length - 1].value)}
                    r="3.5"
                    fill={colour}
                    stroke="var(--color-surface)"
                    strokeWidth="2"
                  />
                ) : null}
              </g>
            );
          })}

          {/* A lone observation is a dot, not an empty chart. */}
          {singlePoints.map((entry) => (
            <circle
              key={entry.key}
              cx={x(entry.point.time)}
              cy={y(entry.point.value)}
              r="4"
              fill={SERIES_COLOURS[entry.slot % SERIES_COLOURS.length]}
              stroke="var(--color-surface)"
              strokeWidth="2"
            />
          ))}
        </g>

        {activeTime !== null ? (
          <g>
            <line
              x1={x(activeTime)}
              x2={x(activeTime)}
              y1={PAD.top}
              y2={PAD.top + plotH}
              stroke="var(--color-ink-muted)"
              strokeWidth="1"
              strokeDasharray="3 3"
            />
            {prepared.map((item, index) => {
              const hit = item.points.find(
                (point) => point.time === activeTime && point.value !== null,
              );
              if (!hit || hit.value === null) return null;
              return (
                <circle
                  key={item.key}
                  cx={x(activeTime)}
                  cy={y(hit.value)}
                  r="4.5"
                  fill={SERIES_COLOURS[(item.slot ?? index) % SERIES_COLOURS.length]}
                  stroke="var(--color-surface)"
                  strokeWidth="2"
                />
              );
            })}
          </g>
        ) : null}

        <text x={PAD.left} y={height - 6} className="font-mono" fontSize="9" fill="var(--color-axis)">
          {formatDayMonth(new Date(minTime).toISOString())}
        </text>
        <text
          x={width - PAD.right}
          y={height - 6}
          textAnchor="end"
          className="font-mono"
          fontSize="9"
          fill="var(--color-axis)"
        >
          {formatDayMonth(new Date(maxTime).toISOString())}
        </text>
      </svg>

      {/* Text, not a floating box: it cannot be clipped and it reads on a
          phone. Reserves its line so the card does not jump on hover. */}
      <figcaption
        className="mt-1 flex min-h-5 flex-wrap items-center gap-x-3 gap-y-1 text-[11px]"
        style={{ color: "var(--color-ink-soft)" }}
      >
        {activeTime !== null ? (
          <>
            <span style={{ color: "var(--color-ink-muted)" }}>
              {formatDayMonth(new Date(activeTime).toISOString())}
            </span>
            {prepared.map((item, index) => {
              const hit = item.points.find(
                (point) => point.time === activeTime && point.value !== null,
              );
              if (!hit || hit.value === null) return null;
              return (
                <span key={item.key} className="inline-flex items-center gap-1.5">
                  <span
                    aria-hidden
                    className="size-2 rounded-[3px]"
                    style={{
                      backgroundColor: SERIES_COLOURS[(item.slot ?? index) % SERIES_COLOURS.length],
                    }}
                  />
                  {prepared.length > 1 ? `${item.label}: ` : ""}
                  <span className="font-mono tnum">{valueFormat(hit.value)}</span>
                  {unit ? <span style={{ color: "var(--color-ink-muted)" }}>{unit}</span> : null}
                </span>
              );
            })}
          </>
        ) : showLegend && prepared.length > 1 ? (
          prepared.map((item, index) => (
            <span key={item.key} className="inline-flex items-center gap-1.5">
              <span
                aria-hidden
                className="size-2 rounded-[3px]"
                style={{
                  backgroundColor: SERIES_COLOURS[(item.slot ?? index) % SERIES_COLOURS.length],
                }}
              />
              {item.label}
            </span>
          ))
        ) : null}
      </figcaption>
    </figure>
  );
}
