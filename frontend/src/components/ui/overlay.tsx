"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";

import { IconClose } from "@/components/icons";

/** Closes on Escape and on a click outside the returned ref. */
export function useDismiss(open: boolean, onClose: () => void) {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;

    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    const onPointer = (event: MouseEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) onClose();
    };

    document.addEventListener("keydown", onKey);
    // Deferred to the next frame: the click that opened the menu would
    // otherwise be the same click that is seen as "outside" it.
    const timer = window.setTimeout(() => document.addEventListener("mousedown", onPointer), 0);

    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onPointer);
      window.clearTimeout(timer);
    };
  }, [open, onClose]);

  return ref;
}

/**
 * A dropdown anchored to its trigger.
 *
 * Deliberately not a portal: every menu in this product sits inside a
 * header or a card that already establishes a stacking context, and a
 * portal would mean re-implementing the positioning the layout already
 * gives for free.
 */
export function Menu({
  trigger,
  children,
  align = "end",
  width = 220,
  label,
}: {
  trigger: (props: { open: boolean; toggle: () => void }) => ReactNode;
  children: (close: () => void) => ReactNode;
  align?: "start" | "end";
  width?: number;
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const ref = useDismiss(open, () => setOpen(false));

  return (
    <div className="relative" ref={ref}>
      {trigger({ open, toggle: () => setOpen((value) => !value) })}
      {open ? (
        <div
          role="menu"
          aria-label={label}
          className="popover animate-rise absolute z-50 mt-1.5 overflow-hidden p-1"
          style={{ width, [align === "end" ? "right" : "left"]: 0 }}
        >
          {children(() => setOpen(false))}
        </div>
      ) : null}
    </div>
  );
}

export function MenuItem({
  children,
  onClick,
  icon,
  tone = "default",
  selected = false,
}: {
  children: ReactNode;
  onClick?: () => void;
  icon?: ReactNode;
  tone?: "default" | "critical";
  selected?: boolean;
}) {
  return (
    <button
      type="button"
      role="menuitem"
      onClick={onClick}
      className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] transition-colors hover:bg-[var(--color-sunken)]"
      style={{
        color:
          tone === "critical"
            ? "var(--color-critical-ink)"
            : selected
              ? "var(--color-accent-ink)"
              : "var(--color-ink)",
      }}
    >
      {icon ? <span className="shrink-0 opacity-75">{icon}</span> : null}
      <span className="min-w-0 flex-1 truncate">{children}</span>
    </button>
  );
}

export function MenuSeparator() {
  return <div className="my-1 h-px" style={{ backgroundColor: "var(--color-hairline)" }} />;
}

export function MenuLabel({ children }: { children: ReactNode }) {
  return (
    <p className="label px-2.5 pt-2 pb-1.5">
      {children}
    </p>
  );
}

/**
 * A side sheet.
 *
 * Used for detail that would otherwise be a page of its own: a competitor's
 * mention history, one project's full assessment. Keeping the list behind
 * it visible is the point — the reader is comparing, not navigating away.
 */
export function Sheet({
  open,
  onClose,
  title,
  subtitle,
  children,
  footer,
  width = 520,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  width?: number;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    const { overflow } = document.body.style;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end no-print">
      <button
        type="button"
        aria-label="Close"
        onClick={onClose}
        className="animate-fade absolute inset-0 bg-black/35 backdrop-blur-[2px]"
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === "string" ? title : undefined}
        className="animate-rise relative flex h-full w-full flex-col border-l"
        style={{
          maxWidth: width,
          backgroundColor: "var(--color-surface)",
          borderColor: "var(--color-hairline)",
        }}
      >
        <header
          className="flex items-start justify-between gap-3 border-b px-5 py-4"
          style={{ borderColor: "var(--color-hairline)" }}
        >
          <div className="min-w-0">
            <h2 className="text-[15px] leading-snug font-semibold tracking-[-0.01em]">{title}</h2>
            {subtitle ? (
              <p className="mt-0.5 text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
                {subtitle}
              </p>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close panel"
            className="btn-quiet -mr-1.5 -mt-1 p-1.5"
          >
            <IconClose size={16} />
          </button>
        </header>

        <div className="scroll-subtle min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>

        {footer ? (
          <footer
            className="border-t px-5 py-3"
            style={{ borderColor: "var(--color-hairline)" }}
          >
            {footer}
          </footer>
        ) : null}
      </aside>
    </div>
  );
}

/** An expand/collapse that keeps its own state. */
export function Disclosure({
  summary,
  children,
  defaultOpen = false,
}: {
  summary: (open: boolean) => ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="text-left"
      >
        {summary(open)}
      </button>
      {open ? <div className="animate-fade">{children}</div> : null}
    </div>
  );
}
