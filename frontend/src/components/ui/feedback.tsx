"use client";

import type { ReactNode } from "react";

import { IconInfo, IconRefresh, IconSpinner, IconWarning } from "@/components/icons";
import type { AsyncStatus } from "@/lib/use-async";

/* --- Skeletons ---------------------------------------------------------- */

export function Skeleton({
  className = "",
  width,
  height = 12,
}: {
  className?: string;
  width?: number | string;
  height?: number | string;
}) {
  return (
    <span
      className={`skeleton block ${className}`}
      style={{ width: width ?? "100%", height }}
      aria-hidden
    />
  );
}

export function SkeletonStats({ count = 4 }: { count?: number }) {
  return (
    <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4" aria-hidden>
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="card p-4">
          <Skeleton width="45%" height={9} />
          <Skeleton className="mt-3" width="60%" height={22} />
          <Skeleton className="mt-3" width="80%" height={9} />
        </div>
      ))}
    </div>
  );
}

export function SkeletonCards({ count = 3, lines = 3 }: { count?: number; lines?: number }) {
  return (
    <div className="space-y-2.5" aria-hidden>
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="card p-4">
          <div className="flex gap-2">
            <Skeleton width={70} height={10} />
            <Skeleton width={50} height={10} />
          </div>
          <Skeleton className="mt-3" width="72%" height={14} />
          {Array.from({ length: lines }, (_, line) => (
            <Skeleton
              key={line}
              className="mt-2"
              width={line === lines - 1 ? "55%" : "100%"}
              height={9}
            />
          ))}
        </div>
      ))}
    </div>
  );
}

export function SkeletonTable({ rows = 6 }: { rows?: number }) {
  return (
    <div className="card overflow-hidden" aria-hidden>
      {Array.from({ length: rows }, (_, index) => (
        <div
          key={index}
          className="flex items-center gap-4 px-4 py-3.5"
          style={{
            borderTop: index === 0 ? undefined : "1px solid var(--color-hairline)",
          }}
        >
          <Skeleton width="34%" height={11} />
          <Skeleton width="18%" height={11} />
          <Skeleton className="ml-auto" width={64} height={11} />
        </div>
      ))}
    </div>
  );
}

/* --- Empty, error, loading --------------------------------------------- */

/**
 * Shown wherever there is nothing to show.
 *
 * Deliberately explicit about *why* it is empty and what would fill it. A
 * blank panel reads as a broken product; "812 articles collected, none
 * mentioning your industry" reads as a working one being honest. `watching`
 * lists what the platform is monitoring on the reader's behalf, which is
 * the other half of the answer.
 */
export function EmptyState({
  title,
  detail,
  watching,
  action,
  icon,
  compact = false,
}: {
  title: string;
  detail: ReactNode;
  watching?: string[];
  action?: ReactNode;
  icon?: ReactNode;
  compact?: boolean;
}) {
  return (
    <div
      className={`card flex flex-col items-center gap-2 text-center ${
        compact ? "px-5 py-7" : "px-6 py-12"
      }`}
    >
      {icon ? (
        <span className="mb-1" style={{ color: "var(--color-ink-muted)" }}>
          {icon}
        </span>
      ) : null}
      <p className="text-[14px] font-semibold">{title}</p>
      <p
        className="max-w-md text-[13px] leading-relaxed"
        style={{ color: "var(--color-ink-muted)" }}
      >
        {detail}
      </p>
      {watching && watching.length > 0 ? (
        <div className="mt-2 max-w-lg">
          <p className="label mb-1.5">Currently monitoring</p>
          <div className="flex flex-wrap justify-center gap-1.5">
            {watching.slice(0, 12).map((item) => (
              <span key={item} className="pill">
                {item}
              </span>
            ))}
            {watching.length > 12 ? (
              <span className="pill">+{watching.length - 12} more</span>
            ) : null}
          </div>
        </div>
      ) : null}
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <p
      role="alert"
      className="mb-4 flex items-start gap-2 rounded-lg border px-3 py-2.5 text-[13px]"
      style={{
        borderColor: "color-mix(in oklch, var(--color-critical) 35%, transparent)",
        backgroundColor: "var(--color-critical-wash)",
        color: "var(--color-critical-ink)",
      }}
    >
      <IconWarning size={15} className="mt-px" />
      <span className="min-w-0">{children}</span>
    </p>
  );
}

