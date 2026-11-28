"use client";

import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";

import { IconArrowDown, IconArrowUp, IconMinus } from "@/components/icons";

/* --- Surfaces ----------------------------------------------------------- */

export function Card({
  children,
  className = "",
  padded = true,
  hover = false,
  raised = false,
  style,
}: {
  children: ReactNode;
  className?: string;
  padded?: boolean;
  hover?: boolean;
  raised?: boolean;
  style?: CSSProperties;
}) {
  return (
    <div
      className={[
        "card",
        padded ? "p-5" : "",
        hover ? "card-hover" : "",
        raised ? "card-raise" : "",
        className,
      ]
        .filter(Boolean)
        .join(" ")}
      style={style}
    >
      {children}
    </div>
  );
}

/**
 * A titled card.
 *
 * `hint` is one sentence under the title explaining what the panel counts or
 * where the figures came from. It is not decoration: most panels in this
 * product need to say what they are measuring before the measurement means
 * anything.
 */
export function Panel({
  title,
  hint,
  action,
  footer,
  children,
  className = "",
  bodyClassName = "mt-4",
}: {
  title?: ReactNode;
  hint?: ReactNode;
  action?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <section className={`card print-break ${className}`}>
      {title || action ? (
        <div className="flex items-start justify-between gap-3 px-5 pt-5">
          <div className="min-w-0">
            {title ? (
              <h2 className="text-[13px] font-bold tracking-[-0.01em]">{title}</h2>
            ) : null}
            {hint ? (
              <p
                className="mt-1 text-[12px] leading-relaxed"
                style={{ color: "var(--color-ink-muted)" }}
              >
                {hint}
              </p>
            ) : null}
          </div>
          {action ? <div className="shrink-0">{action}</div> : null}
        </div>
      ) : null}
      <div className={`px-5 pb-5 ${title || action ? bodyClassName : "pt-5"}`}>{children}</div>
      {footer ? (
        <div
          className="border-t px-5 py-3 text-[11px]"
          style={{ borderColor: "var(--color-hairline)", color: "var(--color-ink-muted)" }}
        >
          {footer}
        </div>
      ) : null}
    </section>
  );
}

/* --- Headings ----------------------------------------------------------- */

export function PageHeader({
  title,
  description,
  actions,
  children,
}: {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="mb-5">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
        <div className="min-w-0">
          <h1 className="text-[22px] leading-tight font-bold tracking-[-0.025em]">{title}</h1>
          {description ? (
            <p
              className="mt-1 max-w-2xl text-[13px] leading-relaxed"
              style={{ color: "var(--color-ink-muted)" }}
            >
              {description}
            </p>
          ) : null}
        </div>
        {actions ? (
          <div className="no-print flex flex-wrap items-center gap-2">{actions}</div>
        ) : null}
      </div>
      {children ? <div className="mt-4">{children}</div> : null}
    </header>
  );
}

export function SectionHeading({
  title,
  hint,
  action,
  href,
  hrefLabel = "View all",
}: {
  title: ReactNode;
  hint?: ReactNode;
  action?: ReactNode;
  href?: string;
  hrefLabel?: string;
}) {
  return (
    <div className="mb-2.5 flex items-end justify-between gap-3">
      <div className="min-w-0">
        <h2 className="text-[13px] font-bold tracking-[-0.01em]">{title}</h2>
        {hint ? (
          <p className="mt-0.5 text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
            {hint}
          </p>
        ) : null}
      </div>
      {action ??
        (href ? (
          <Link href={href} className="link shrink-0 text-[12px] font-medium no-print">
            {hrefLabel}
          </Link>
        ) : null)}
    </div>
  );
}

/* --- Labels ------------------------------------------------------------- */

export type Tone = "neutral" | "accent" | "good" | "warning" | "serious" | "critical";

const TONE_INK: Record<Tone, string> = {
  neutral: "var(--color-ink-soft)",
  accent: "var(--color-accent-ink)",
  good: "var(--color-good-ink)",
  warning: "var(--color-warning-ink)",
  serious: "var(--color-serious-ink)",
  critical: "var(--color-critical-ink)",
};

const TONE_WASH: Record<Tone, string> = {
  neutral: "var(--color-sunken)",
  accent: "var(--color-accent-wash)",
  good: "var(--color-good-wash)",
  warning: "var(--color-warning-wash)",
  serious: "var(--color-warning-wash)",
  critical: "var(--color-critical-wash)",
};

/**
 * A word with a tint behind it.
 *
 * The word is always present and always sufficient: the tint narrows it
 * down faster for a reader who can see it, and carries nothing on its own
 * for a reader who cannot.
 */
