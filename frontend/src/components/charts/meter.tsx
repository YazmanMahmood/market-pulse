/**
 * One ratio, as a number with a bar under it.
 *
 * This replaced a donut. A donut spends a lot of ink and two encodings
 * (angle and arc length) on a single "x of y" that a reader gets faster from
 * the figure itself; the bar underneath carries the proportion without
 * pretending to be a chart.
 */
export function Meter({
  value,
  total,
  label,
  caption,
}: {
  value: number;
  total: number;
  label: string;
  caption?: string;
}) {
  const pct = total > 0 ? Math.min(100, (value / total) * 100) : 0;

  return (
    <div className="card p-5">
      <p className="flex items-baseline gap-1.5">
        <span className="tnum text-4xl font-semibold tracking-tight">{value}</span>
        <span className="tnum text-lg" style={{ color: "var(--color-ink-muted)" }}>
          / {total}
        </span>
      </p>
      <p className="mt-1 text-[13px]" style={{ color: "var(--color-ink-soft)" }}>
        {label}
      </p>

      <div
        className="mt-3 h-1.5 overflow-hidden rounded-full"
        style={{ backgroundColor: "var(--color-grid)" }}
        role="meter"
        aria-valuenow={value}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-label={label}
      >
        <div
          className="animate-in h-full rounded-full"
          style={{ width: `${pct}%`, backgroundColor: "var(--color-s1)" }}
        />
      </div>

      {caption ? (
        <p className="mt-2 text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
          {caption}
        </p>
      ) : null}
    </div>
  );
}
