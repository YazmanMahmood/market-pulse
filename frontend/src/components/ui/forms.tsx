"use client";

import { type ReactNode, useId } from "react";

import { IconClose, IconSearch } from "@/components/icons";

/* --- Text and select ---------------------------------------------------- */

export function Field({
  label,
  value,
  onChange,
  placeholder,
  onEnter,
  type = "text",
  autoComplete,
  hint,
  required,
  disabled,
  multiline,
  rows = 3,
}: {
  label?: string;
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  onEnter?: () => void;
  type?: string;
  autoComplete?: string;
  hint?: ReactNode;
  required?: boolean;
  disabled?: boolean;
  multiline?: boolean;
  rows?: number;
}) {
  const shared = {
    value,
    placeholder,
    required,
    disabled,
    onChange: (event: { target: { value: string } }) => onChange(event.target.value),
    className: `input ${label ? "mt-1.5" : ""}`,
  };

  return (
    <label className="block">
      {label ? <span className="label">{label}</span> : null}
      {multiline ? (
        <textarea {...shared} rows={rows} className={`${shared.className} resize-y leading-relaxed`} />
      ) : (
        <input
          {...shared}
          type={type}
          autoComplete={autoComplete}
          onKeyDown={(event) => {
            if (event.key === "Enter" && onEnter) {
              event.preventDefault();
              onEnter();
            }
          }}
        />
      )}
      {hint ? (
        <span className="mt-1.5 block text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
          {hint}
        </span>
      ) : null}
    </label>
  );
}

export interface Option {
  value: string;
  label: string;
}

export function SelectField({
  label,
  value,
  options,
  onChange,
  disabled,
  hint,
}: {
  label?: string;
  value: string;
  options: Option[];
  onChange: (next: string) => void;
  disabled?: boolean;
  hint?: ReactNode;
}) {
  return (
    <label className="block min-w-0">
      {label ? <span className="label">{label}</span> : null}
      <select
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        className={`select ${label ? "mt-1.5" : ""}`}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      {hint ? (
        <span className="mt-1.5 block text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
          {hint}
        </span>
      ) : null}
    </label>
  );
}

export function SearchInput({
  value,
  onChange,
  placeholder = "Search",
  label,
  className = "",
}: {
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  label?: string;
  className?: string;
}) {
  const id = useId();
  return (
    <div className={`relative min-w-0 ${className}`}>
      {label ? (
        <label className="label mb-1.5 block" htmlFor={id}>
          {label}
        </label>
      ) : null}
      <span
        className="pointer-events-none absolute left-2.5 flex items-center"
        style={{
          top: label ? "calc(50% + 0.6rem)" : "50%",
          transform: "translateY(-50%)",
          color: "var(--color-ink-muted)",
        }}
      >
        <IconSearch size={14} />
      </span>
      <input
        id={id}
        type="search"
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="input pl-8"
      />
    </div>
  );
}

/* --- Toggles ------------------------------------------------------------ */

/** Toggleable pill. Used wherever a selection is multiple-choice. */
export function Chip({
  children,
  selected,
  onClick,
  count,
  disabled,
}: {
  children: ReactNode;
  selected: boolean;
  onClick: () => void;
  count?: number;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={selected}
      className="inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[12px] font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-40"
      style={
        selected
          ? {
              borderColor: "var(--color-accent)",
              backgroundColor: "var(--color-accent-wash)",
              color: "var(--color-accent-ink)",
            }
          : {
              borderColor: "var(--color-hairline)",
              backgroundColor: "var(--color-surface)",
              color: "var(--color-ink-soft)",
            }
      }
    >
      {children}
      {count !== undefined ? (
        <span className="tnum text-[11px] opacity-70">{count}</span>
      ) : null}
    </button>
  );
}

/**
 * A segmented control.
 *
 * Used where the options are mutually exclusive views of the same data —
 * a time range, a stance filter — and a dropdown would hide the choices
 * that are the point.
 */