export function Badge({
  children,
  tone = "neutral",
  solid = false,
  className = "",
  title,
}: {
  children: ReactNode;
  tone?: Tone;
  solid?: boolean;
  className?: string;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap ${className}`}
      style={
        solid
          ? { backgroundColor: TONE_WASH[tone], color: TONE_INK[tone] }
          : { color: TONE_INK[tone] }
      }
    >
      {children}
    </span>
  );
}

/** Neutral outlined pill: a fact, not a status. */
export function Tag({
  children,
  title,
  className = "",
}: {
  children: ReactNode;
  title?: string;
  className?: string;
}) {
  return (
    <span className={`pill ${className}`} title={title}>
      {children}
    </span>
  );
}

/** A coloured square that stands in for a series in a chart. */
export function Swatch({ colour, className = "" }: { colour: string; className?: string }) {
  return (
    <span
      aria-hidden
      className={`size-2 shrink-0 rounded-[3px] ${className}`}
      style={{ backgroundColor: colour }}
    />
  );
}

/* --- Figures ------------------------------------------------------------ */

export interface Delta {
  value: string;
  direction: "up" | "down" | "flat";
  /** Which direction is good. Costs rising is bad; demand rising is good. */
  polarity?: "higher-better" | "lower-better" | "neutral";
}

function deltaTone(delta: Delta): string {
  if (delta.direction === "flat") return "var(--color-ink-muted)";
  const polarity = delta.polarity ?? "neutral";
  if (polarity === "neutral") return "var(--color-ink-soft)";
  const good =
    polarity === "higher-better" ? delta.direction === "up" : delta.direction === "down";
  return good ? "var(--color-good-ink)" : "var(--color-critical-ink)";
}

/**
 * One figure and its label.
 *
 * The delta carries an arrow and a word as well as a colour — red and green
 * are exactly the pair a colourblind reader cannot separate, and "costs are
 * up 8%" is not a detail to lose to a hue.
 */
export function Stat({
  value,
  label,
  caption,
  delta,
  icon,
  href,
  chart,
  compact = false,
}: {
  value: number | string;
  label: string;
  caption?: ReactNode;
  delta?: Delta | null;
  icon?: ReactNode;
  href?: string;
  chart?: ReactNode;
  compact?: boolean;
}) {
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <p className="label">{label}</p>
        {icon ? <span style={{ color: "var(--color-ink-muted)" }}>{icon}</span> : null}
      </div>

      <p
        className={`tnum mt-2 leading-none font-semibold tracking-[-0.02em] ${
          compact ? "text-[20px]" : "text-[26px]"
        }`}
      >
        {value}
      </p>

      {delta ? (
        <p
          className="mt-1.5 flex items-center gap-1 text-[12px] font-medium"
          style={{ color: deltaTone(delta) }}
        >
          {delta.direction === "up" ? (
            <IconArrowUp size={12} strokeWidth={2.4} />
          ) : delta.direction === "down" ? (
            <IconArrowDown size={12} strokeWidth={2.4} />
          ) : (
            <IconMinus size={12} strokeWidth={2.4} />
          )}
          <span className="tnum">{delta.value}</span>
        </p>
      ) : null}

      {caption ? (
        <p className="mt-1.5 text-[11px] leading-snug" style={{ color: "var(--color-ink-muted)" }}>
          {caption}
        </p>
      ) : null}

      {chart ? <div className="mt-3">{chart}</div> : null}
    </>
  );

  if (href) {
    return (
      <Link href={href} className="card card-hover block p-4">
        {body}
      </Link>
    );
  }
  return <div className="card p-4">{body}</div>;
}

/** A label/value pair for dense definition lists. */
export function DataRow({
  label,
  value,
  mono = false,
}: {
  label: ReactNode;
  value: ReactNode;
  mono?: boolean;
}) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1">
      <dt className="text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
        {label}
      </dt>
      <dd className={`text-right text-[13px] ${mono ? "font-mono tnum" : ""}`}>{value}</dd>
    </div>
  );
}

/** A thin proportion bar. Used under a figure, never instead of one. */
export function Meter({
  value,
  total,
  label,
  caption,
  tone = "var(--color-s1)",
}: {
  value: number;
  total: number;
  label: string;
  caption?: ReactNode;
  tone?: string;
}) {
  const pct = total > 0 ? Math.min(100, (value / total) * 100) : 0;

  return (
    <div className="card p-4">
      <p className="label">{label}</p>
      <p className="mt-2 flex items-baseline gap-1.5">
        <span className="tnum text-[26px] leading-none font-semibold tracking-[-0.02em]">
          {value}
        </span>
        <span className="tnum text-[14px]" style={{ color: "var(--color-ink-muted)" }}>
          / {total}
        </span>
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
          style={{ width: `${pct}%`, backgroundColor: tone }}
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

/** Small muted text. Used for provenance notes under a figure or list. */
export function Note({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <p
      className={`text-[11px] leading-relaxed ${className}`}
      style={{ color: "var(--color-ink-muted)" }}
    >
      {children}
    </p>
  );
}

/** An external link, marked as leaving the product. */
export function SourceLink({
  href,
  children,
  className = "",
}: {
  href: string | null | undefined;
  children: ReactNode;
  className?: string;
}) {
  if (!href) {
    return (
      <span className={`text-[11px] ${className}`} style={{ color: "var(--color-ink-muted)" }}>
        {children}
      </span>
    );
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      className={`link text-[11px] font-medium ${className}`}
    >
      {children}
    </a>
  );
}
