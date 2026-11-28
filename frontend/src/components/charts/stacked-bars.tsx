"use client";

import { useState } from "react";

import { formatDayMonth } from "@/lib/format";

export interface StackLayer {
  key: string;
  label: string;
  colour: string;
}

export interface StackColumn {
  /** The x value: an ISO date, or any short label. */
  key: string;
  label?: string;
  values: Record<string, number>;
}

/**
 * Counts per bucket, split by category.
 *
 * Stacked rather than grouped because the total is the first question —
 * "was it a loud week" — and the split is the second. The layer order is
 * fixed by the caller and never re-sorted by size: a layer that moves
 * between columns cannot be followed across them.
 */
export function StackedBars({
  columns,
  layers,
  height = 120,
  unit = "items",
  dateLabels = false,
}: {
  columns: StackColumn[];
  layers: StackLayer[];
  height?: number;
  unit?: string;
  /** Format column keys as dates rather than printing them raw. */
  dateLabels?: boolean;
}) {
  const [hovered, setHovered] = useState<string | null>(null);

  if (columns.length === 0) return null;

  const totals = columns.map((column) =>
    layers.reduce((sum, layer) => sum + (column.values[layer.key] ?? 0), 0),
  );
  const peak = Math.max(...totals, 1);

  const active = hovered ? columns.find((column) => column.key === hovered) : null;
  const activeTotal = active
    ? layers.reduce((sum, layer) => sum + (active.values[layer.key] ?? 0), 0)
    : 0;

  const labelFor = (column: StackColumn) =>
    column.label ?? (dateLabels ? formatDayMonth(column.key) : column.key);

  return (
    <figure>
      <div className="flex items-end gap-[2px]" style={{ height }}>
        {columns.map((column, index) => {
          const total = totals[index];
          const columnHeight = total > 0 ? Math.max((total / peak) * height, 2) : 1.5;
          const dim = hovered !== null && hovered !== column.key;

          return (
            <div
              key={column.key}
              className="flex h-full min-w-0 flex-1 cursor-default flex-col justify-end transition-opacity"
              style={{ opacity: dim ? 0.45 : 1 }}
              onMouseEnter={() => setHovered(column.key)}
              onMouseLeave={() => setHovered(null)}
            >
              <div
                className="animate-in flex flex-col-reverse overflow-hidden rounded-[2px]"
                style={{ height: columnHeight }}
              >
                {total === 0 ? (
                  <div style={{ height: "100%", backgroundColor: "var(--color-grid)" }} />
                ) : (
                  layers.map((layer) => {
                    const value = column.values[layer.key] ?? 0;
                    if (value <= 0) return null;
                    return (
                      <div
                        key={layer.key}
                        style={{
                          height: (value / total) * columnHeight,
                          backgroundColor: layer.colour,
                        }}
                      />
                    );
                  })
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* The readout reserves its line so the panel does not jump on hover. */}
      <figcaption
        className="mt-2 flex min-h-5 flex-wrap items-center gap-x-3 gap-y-1 text-[11px]"
        style={{ color: "var(--color-ink-soft)" }}
      >
        {active ? (
          <>
            <span className="font-medium">{labelFor(active)}</span>
            <span className="tnum" style={{ color: "var(--color-ink-muted)" }}>
              {activeTotal} {unit}
            </span>
            {layers.map((layer) => {
              const value = active.values[layer.key] ?? 0;
              if (value <= 0) return null;
              return (
                <span key={layer.key} className="inline-flex items-center gap-1">
                  <span
                    aria-hidden
                    className="size-2 rounded-[2px]"
                    style={{ backgroundColor: layer.colour }}
                  />
                  <span className="tnum">{value}</span> {layer.label}
                </span>
              );
            })}
          </>
        ) : (
          <>
            <span style={{ color: "var(--color-ink-muted)" }}>
              {labelFor(columns[0])} – {labelFor(columns[columns.length - 1])}
            </span>
            {layers.map((layer) => (
              <span key={layer.key} className="inline-flex items-center gap-1.5">
                <span
                  aria-hidden
                  className="size-2 rounded-[2px]"
                  style={{ backgroundColor: layer.colour }}
                />
                {layer.label}
              </span>
            ))}
          </>
        )}
      </figcaption>
    </figure>
  );
}
