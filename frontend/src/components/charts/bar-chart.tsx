"use client";

import { useState } from "react";

export interface BarDatum {
  key: string;
  label: string;
  value: number;
  /** Dimmed when false, so a chart can show what is *not* selected. */
  active?: boolean;
  /** Series slot 1-8. Omit for a single-measure chart, which stays one hue. */
  slot?: number;
}

interface Props {
  data: BarDatum[];
  /** Unit named in the label and screen-reader text, e.g. "insights". */
  unit: string;
  onSelect?: (key: string) => void;
}

const SLOTS = [
  "var(--color-s1)",
  "var(--color-s2)",
  "var(--color-s3)",
  "var(--color-s4)",
  "var(--color-s5)",
  "var(--color-s6)",
  "var(--color-s7)",
  "var(--color-s8)",
];

/**
 * Horizontal bars, one row per category.
 *
 * Horizontal because the labels are words, not dates: vertical bars would
 * force the labels to rotate. Every bar carries its value as text at the end
 * of the row, which is also what lets the lower-contrast slots in the
 * palette be used at all.
 */
export function BarChart({ data, unit, onSelect }: Props) {
  const [hovered, setHovered] = useState<string | null>(null);
  const max = Math.max(1, ...data.map((d) => d.value));

  if (data.length === 0) {
    return (
      <p className="text-sm" style={{ color: "var(--color-ink-muted)" }}>
        Nothing to show yet.
      </p>
    );
  }

  return (
    <ul className="space-y-0.5">
      {data.map((datum, index) => {
        const active = datum.active ?? true;
        const colour = SLOTS[(datum.slot ?? index) % SLOTS.length];
        const pct = Math.max((datum.value / max) * 100, 2);

        return (
          <li key={datum.key}>
            <button
              type="button"
              disabled={!onSelect}
              onClick={() => onSelect?.(datum.key)}
              onMouseEnter={() => setHovered(datum.key)}
              onMouseLeave={() => setHovered(null)}
              onFocus={() => setHovered(datum.key)}
              onBlur={() => setHovered(null)}
              aria-pressed={onSelect ? active : undefined}
              aria-label={`${datum.label}: ${datum.value} ${unit}`}
              className={
                "grid w-full grid-cols-[minmax(0,7.5rem)_1fr_2.5rem] items-center gap-3 rounded-lg px-2 py-1.5 text-left transition-colors " +
                (onSelect ? "hover:bg-[var(--color-sunken)]" : "cursor-default")
              }
            >
              <span className="flex min-w-0 items-center gap-2">
                {onSelect ? (
                  <span
                    aria-hidden
                    className="size-2 shrink-0 rounded-[3px]"
                    style={{ backgroundColor: active ? colour : "var(--color-hairline)" }}
                  />
                ) : null}
                <span
                  className="truncate text-[13px]"
                  style={{ color: active ? "var(--color-ink)" : "var(--color-ink-muted)" }}
                >
                  {datum.label}
                </span>
              </span>

              {/* Thin mark on a quiet track, with a 4px rounded data-end. */}
              <span
                className="relative block h-2.5 overflow-hidden rounded-full"
                style={{ backgroundColor: "var(--color-grid)" }}
              >
                <span
                  className="animate-in absolute inset-y-0 left-0 rounded-full transition-[width] duration-200"
                  style={{
                    width: `${pct}%`,
                    backgroundColor: active ? colour : "var(--color-hairline)",
                    opacity: hovered && hovered !== datum.key ? 0.45 : 1,
                  }}
                />
              </span>

              <span
                className="font-mono tnum text-right text-[12px]"
                style={{ color: active ? "var(--color-ink)" : "var(--color-ink-muted)" }}
              >
                {datum.value}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
