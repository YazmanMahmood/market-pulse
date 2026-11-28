"use client";

import { useState } from "react";

import { CITY_BY_KEY, OUTLINE, project } from "@/lib/geo";
import { countOf, humanise } from "@/lib/format";
import { useMeasuredWidth } from "./use-width";

export interface MapMarker {
  cityKey: string;
  count: number;
  /** Optional secondary read, shown in the hover line. */
  detail?: string;
}

/**
 * Where things are happening.
 *
 * The outline is a coarse trace of the national border, included so a
 * marker has somewhere to sit; it is not survey data and the caption says
 * so. Markers are the real coordinates of the catalog's cities, sized by
 * how many rows name each one — area, not radius, so a city with twice the
 * count looks twice as big rather than four times.
 *
 * A city the data never mentions has no marker. Cities the catalog does not
 * know are counted in the note underneath rather than being placed
 * somewhere plausible.
 */
export function RegionMap({
  markers,
  height = 300,
  unit = "item",
  onSelect,
  selected,
}: {
  markers: MapMarker[];
  height?: number;
  unit?: string;
  onSelect?: (cityKey: string | null) => void;
  selected?: string | null;
}) {
  const [hovered, setHovered] = useState<string | null>(null);
  const [containerRef, width] = useMeasuredWidth(280);

  const placed = markers
    .map((marker) => ({ marker, city: CITY_BY_KEY.get(marker.cityKey) }))
    .filter((entry): entry is { marker: MapMarker; city: NonNullable<typeof entry.city> } =>
      Boolean(entry.city),
    )
    .filter((entry) => entry.marker.count > 0);

  const unplaced = markers.filter(
    (marker) => marker.count > 0 && !CITY_BY_KEY.has(marker.cityKey),
  );

  const peak = Math.max(...placed.map((entry) => entry.marker.count), 1);
  const outline =
    OUTLINE.map(([lon, lat], index) => {
      const { x, y } = project(lon, lat, width, height);
      return `${index ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`;
    }).join(" ") + " Z";

  const shown = hovered ?? selected ?? null;
  const shownEntry = placed.find((entry) => entry.city.key === shown);

  return (
    <figure ref={containerRef}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width={width}
        height={height}
        className="block"
        role="img"
        aria-label={`Distribution across ${placed.length} cities`}
      >
        <path
          d={outline}
          fill="var(--color-sunken)"
          stroke="var(--color-hairline-strong)"
          strokeWidth="1"
          strokeLinejoin="round"
        />

        {placed
          // Largest first so a small marker is never hidden under a big one.
          .sort((a, b) => b.marker.count - a.marker.count)
          .map(({ marker, city }) => {
            const { x, y } = project(city.lon, city.lat, width, height);
            // Area-proportional: r = sqrt(share) keeps the ink honest.
            const radius = 4 + Math.sqrt(marker.count / peak) * 14;
            const isActive = shown === city.key;

            return (
              <g
                key={city.key}
                className="cursor-pointer"
                onMouseEnter={() => setHovered(city.key)}
                onMouseLeave={() => setHovered(null)}
                onClick={() => onSelect?.(selected === city.key ? null : city.key)}
              >
                <circle
                  cx={x}
                  cy={y}
                  r={radius}
                  fill="var(--color-accent)"
                  opacity={isActive ? 0.42 : 0.24}
                  className="transition-opacity"
                />
                <circle
                  cx={x}
                  cy={y}
                  r={isActive ? 4 : 3}
                  fill="var(--color-accent)"
                  stroke="var(--color-surface)"
                  strokeWidth="1.5"
                />
                <title>{`${city.label}: ${countOf(marker.count, unit)}`}</title>
              </g>
            );
          })}

        {/* Labels only for the few largest: everything labelled is nothing
            read, and the hover line carries the rest. */}
        {placed
          .slice()
          .sort((a, b) => b.marker.count - a.marker.count)
          .slice(0, 5)
          .map(({ city }) => {
            const { x, y } = project(city.lon, city.lat, width, height);
            return (
              <text
                key={`label-${city.key}`}
                x={x}
                y={y - 10}
                textAnchor="middle"
                fontSize="10"
                fontWeight="600"
                fill="var(--color-ink-soft)"
                style={{ pointerEvents: "none" }}
              >
                {city.label}
              </text>
            );
          })}
      </svg>

      <figcaption className="mt-1.5 min-h-5 text-[11px]" style={{ color: "var(--color-ink-soft)" }}>
        {shownEntry ? (
          <>
            <span className="font-semibold">{shownEntry.city.label}</span> —{" "}
            <span className="tnum">{countOf(shownEntry.marker.count, unit)}</span>
            {shownEntry.marker.detail ? ` · ${shownEntry.marker.detail}` : ""}
          </>
        ) : (
          <>Marker area is proportional to count. Outline is a simplified national border.</>
        )}
      </figcaption>

      {unplaced.length > 0 ? (
        <p className="mt-1 text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
          Not placed: {unplaced.map((marker) => humanise(marker.cityKey)).join(", ")} — outside
          the catalog&rsquo;s city list, so counted but not drawn.
        </p>
      ) : null}
    </figure>
  );
}
