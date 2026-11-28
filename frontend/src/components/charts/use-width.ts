"use client";

import { useLayoutEffect, useRef, useState } from "react";

/**
 * The rendered pixel width of the container.
 *
 * Charts here draw at 1 SVG unit = 1 CSS pixel rather than scaling a fixed
 * viewBox. A fixed viewBox looks correct in the card it was designed in and
 * then triples its stroke weight and label size in a full-width panel,
 * because everything inside scales with the box.
 */
export function useMeasuredWidth(
  minimum = 240,
): [React.RefObject<HTMLDivElement | null>, number, boolean] {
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

  return [ref, Math.max(width || minimum, minimum), width > 0];
}

/** Axis ticks at round numbers, covering [min, max] without crowding. */
export function niceTicks(min: number, max: number, count = 4): number[] {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [];
  if (min === max) return [min];
  const raw = (max - min) / Math.max(1, count - 1);
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step =
    [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((candidate) => candidate >= raw) ??
    magnitude * 10;
  const start = Math.ceil(min / step) * step;

  const ticks: number[] = [];
  for (let value = start; value <= max + step * 0.001; value += step) {
    ticks.push(Number(value.toFixed(6)));
  }
  return ticks.length >= 2 ? ticks : [min, max];
}

/** Compact axis numbers: 1.2k, 340, 12.5. */
export function axisNumber(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (abs >= 10_000) return `${(value / 1000).toFixed(0)}k`;
  if (abs >= 1000) return `${(value / 1000).toFixed(1)}k`;
  if (abs >= 10) return value.toFixed(0);
  if (abs >= 1) return value.toFixed(1);
  return value.toFixed(2);
}

export const SERIES_COLOURS = [
  "var(--color-s1)",
  "var(--color-s2)",
  "var(--color-s3)",
  "var(--color-s4)",
  "var(--color-s5)",
  "var(--color-s6)",
  "var(--color-s7)",
  "var(--color-s8)",
];
