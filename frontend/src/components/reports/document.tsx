"use client";

import type { ReactNode } from "react";

import { Logo } from "@/components/brand";
import { Note } from "@/components/ui";
import { formatDateTime } from "@/lib/format";

/**
 * The document frame.
 *
 * Everything inside this wrapper is written to read on paper as well as on
 * screen: a masthead that survives printing, section headings that break
 * cleanly, and a footer on every report stating what the figures are and
 * are not. The screen chrome around it carries `no-print`, so what prints
 * is the document and nothing else.
 */
export function ReportDocument({
  title,
  business,
  period,
  summary,
  children,
  footnote,
}: {
  title: string;
  business: string;
  period: string;
  summary?: ReactNode;
  children: ReactNode;
  footnote?: ReactNode;
}) {
  return (
    <article className="card print-full overflow-hidden" id="report-document">
      <header
        className="border-b px-6 py-5 sm:px-8"
        style={{ borderColor: "var(--color-hairline)" }}
      >
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="label">{business}</p>
            <h2 className="mt-1 text-[20px] leading-tight font-bold tracking-[-0.025em]">
              {title}
            </h2>
            <p className="mt-1 text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
              Period covered: {period}
            </p>
          </div>
          <span className="shrink-0 opacity-80">
            <Logo size={28} />
          </span>
        </div>

        {summary ? (
          <div
            className="mt-4 rounded-lg border px-3.5 py-3 text-[13px] leading-relaxed"
            style={{
              borderColor: "var(--color-hairline)",
              backgroundColor: "var(--color-sunken)",
            }}
          >
            {summary}
          </div>
        ) : null}
      </header>

      <div className="space-y-7 px-6 py-6 sm:px-8">{children}</div>

      <footer
        className="border-t px-6 py-4 sm:px-8"
        style={{ borderColor: "var(--color-hairline)" }}
      >
        <Note>
          {footnote ??
            "Every figure in this report comes from an observation the platform stored, with its source. Nothing is projected, averaged across incompatible units, or generated to fill a section. Where a section is empty, no matching row was collected in the period."}
        </Note>
        <Note className="mt-1">Generated {formatDateTime(new Date().toISOString())}.</Note>
      </footer>
    </article>
  );
}

export function ReportSection({
  heading,
  hint,
  count,
  children,
  empty,
}: {
  heading: string;
  hint?: ReactNode;
  count?: number;
  children: ReactNode;
  /** Shown instead of children when the section has nothing in it. */
  empty?: ReactNode;
}) {
  const isEmpty = count === 0;

  return (
    <section className="print-break">
      <div className="mb-2.5 flex items-baseline justify-between gap-3">
        <h3 className="text-[14px] font-bold tracking-[-0.01em]">{heading}</h3>
        {count !== undefined ? (
          <span className="tnum text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {count}
          </span>
        ) : null}
      </div>
      {hint ? <Note className="mb-2.5">{hint}</Note> : null}
      {isEmpty ? (
        <p
          className="rounded-lg border px-3.5 py-3 text-[12px] leading-relaxed"
          style={{
            borderColor: "var(--color-hairline)",
            color: "var(--color-ink-muted)",
          }}
        >
          {empty ?? "Nothing was collected for this section in the period covered."}
        </p>
      ) : (
        children
      )}
    </section>
  );
}

/** A small figure row inside a report, printed as text rather than cards. */
export function ReportFigures({
  figures,
}: {
  figures: { label: string; value: string | number; note?: string }[];
}) {
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {figures.map((figure) => (
        <div
          key={figure.label}
          className="rounded-lg border px-3 py-2.5"
          style={{ borderColor: "var(--color-hairline)" }}
        >
          <dt className="label">{figure.label}</dt>
          <dd className="tnum mt-1.5 text-[20px] leading-none font-semibold">{figure.value}</dd>
          {figure.note ? <Note className="mt-1">{figure.note}</Note> : null}
        </div>
      ))}
    </dl>
  );
}

/** A plain bulleted entry: headline, body, attribution. */
export function ReportEntry({
  title,
  meta,
  children,
  tag,
}: {
  title: ReactNode;
  meta?: ReactNode;
  children?: ReactNode;
  tag?: ReactNode;
}) {
  return (
    <li
      className="border-t py-3 first:border-t-0 first:pt-0"
      style={{ borderColor: "var(--color-hairline)" }}
    >
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        {tag}
        <p className="min-w-0 flex-1 text-[13px] leading-snug font-semibold">{title}</p>
      </div>
      {children ? (
        <div
          className="mt-1 text-[12px] leading-relaxed"
          style={{ color: "var(--color-ink-soft)" }}
        >
          {children}
        </div>
      ) : null}
      {meta ? <Note className="mt-1">{meta}</Note> : null}
    </li>
  );
}