export function Segmented<T extends string | number>({
  value,
  options,
  onChange,
  label,
  size = "md",
}: {
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (next: T) => void;
  label?: string;
  size?: "sm" | "md";
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className="inline-flex rounded-lg p-0.5"
      style={{ backgroundColor: "var(--color-sunken)" }}
    >
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={String(option.value)}
            type="button"
            title={option.title}
            onClick={() => onChange(option.value)}
            aria-pressed={active}
            className={`rounded-[0.4rem] font-medium whitespace-nowrap transition-colors ${
              size === "sm" ? "px-2 py-1 text-[11px]" : "px-2.5 py-1.5 text-[12px]"
            }`}
            style={
              active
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
        );
      })}
    </div>
  );
}

/** A switch, for a preference that is on or off. */
export function Toggle({
  checked,
  onChange,
  label,
  description,
  disabled,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: ReactNode;
  description?: ReactNode;
  disabled?: boolean;
}) {
  return (
    <label
      className={`flex items-start justify-between gap-4 ${
        disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer"
      }`}
    >
      <span className="min-w-0">
        <span className="block text-[13px] font-medium">{label}</span>
        {description ? (
          <span
            className="mt-0.5 block text-[11px] leading-relaxed"
            style={{ color: "var(--color-ink-muted)" }}
          >
            {description}
          </span>
        ) : null}
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className="relative mt-0.5 h-5 w-9 shrink-0 rounded-full transition-colors"
        style={{
          backgroundColor: checked ? "var(--color-accent)" : "var(--color-hairline-strong)",
        }}
      >
        <span
          className="absolute top-0.5 size-4 rounded-full bg-white transition-[left] duration-150"
          style={{ left: checked ? "1.125rem" : "0.125rem" }}
        />
      </button>
    </label>
  );
}

/* --- Filter chrome ------------------------------------------------------ */

/**
 * The filter strip above a list.
 *
 * Filters sit in one row above the data rather than in a sidebar: the
 * reader has to be able to see, without scrolling, which filters are
 * narrowing what they are looking at. `onClear` appears only when
 * something is actually applied.
 */
export function FilterBar({
  children,
  onClear,
  activeCount = 0,
  summary,
}: {
  children: ReactNode;
  onClear?: () => void;
  activeCount?: number;
  summary?: ReactNode;
}) {
  return (
    <div className="card no-print mb-4 p-3.5">
      <div className="flex flex-wrap items-end gap-3">{children}</div>
      {(activeCount > 0 && onClear) || summary ? (
        <div
          className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t pt-2.5"
          style={{ borderColor: "var(--color-hairline)" }}
        >
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {summary}
          </span>
          {activeCount > 0 && onClear ? (
            <button
              type="button"
              onClick={onClear}
              className="inline-flex items-center gap-1 text-[11px] font-medium"
              style={{ color: "var(--color-accent)" }}
            >
              <IconClose size={11} />
              Clear {activeCount} {activeCount === 1 ? "filter" : "filters"}
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/** Previous/next over a server-paged list. */
export function Pagination({
  offset,
  limit,
  total,
  onChange,
  unit = "items",
}: {
  offset: number;
  limit: number;
  total: number;
  onChange: (nextOffset: number) => void;
  unit?: string;
}) {
  if (total <= limit) return null;
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + limit, total);

  return (
    <nav
      className="no-print mt-5 flex items-center justify-between gap-3"
      aria-label="Pagination"
    >
      <p className="tnum text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
        {from}–{to} of {total} {unit}
      </p>
      <div className="flex gap-2">
        <button
          type="button"
          className="btn-ghost btn-sm"
          disabled={offset === 0}
          onClick={() => onChange(Math.max(0, offset - limit))}
        >
          Previous
        </button>
        <button
          type="button"
          className="btn-ghost btn-sm"
          disabled={offset + limit >= total}
          onClick={() => onChange(offset + limit)}
        >
          Next
        </button>
      </div>
    </nav>
  );
}
