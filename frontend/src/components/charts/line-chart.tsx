"use client";

import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";

export interface SeriesPoint {
  observed_on: string;
  value: number;
}

interface Props {
  points: SeriesPoint[];
  unit: string;
  /** One series only, so no legend: the panel title names it. */
  label: string;
  height?: number;
}

const PAD = { top: 10, right: 10, bottom: 18, left: 42 };
const MIN_WIDTH = 240;

/**
 * The rendered pixel width of the container.
 *
 * The chart draws at 1 SVG unit = 1 CSS pixel rather than scaling a fixed
 * viewBox. A fixed viewBox looks correct in the card it was designed in and
 * then triples its stroke weight and label size in a full-width panel,
 * because everything inside scales with the box.
 */
function useMeasuredWidth(): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(0);

  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    const measure = () => setWidth(node.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  return [ref, width];
}

function niceTicks(min: number, max: number, count = 3): number[] {
  if (min === max) return [min];
  const raw = (max - min) / (count - 1);
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? mag * 10;
  const start = Math.ceil(min / step) * step;
  const out: number[] = [];
  for (let v = start; v <= max + step * 0.001; v += step) out.push(Number(v.toFixed(6)));
  return out.length >= 2 ? out : [min, max];
}

function fmt(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1000) return value.toLocaleString("en-PK", { maximumFractionDigits: 0 });
  if (abs >= 10) return value.toFixed(1);
  return value.toFixed(2);
}

function shortDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleDateString("en-PK", { day: "numeric", month: "short" });
}

/**
 * One series over time, with a crosshair and tooltip.
 *
 * Hand-drawn SVG rather than a charting dependency: this plots a single
 * array of dated numbers, and the whole interaction is "what was it on that
 * day". A library would be the larger of the two.
 */
export function LineChart({ points, unit, label, height = 132 }: Props) {
  const clipId = useId();
  const [active, setActive] = useState<number | null>(null);

  const [containerRef, measured] = useMeasuredWidth();
  const width = Math.max(measured || MIN_WIDTH, MIN_WIDTH);
  const plotW = width - PAD.left - PAD.right;
  const plotH = height - PAD.top - PAD.bottom;

  const model = useMemo(() => {
    const values = points.map((p) => p.value);
    const lo = Math.min(...values);
    const hi = Math.max(...values);
    // A flat series still needs a band, or every point lands on one pixel.
    const span = hi - lo || Math.abs(hi) * 0.04 || 1;
    const min = lo - span * 0.12;
    const max = hi + span * 0.12;
    const x = (i: number) =>
      PAD.left + (points.length === 1 ? plotW / 2 : (i / (points.length - 1)) * plotW);
    const y = (v: number) => PAD.top + plotH - ((v - min) / (max - min)) * plotH;
    return { x, y, ticks: niceTicks(lo, hi) };
  }, [points, plotW, plotH]);

  if (points.length < 2) return null;

  const path = points.map((p, i) => `${i ? "L" : "M"}${model.x(i)} ${model.y(p.value)}`).join(" ");
  const area =
    `M${model.x(0)} ${PAD.top + plotH} ` +
    points.map((p, i) => `L${model.x(i)} ${model.y(p.value)}`).join(" ") +
    ` L${model.x(points.length - 1)} ${PAD.top + plotH} Z`;

  const last = points[points.length - 1];
  const shown = active === null ? null : points[active];

  return (
    <figure className="mt-3" ref={containerRef}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width={width}
        height={height}
        className="block touch-none"
        role="img"
        aria-label={`${label}: ${points.length} points from ${shortDate(points[0].observed_on)} to ${shortDate(last.observed_on)}, latest ${fmt(last.value)} ${unit}`}
        onMouseLeave={() => setActive(null)}
        onMouseMove={(event) => {
          const box = event.currentTarget.getBoundingClientRect();
          const rel = ((event.clientX - box.left) / box.width) * width;
          const i = Math.round(((rel - PAD.left) / plotW) * (points.length - 1));
          setActive(Math.min(points.length - 1, Math.max(0, i)));
        }}
      >
        <defs>
          <clipPath id={clipId}>
            <rect x={PAD.left} y={PAD.top} width={plotW} height={plotH} />
          </clipPath>
        </defs>

        {/* Recessive grid: hairlines behind the data, never competing. */}
        {model.ticks.map((tick) => (
          <g key={tick}>
            <line
              x1={PAD.left}
              x2={width - PAD.right}
              y1={model.y(tick)}
              y2={model.y(tick)}
              stroke="var(--color-grid)"
              strokeWidth="1"
            />
            <text
              x={PAD.left - 6}
              y={model.y(tick) + 3}
              textAnchor="end"
              className="font-mono"
              fontSize="8"
              fill="var(--color-axis)"
            >
              {fmt(tick)}
            </text>
          </g>
        ))}

        <g clipPath={`url(#${clipId})`}>
          <path d={area} fill="var(--color-s1)" opacity="0.07" />
          <path
            d={path}
            fill="none"
            stroke="var(--color-s1)"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </g>

        {/* The latest value is always marked; a 2px surface ring keeps the
            dot legible where it overlaps the line. */}
        <circle
          cx={model.x(points.length - 1)}
          cy={model.y(last.value)}
          r="4"
          fill="var(--color-s1)"
          stroke="var(--color-surface)"
          strokeWidth="2"
        />

        {shown ? (
          <g>
            <line
              x1={model.x(active!)}
              x2={model.x(active!)}
              y1={PAD.top}
              y2={PAD.top + plotH}
              stroke="var(--color-ink-muted)"
              strokeWidth="1"
              strokeDasharray="3 3"
            />
            <circle
              cx={model.x(active!)}
              cy={model.y(shown.value)}
              r="4.5"
              fill="var(--color-s1)"
              stroke="var(--color-surface)"
              strokeWidth="2"
            />
          </g>
        ) : null}

        <text
          x={PAD.left}
          y={height - 5}
          className="font-mono"
          fontSize="8"
          fill="var(--color-axis)"
        >
          {shortDate(points[0].observed_on)}
        </text>
        <text
          x={width - PAD.right}
          y={height - 5}
          textAnchor="end"
          className="font-mono"
          fontSize="8"
          fill="var(--color-axis)"
        >
          {shortDate(last.observed_on)}
        </text>
      </svg>

      {/* Text, not a floating box: it cannot be clipped and it reads on a
          phone. Reserves its line so the card does not jump on hover. */}
      <figcaption className="mt-1 h-4 text-[11px]" style={{ color: "var(--color-ink-soft)" }}>
        {shown ? (
          <>
            <span className="font-mono tnum">{fmt(shown.value)}</span> {unit} ·{" "}
            {shortDate(shown.observed_on)}
          </>
        ) : null}
      </figcaption>
    </figure>
  );
}
