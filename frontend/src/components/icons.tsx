/**
 * The icon set.
 *
 * Hand-drawn on a 24-unit grid, stroked rather than filled, 1.6 units wide
 * so a 16px icon sits at the same optical weight as 13px semibold text
 * beside it. Inline rather than a dependency: the whole set is smaller than
 * the loader an icon package would ship, and every glyph inherits
 * `currentColor`, which is what makes the two themes work without a second
 * set of assets.
 *
 * Every icon is decorative here — each is rendered next to its own label —
 * so they carry `aria-hidden` and the label does the talking.
 */

export interface IconProps {
  size?: number;
  className?: string;
  strokeWidth?: number;
}

function Svg({
  size = 16,
  className,
  strokeWidth = 1.6,
  children,
}: IconProps & { children: React.ReactNode }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`shrink-0 ${className ?? ""}`}
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  );
}

/* --- Navigation --------------------------------------------------------- */

export const IconOverview = (p: IconProps) => (
  <Svg {...p}>
    <rect x="3" y="3" width="7.5" height="8.5" rx="1.6" />
    <rect x="13.5" y="3" width="7.5" height="5" rx="1.6" />
    <rect x="3" y="14.5" width="7.5" height="6.5" rx="1.6" />
    <rect x="13.5" y="11" width="7.5" height="10" rx="1.6" />
  </Svg>
);

export const IconMarket = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M3 12h18M12 3c2.4 2.6 3.6 5.6 3.6 9s-1.2 6.4-3.6 9c-2.4-2.6-3.6-5.6-3.6-9S9.6 5.6 12 3Z" />
  </Svg>
);

export const IconSocial = (p: IconProps) => (
  <Svg {...p}>
    <path d="M20 13.5a2.5 2.5 0 0 1-2.5 2.5H8l-4 3.5V6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5Z" />
    <path d="M8.5 10h7M8.5 13h4" />
  </Svg>
);

export const IconCompetitors = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="8.5" />
    <circle cx="12" cy="12" r="3.2" />
    <path d="M12 1.5v3.4M12 19.1v3.4M1.5 12h3.4M19.1 12h3.4" />
  </Svg>
);

export const IconProjects = (p: IconProps) => (
  <Svg {...p}>
    <path d="M3 8.5 12 4l9 4.5-9 4.5Z" />
    <path d="M3 13.2 12 17.7l9-4.5" />
    <path d="M3 17.6 12 22l9-4.4" />
  </Svg>
);

export const IconPrices = (p: IconProps) => (
  <Svg {...p}>
    <path d="M11.3 3.2 4 4.2 3 11.5l9.3 9.3a1.6 1.6 0 0 0 2.3 0l6.2-6.2a1.6 1.6 0 0 0 0-2.3Z" />
    <circle cx="7.9" cy="8.1" r="1.4" />
  </Svg>
);

export const IconImpact = (p: IconProps) => (
  <Svg {...p}>
    <path d="M4 20V13M9.3 20v-5M14.7 20v-9M20 20V8" />
    <path d="M3.5 8.5 9.3 5l5.4 2.6L21 3.5" />
  </Svg>
);

export const IconTrends = (p: IconProps) => (
  <Svg {...p}>
    <path d="M3 17.5 9 11l4 3.6L21 6.5" />
    <path d="M15.5 6.5H21v5.3" />
  </Svg>
);

export const IconReports = (p: IconProps) => (
  <Svg {...p}>
    <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z" />
    <path d="M14 3v5h5" />
    <path d="M9 13h6M9 16.5h4" />
  </Svg>
);

export const IconAlerts = (p: IconProps) => (
  <Svg {...p}>
    <path d="M18 8.6a6 6 0 1 0-12 0c0 5.1-2 6.9-2 6.9h16s-2-1.8-2-6.9Z" />
    <path d="M13.7 19a2 2 0 0 1-3.4 0" />
  </Svg>
);

