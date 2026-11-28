"use client";

/**
 * A trend, at the size of a word.
 *
 * Sits inside a stat card or a table row to answer "and which way has it
 * been going" without spending a panel on it. No axis and no labels, which
 * is the trade: a sparkline shows shape only, so the exact figure always
 * sits next to it.
 */
export function Sparkline({
  values,
  width = 72,
  height = 22,
  colour = "var(--color-s1)",
  label,
  fill = true,
}: {
  values: number[];
  width?: number;
  height?: number;
  colour?: string;
  /** Screen-reader text. The visible figure beside it is the real value. */
  label?: string;
  fill?: boolean;
}) {
  const real = values.filter((value) => Number.isFinite(value));
  if (real.length < 2) {
    return (
      <span
        className="inline-block"
        style={{ width, height }}
        aria-hidden
        title="Not enough observations to show a trend"
      />
    );
  }

  const lo = Math.min(...real);
  const hi = Math.max(...real);
  const span = hi - lo || Math.abs(hi) * 0.04 || 1;

  const pad = 2;
  const x = (index: number) => pad + (index / (real.length - 1)) * (width - pad * 2);
  const y = (value: number) =>
    pad + (height - pad * 2) - ((value - lo) / span) * (height - pad * 2);

  const path = real.map((value, index) => `${index ? "L" : "M"}${x(index)} ${y(value)}`).join(" ");

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="block overflow-visible"
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      {fill ? (
        <path
          d={`${path} L${x(real.length - 1)} ${height} L${x(0)} ${height} Z`}
          fill={colour}
          opacity="0.1"
        />
      ) : null}
      <path
        d={path}
        fill="none"
        stroke={colour}
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx={x(real.length - 1)} cy={y(real[real.length - 1])} r="2" fill={colour} />
    </svg>
  );
}

/**
 * Counts per bucket, as bars at the same size.
 *
 * Used for "how loud has this competitor been, week by week" — where the
 * shape is the answer and the individual figures are not.
 */
export function MiniBars({
  values,
  width = 72,
  height = 22,
  colour = "var(--color-accent)",
  label,
  titleFor,
}: {
  values: number[];
  width?: number;
  height?: number;
  colour?: string;
  label?: string;
  titleFor?: (index: number, value: number) => string;
}) {
  if (values.length === 0) return <span style={{ width, height }} aria-hidden />;

  const peak = Math.max(...values, 1);
  const gap = 1.5;
  const barWidth = Math.max((width - gap * (values.length - 1)) / values.length, 1.5);

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="block"
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      {values.map((value, index) => {
        const barHeight = value > 0 ? Math.max((value / peak) * height, 2) : 1.5;
        return (
          <rect
            key={index}
            x={index * (barWidth + gap)}
            y={height - barHeight}
            width={barWidth}
            height={barHeight}
            rx={Math.min(1.5, barWidth / 2)}
            fill={value > 0 ? colour : "var(--color-grid)"}
          >
            {titleFor ? <title>{titleFor(index, value)}</title> : null}
          </rect>
        );
      })}
    </svg>
  );
}