export function InfoNote({ children }: { children: ReactNode }) {
  return (
    <p
      className="flex items-start gap-2 rounded-lg border px-3 py-2.5 text-[12px] leading-relaxed"
      style={{
        borderColor: "var(--color-hairline)",
        backgroundColor: "var(--color-sunken)",
        color: "var(--color-ink-soft)",
      }}
    >
      <IconInfo size={14} className="mt-px shrink-0" />
      <span className="min-w-0">{children}</span>
    </p>
  );
}

export function ErrorState({
  message,
  onRetry,
  title = "That section could not be loaded",
}: {
  message: string;
  onRetry?: () => void;
  title?: string;
}) {
  return (
    <div className="card flex flex-col items-center gap-2 px-6 py-10 text-center">
      <span style={{ color: "var(--color-critical)" }}>
        <IconWarning size={20} />
      </span>
      <p className="text-[14px] font-semibold">{title}</p>
      <p
        className="max-w-md text-[13px] leading-relaxed"
        style={{ color: "var(--color-ink-muted)" }}
      >
        {message}
      </p>
      {onRetry ? (
        <button type="button" onClick={onRetry} className="btn-ghost btn-sm mt-2">
          <IconRefresh size={13} />
          Try again
        </button>
      ) : null}
    </div>
  );
}

export function Loading({ message = "Loading" }: { message?: string }) {
  return (
    <div
      className="flex items-center justify-center gap-2 py-10 text-[13px]"
      style={{ color: "var(--color-ink-muted)" }}
      role="status"
    >
      <IconSpinner size={15} />
      {message}
    </div>
  );
}

/**
 * The loading / error / empty / ready switch, in one place.
 *
 * Every list in the product has the same four outcomes, and writing the
 * ladder by hand in each page is how one of them quietly ends up missing.
 */
export function StateView({
  status,
  error,
  isEmpty,
  skeleton,
  empty,
  onRetry,
  children,
  refreshing = false,
}: {
  status: AsyncStatus;
  error?: string | null;
  isEmpty?: boolean;
  skeleton?: ReactNode;
  empty?: ReactNode;
  onRetry?: () => void;
  children: ReactNode;
  refreshing?: boolean;
}) {
  if (status === "loading") return <>{skeleton ?? <Loading />}</>;
  if (status === "error") {
    return <ErrorState message={error ?? "Something went wrong."} onRetry={onRetry} />;
  }

  return (
    <>
      {error ? <ErrorNote>{error}</ErrorNote> : null}
      {isEmpty ? (
        empty
      ) : (
        <div
          className="transition-opacity duration-150"
          style={{ opacity: refreshing ? 0.55 : 1 }}
        >
          {children}
        </div>
      )}
    </>
  );
}

/** A dismissible inline message, used after an action completes. */
export function Banner({
  tone = "accent",
  children,
  onDismiss,
}: {
  tone?: "accent" | "good" | "warning";
  children: ReactNode;
  onDismiss?: () => void;
}) {
  const ink =
    tone === "good"
      ? "var(--color-good-ink)"
      : tone === "warning"
        ? "var(--color-warning-ink)"
        : "var(--color-accent-ink)";
  const wash =
    tone === "good"
      ? "var(--color-good-wash)"
      : tone === "warning"
        ? "var(--color-warning-wash)"
        : "var(--color-accent-wash)";

  return (
    <div
      className="animate-fade mb-4 flex items-start gap-2 rounded-lg px-3 py-2.5 text-[12px] leading-relaxed"
      style={{ backgroundColor: wash, color: ink }}
      role="status"
    >
      <span className="min-w-0 flex-1">{children}</span>
      {onDismiss ? (
        <button type="button" onClick={onDismiss} className="shrink-0 text-[11px] font-semibold">
          Dismiss
        </button>
      ) : null}
    </div>
  );
}
