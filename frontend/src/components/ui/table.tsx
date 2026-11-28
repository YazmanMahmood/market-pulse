"use client";

import { type ReactNode, useMemo, useState } from "react";

import { IconArrowDown, IconArrowUp } from "@/components/icons";

export interface Column<T> {
  key: string;
  header: ReactNode;
  /** Right-aligned and tabular. Use for anything a reader scans down. */
  numeric?: boolean;
  /** Hidden below `sm`. Use for context, never for the row's identity. */
  secondary?: boolean;
  width?: string;
  render: (row: T) => ReactNode;
  /** Returning null leaves the column unsortable. */
  sortValue?: (row: T) => string | number | null;
}

/**
 * A table.
 *
 * Sorting is client-side and applies to what is on screen, which is the
 * honest behaviour for a server-paged list: "sort this page" is what it
 * does and the caption says so when more rows exist than are loaded.
 *
 * Below `sm` the table collapses to stacked rows rather than scrolling
 * horizontally — a rate sheet read on a phone is a real use here, and a
 * table that needs two-finger panning is not read at all.
 */
export function DataTable<T>({
  rows,
  columns,
  rowKey,
  onRowClick,
  caption,
  empty,
  dense = false,
}: {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string;
  onRowClick?: (row: T) => void;
  caption?: ReactNode;
  empty?: ReactNode;
  dense?: boolean;
}) {
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" } | null>(null);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    const column = columns.find((item) => item.key === sort.key);
    if (!column?.sortValue) return rows;

    const read = column.sortValue;
    return [...rows].sort((a, b) => {
      const left = read(a);
      const right = read(b);
      // Missing values sort last in either direction: a blank is not a zero
      // and must not win a "lowest price" sort.
      if (left === null && right === null) return 0;
      if (left === null) return 1;
      if (right === null) return -1;
      const order = typeof left === "number" && typeof right === "number"
        ? left - right
        : String(left).localeCompare(String(right));
      return sort.dir === "asc" ? order : -order;
    });
  }, [rows, columns, sort]);

  if (rows.length === 0 && empty) return <>{empty}</>;

  function toggle(key: string) {
    setSort((current) => {
      if (current?.key !== key) return { key, dir: "desc" };
      if (current.dir === "desc") return { key, dir: "asc" };
      return null;
    });
  }

  const pad = dense ? "px-3 py-2" : "px-4 py-3";

  return (
    <div className="card overflow-hidden">
      {/* Table layout from sm up. */}
      <div className="hidden overflow-x-auto scroll-subtle sm:block">
        <table className="w-full border-collapse">
          <thead>
            <tr>
              {columns.map((column) => {
                const sortable = Boolean(column.sortValue);
                const active = sort?.key === column.key;
                return (
                  <th
                    key={column.key}
                    scope="col"
                    style={{ width: column.width }}
                    className={`table-head ${column.numeric ? "text-right" : ""} ${
                      column.secondary ? "hidden lg:table-cell" : ""
                    }`}
                    aria-sort={
                      active ? (sort.dir === "asc" ? "ascending" : "descending") : undefined
                    }
                  >
                    {sortable ? (
                      <button
                        type="button"
                        onClick={() => toggle(column.key)}
                        className={`inline-flex items-center gap-1 transition-colors ${
                          column.numeric ? "flex-row-reverse" : ""
                        }`}
                        style={{ color: active ? "var(--color-ink)" : undefined }}
                      >
                        {column.header}
                        {active ? (
                          sort.dir === "asc" ? (
                            <IconArrowUp size={11} strokeWidth={2.4} />
                          ) : (
                            <IconArrowDown size={11} strokeWidth={2.4} />
                          )
                        ) : null}
                      </button>
                    ) : (
                      column.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {sorted.map((row) => (
              <tr
                key={rowKey(row)}
                className={`table-row ${onRowClick ? "cursor-pointer" : ""}`}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
              >
                {columns.map((column) => (
                  <td
                    key={column.key}
                    className={`${pad} align-middle text-[13px] ${
                      column.numeric ? "tnum text-right" : ""
                    } ${column.secondary ? "hidden lg:table-cell" : ""}`}
                  >
                    {column.render(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Stacked rows below sm. */}
      <ul className="sm:hidden">
        {sorted.map((row) => (
          <li
            key={rowKey(row)}
            className="px-4 py-3 not-first:border-t"
            style={{ borderColor: "var(--color-hairline)" }}
            onClick={onRowClick ? () => onRowClick(row) : undefined}
          >
            {columns.map((column, index) =>
              index === 0 ? (
                <div key={column.key} className="text-[13px] font-medium">
                  {column.render(row)}
                </div>
              ) : column.header === "" ? (
                // A header-less column is actions, not data: it keeps its
                // controls but is not given a label row it has no name for.
                <div key={column.key} className="mt-1.5">
                  {column.render(row)}
                </div>
              ) : (
                <div
                  key={column.key}
                  className="mt-1 flex items-baseline justify-between gap-3"
                >
                  <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                    {column.header}
                  </span>
                  <span className={`text-[12px] ${column.numeric ? "tnum" : ""}`}>
                    {column.render(row)}
                  </span>
                </div>
              ),
            )}
          </li>
        ))}
      </ul>

      {caption ? (
        <p
          className="border-t px-4 py-2.5 text-[11px]"
          style={{ borderColor: "var(--color-hairline)", color: "var(--color-ink-muted)" }}
        >
          {caption}
        </p>
      ) : null}
    </div>
  );
}

/** A plain list of rows inside a card, for lists that are not tabular. */
export function RowList({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <ul className={`card overflow-hidden ${className}`}>
      {children}
    </ul>
  );
}

export function Row({
  children,
  onClick,
  className = "",
}: {
  children: ReactNode;
  onClick?: () => void;
  className?: string;
}) {
  return (
    <li
      className={`flex flex-wrap items-center gap-x-3 gap-y-1.5 px-4 py-3 not-first:border-t transition-colors ${
        onClick ? "cursor-pointer hover:bg-[var(--color-sunken)]" : ""
      } ${className}`}
      style={{ borderColor: "var(--color-hairline)" }}
      onClick={onClick}
    >
      {children}
    </li>
  );
}
