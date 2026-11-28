/**
 * Formatting, in one place.
 *
 * Every page in the product showed dates and numbers slightly differently
 * before this existed. The rules here are the ones the design depends on:
 * figures that sit in a column are tabular, a missing value renders as an
 * em dash rather than "null" or "0", and nothing is rounded in a way that
 * changes what a reader would conclude.
 */

const LOCALE = "en-PK";

const INT = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 0 });
const PRECISE = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 4 });

export const EMPTY = "—";

export function count(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return EMPTY;
  return INT.format(value);
}

export function decimal(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return EMPTY;
  return PRECISE.format(value);
}

/** Rs 12,450. The currency is always named; a bare number is ambiguous. */
export function money(value: number | null | undefined, currency = "PKR"): string {
  if (value === null || value === undefined || Number.isNaN(value)) return EMPTY;
  const prefix = currency === "PKR" ? "Rs" : currency;
  return `${prefix} ${INT.format(value)}`;
}

/**
 * Large money, abbreviated the way the local press writes it.
 *
 * Crore and lakh are what a Pakistani source publishes, so a figure lifted
 * from one reads wrong in millions. Only applied above a lakh; below that
 * the exact figure is shorter anyway.
 */
export function moneyShort(value: number | null | undefined, currency = "PKR"): string {
  if (value === null || value === undefined || Number.isNaN(value)) return EMPTY;
  const prefix = currency === "PKR" ? "Rs" : currency;
  const abs = Math.abs(value);
  if (abs >= 1_00_00_00_000) return `${prefix} ${(value / 1_00_00_00_000).toFixed(2)} kharab`;
  if (abs >= 1_00_00_000) return `${prefix} ${(value / 1_00_00_000).toFixed(2)} crore`;
  if (abs >= 1_00_000) return `${prefix} ${(value / 1_00_000).toFixed(2)} lakh`;
  return `${prefix} ${INT.format(value)}`;
}

export function percent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return EMPTY;
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}%`;
}

/** A 0–1 score as a whole-number percentage. */
export function ratio(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return EMPTY;
  return `${Math.round(value * 100)}%`;
}

function parse(value: string | null | undefined): Date | null {
  if (!value) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/** 14 Mar 2026 */
export function formatDate(value: string | null | undefined): string {
  const parsed = parse(value);
  if (!parsed) return EMPTY;
  return parsed.toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: "numeric" });
}

/** 14 Mar — for axes and dense rows, where the year is implied. */
export function formatDayMonth(value: string | null | undefined): string {
  const parsed = parse(value);
  if (!parsed) return EMPTY;
  return parsed.toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
}

/** 14 Mar 2026, 09:30 */
export function formatDateTime(value: string | null | undefined): string {
  const parsed = parse(value);
  if (!parsed) return EMPTY;
  return `${parsed.toLocaleDateString(LOCALE, {
    day: "numeric",
    month: "short",
    year: "numeric",
  })}, ${parsed.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" })}`;
}

/**
 * "4 hours ago", "in 3 days".
 *
 * Past a fortnight it hands back to the absolute date: "23 days ago" is
 * work to decode, and the date is what a reader wants by then.
 */
export function relativeTime(value: string | null | undefined): string {
  const parsed = parse(value);
  if (!parsed) return EMPTY;

  const deltaMs = parsed.getTime() - Date.now();
  const abs = Math.abs(deltaMs);
  const minute = 60_000;
  const hour = 60 * minute;
  const day = 24 * hour;

  if (abs < minute) return "just now";
  if (abs > 14 * day) return formatDate(value);

  const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  if (abs < hour) return rtf.format(Math.round(deltaMs / minute), "minute");
  if (abs < day) return rtf.format(Math.round(deltaMs / hour), "hour");
  return rtf.format(Math.round(deltaMs / day), "day");
}

/** Days until a deadline, phrased for a reader rather than a parser. */
export function deadlineLabel(value: string | null | undefined): string | null {
  const parsed = parse(value);
  if (!parsed) return null;
  const days = Math.round((parsed.getTime() - Date.now()) / 86_400_000);
  if (days < 0) return "closed";
  if (days === 0) return "closes today";
  if (days === 1) return "closes tomorrow";
  return `${days} days left`;
}

/** snake_case keys arrive from the catalog; they are not display strings. */
export function humanise(value: string | null | undefined): string {
  if (!value) return EMPTY;
  return value.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/** The bare hostname, for showing where a link goes without the clutter. */
export function hostOf(url: string | null | undefined): string {
  if (!url) return EMPTY;
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url.slice(0, 40);
  }
}

export function plural(n: number, singular: string, pluralForm?: string): string {
  return n === 1 ? singular : (pluralForm ?? `${singular}s`);
}

/** "3 sources" — the count and its noun, agreed. */
export function countOf(n: number, singular: string, pluralForm?: string): string {
  return `${count(n)} ${plural(n, singular, pluralForm)}`;
}

/** The ISO day, in local time, for grouping rows by date. */
export function isoDay(value: string | null | undefined): string | null {
  const parsed = parse(value);
  if (!parsed) return null;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())}`;
}

export function daysAgo(value: string | null | undefined): number | null {
  const parsed = parse(value);
  if (!parsed) return null;
  return Math.floor((Date.now() - parsed.getTime()) / 86_400_000);
}
