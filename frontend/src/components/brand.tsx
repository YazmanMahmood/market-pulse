/** A single pulse stroke in a square. Doubles as the loading indicator. */
export function Logo({ size = 24 }: { size?: number }) {
  return (
    <svg
      viewBox="0 0 32 32"
      width={size}
      height={size}
      role="img"
      aria-label="Market Pulse"
      className="shrink-0"
    >
      <rect x="1" y="1" width="30" height="30" rx="8" fill="var(--color-accent)" />
      <path
        d="M6.5 19h3.6l2.3-6.6 3 9.6 2.8-12.4 2.2 9.4h5.1"
        fill="none"
        stroke="#fff"
        strokeWidth="2.1"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function Wordmark({ size = 24 }: { size?: number }) {
  return (
    <span className="flex items-center gap-2.5">
      <Logo size={size} />
      <span className="text-[15px] font-bold tracking-[-0.025em]">Market Pulse</span>
    </span>
  );
}

export function FullPageLoader({ message = "Loading" }: { message?: string }) {
  return (
    <main
      className="grid min-h-dvh place-items-center"
      style={{ backgroundColor: "var(--color-canvas)" }}
    >
      <div className="flex flex-col items-center gap-3">
        <span className="animate-pulse">
          <Logo size={32} />
        </span>
        <p className="text-[13px]" style={{ color: "var(--color-ink-muted)" }}>
          {message}
        </p>
      </div>
    </main>
  );
}