export const IconBusiness = (p: IconProps) => (
  <Svg {...p}>
    <path d="M3.5 21h17" />
    <path d="M5.5 21V5.2a1.2 1.2 0 0 1 .8-1.1l7-2.1a1.2 1.2 0 0 1 1.6 1.1V21" />
    <path d="M14.9 21V9h3.4a1.2 1.2 0 0 1 1.2 1.2V21" />
    <path d="M8.8 7.5h2.6M8.8 11h2.6M8.8 14.5h2.6" />
  </Svg>
);

export const IconSettings = (p: IconProps) => (
  <Svg {...p}>
    <path d="M4 7h10M18 7h2M4 17h2M10 17h10" />
    <circle cx="16" cy="7" r="2.2" />
    <circle cx="8" cy="17" r="2.2" />
  </Svg>
);

/* --- Chrome ------------------------------------------------------------- */

export const IconSearch = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="10.8" cy="10.8" r="6.8" />
    <path d="m20 20-4.4-4.4" />
  </Svg>
);

export const IconMenu = (p: IconProps) => (
  <Svg {...p}>
    <path d="M4 7h16M4 12h16M4 17h16" />
  </Svg>
);

export const IconClose = (p: IconProps) => (
  <Svg {...p}>
    <path d="M6 6l12 12M18 6 6 18" />
  </Svg>
);

export const IconChevronDown = (p: IconProps) => (
  <Svg {...p}>
    <path d="m5.5 9 6.5 6.5L18.5 9" />
  </Svg>
);

export const IconChevronRight = (p: IconProps) => (
  <Svg {...p}>
    <path d="m9 5.5 6.5 6.5L9 18.5" />
  </Svg>
);

export const IconChevronLeft = (p: IconProps) => (
  <Svg {...p}>
    <path d="M15 5.5 8.5 12 15 18.5" />
  </Svg>
);

export const IconSun = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="4.2" />
    <path d="M12 2v2.4M12 19.6V22M22 12h-2.4M4.4 12H2M19.1 4.9l-1.7 1.7M6.6 17.4l-1.7 1.7M19.1 19.1l-1.7-1.7M6.6 6.6 4.9 4.9" />
  </Svg>
);

export const IconMoon = (p: IconProps) => (
  <Svg {...p}>
    <path d="M20 14.2A8.4 8.4 0 0 1 9.8 4 8.4 8.4 0 1 0 20 14.2Z" />
  </Svg>
);

export const IconMonitor = (p: IconProps) => (
  <Svg {...p}>
    <rect x="2.8" y="4" width="18.4" height="12.5" rx="2" />
    <path d="M8.5 20.5h7M12 16.5v4" />
  </Svg>
);

export const IconUser = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="12" cy="8.2" r="3.9" />
    <path d="M4.5 20.2a7.6 7.6 0 0 1 15 0" />
  </Svg>
);

export const IconLogout = (p: IconProps) => (
  <Svg {...p}>
    <path d="M14.5 4h3A2.5 2.5 0 0 1 20 6.5v11a2.5 2.5 0 0 1-2.5 2.5h-3" />
    <path d="M10 16.5 14.5 12 10 7.5M14 12H3.5" />
  </Svg>
);

export const IconCheck = (p: IconProps) => (
  <Svg {...p}>
    <path d="m4.5 12.5 5 5L19.5 6.5" />
  </Svg>
);

export const IconPlus = (p: IconProps) => (
  <Svg {...p}>
    <path d="M12 5v14M5 12h14" />
  </Svg>
);

export const IconFilter = (p: IconProps) => (
  <Svg {...p}>
    <path d="M3.5 5.5h17l-6.6 7.6v6l-3.8 2v-8Z" />
  </Svg>
);

export const IconRefresh = (p: IconProps) => (
  <Svg {...p}>
    <path d="M20 12a8 8 0 1 1-2.5-5.8" />
    <path d="M20.5 4v4.5H16" />
  </Svg>
);

export const IconDownload = (p: IconProps) => (
  <Svg {...p}>
    <path d="M12 3.5v11M7.6 10.2 12 14.6l4.4-4.4" />
    <path d="M4 17v2.5A1.5 1.5 0 0 0 5.5 21h13a1.5 1.5 0 0 0 1.5-1.5V17" />
  </Svg>
);

export const IconPrint = (p: IconProps) => (
  <Svg {...p}>
    <path d="M7 9V3.5h10V9" />
    <rect x="3.5" y="9" width="17" height="7.5" rx="1.8" />
    <path d="M7 14h10v6.5H7Z" />
  </Svg>
);

export const IconExternal = (p: IconProps) => (
  <Svg {...p}>
    <path d="M14 4h6v6" />
    <path d="M20 4 10.5 13.5" />
    <path d="M18 14.5v4a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6h4" />
  </Svg>
);

export const IconArrowUp = (p: IconProps) => (
  <Svg {...p}>
    <path d="M12 19.5v-15M6 10.5 12 4.5l6 6" />
  </Svg>
);

export const IconArrowDown = (p: IconProps) => (
  <Svg {...p}>
    <path d="M12 4.5v15M6 13.5l6 6 6-6" />
  </Svg>
);

export const IconMinus = (p: IconProps) => (
  <Svg {...p}>
    <path d="M5 12h14" />
  </Svg>
);

export const IconInfo = (p: IconProps) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 11v5.5" />
    <path d="M12 7.6h.01" strokeWidth="2.2" />
  </Svg>
);

export const IconWarning = (p: IconProps) => (
  <Svg {...p}>
    <path d="M10.7 3.9 2.6 17.9A1.5 1.5 0 0 0 3.9 20.2h16.2a1.5 1.5 0 0 0 1.3-2.3L13.3 3.9a1.5 1.5 0 0 0-2.6 0Z" />
    <path d="M12 9.5v4" />
    <path d="M12 16.8h.01" strokeWidth="2.2" />
  </Svg>
);

export const IconSparkle = (p: IconProps) => (
  <Svg {...p}>
    <path d="M12 3.2 13.9 9l5.8 1.9-5.8 1.9L12 18.6l-1.9-5.8L4.3 10.9 10.1 9Z" />
    <path d="M18.8 3v3M20.3 4.5h-3" />
  </Svg>
);

export const IconMapPin = (p: IconProps) => (
  <Svg {...p}>
    <path d="M19 10.3c0 5.3-7 11.2-7 11.2s-7-5.9-7-11.2a7 7 0 0 1 14 0Z" />
    <circle cx="12" cy="10.1" r="2.6" />
  </Svg>
);

export const IconCalendar = (p: IconProps) => (
  <Svg {...p}>
    <rect x="3.5" y="5" width="17" height="16" rx="2" />
    <path d="M3.5 10h17M8 3v4M16 3v4" />
  </Svg>
);

export const IconEyeOff = (p: IconProps) => (
  <Svg {...p}>
    <path d="M9.9 5.2A9.6 9.6 0 0 1 12 5c6 0 9.5 7 9.5 7a17 17 0 0 1-3 4" />
    <path d="M6.3 7.3A17.2 17.2 0 0 0 2.5 12s3.5 7 9.5 7a9.4 9.4 0 0 0 4.6-1.2" />
    <path d="M10.2 10.3a2.5 2.5 0 0 0 3.4 3.5M3.5 3.5l17 17" />
  </Svg>
);

export const IconPanel = (p: IconProps) => (
  <Svg {...p}>
    <rect x="3" y="4.5" width="18" height="15" rx="2" />
    <path d="M9.5 4.5v15" />
  </Svg>
);

export const IconDot = ({ size = 8, className }: IconProps) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 8 8"
    className={`shrink-0 ${className ?? ""}`}
    aria-hidden="true"
    focusable="false"
  >
    <circle cx="4" cy="4" r="4" fill="currentColor" />
  </svg>
);

export const IconSpinner = ({ size = 16, className }: IconProps) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    className={`shrink-0 animate-spin ${className ?? ""}`}
    aria-hidden="true"
    focusable="false"
  >
    <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="2.4" opacity="0.2" />
    <path
      d="M21 12a9 9 0 0 0-9-9"
      stroke="currentColor"
      strokeWidth="2.4"
      strokeLinecap="round"
    />
  </svg>
);
