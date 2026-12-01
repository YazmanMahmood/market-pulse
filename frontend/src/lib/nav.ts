import type { ReactElement } from "react";

import {
  IconAlerts,
  IconBusiness,
  IconCompetitors,
  IconImpact,
  IconMarket,
  IconOverview,
  IconPrices,
  IconProjects,
  IconReports,
  IconSearch,
  IconSettings,
  IconSparkle,
  IconSocial,
  IconTrends,
  type IconProps,
} from "@/components/icons";
import type { Capabilities } from "@/lib/workspace";

export interface NavItem {
  href: string;
  label: string;
  /** Shown in the command palette and as the sidebar tooltip when collapsed. */
  description: string;
  icon: (props: IconProps) => ReactElement;
  group: "intelligence" | "analysis" | "workspace";
  /**
   * Whether this section applies to the signed-in business.
   *
   * A section that does not apply is not deleted — the route still works and
   * explains itself. It moves out of the main list so a software consultancy
   * is not asked to read a cement price every morning.
   */
  applies?: (capabilities: Capabilities) => boolean;
  /** Which unread counter, if any, belongs on this row. */
  badge?: "intelligence" | "social" | "alerts";
  /** Extra paths that should light this row up. */
  matches?: string[];
}

export const NAV: NavItem[] = [
  {
    href: "/dashboard",
    label: "Overview",
    description: "What changed that affects your business",
    icon: IconOverview,
    group: "intelligence",
  },
  {
    href: "/intelligence",
    label: "Market Intelligence",
    description: "News, policy, regulation and market developments",
    icon: IconMarket,
    group: "intelligence",
    badge: "intelligence",
    matches: ["/feed", "/risks", "/opportunities"],
  },
  {
    href: "/social",
    label: "Social Intelligence",
    description: "Public posts, sentiment and emerging topics",
    icon: IconSocial,
    group: "intelligence",
    badge: "social",
    applies: (c) => c.social,
  },
  {
    href: "/competitors",
    label: "Competitors",
    description: "Rivals you track, and what was published about them",
    icon: IconCompetitors,
    group: "intelligence",
  },
  {
    href: "/projects",
    label: "Projects & Opportunities",
    description: "Announced projects, tenders and contracts",
    icon: IconProjects,
    group: "intelligence",
    applies: (c) => c.projects,
  },
  {
    href: "/search",
    label: "Search",
    description: "Every collected story, by what happened, where, when and who reported it",
    icon: IconSearch,
    group: "intelligence",
  },
  {
    href: "/ask",
    label: "Ask the Analyst",
    description: "Questions about your business and market, answered from collected sources",
    icon: IconSparkle,
    group: "analysis",
  },
  {
    href: "/impact",
    label: "Business Impact",
    description: "What collected events are estimated to do to your revenue and costs",
    icon: IconImpact,
    group: "analysis",
  },
  {
    href: "/prices",
    label: "Prices & Costs",
    description: "Input costs and market rates, with every movement kept",
    icon: IconPrices,
    group: "analysis",
    applies: (c) => c.prices,
  },
  {
    href: "/trends",
    label: "Industry Trends",
    description: "Longer-run movement in your industry",
    icon: IconTrends,
    group: "analysis",
    matches: ["/market"],
  },
  {
    href: "/reports",
    label: "Reports",
    description: "Briefings built from collected data",
    icon: IconReports,
    group: "analysis",
  },
  {
    href: "/alerts",
    label: "Alerts",
    description: "High-impact developments, and what you are alerted on",
    icon: IconAlerts,
    group: "analysis",
    badge: "alerts",
  },
  {
    href: "/profile",
    label: "Business Profile",
    description: "What your intelligence is matched against",
    icon: IconBusiness,
    group: "workspace",
  },
  {
    href: "/settings",
    label: "Settings",
    description: "Monitoring, sources, appearance and account",
    icon: IconSettings,
    group: "workspace",
    matches: ["/sources", "/ai"],
  },
];

export const GROUP_LABELS: Record<NavItem["group"], string> = {
  intelligence: "Intelligence",
  analysis: "Analysis",
  workspace: "Workspace",
};

export function isActive(item: NavItem, pathname: string): boolean {
  if (pathname === item.href) return true;
  if (pathname.startsWith(`${item.href}/`)) return true;
  return (item.matches ?? []).some(
    (path) => pathname === path || pathname.startsWith(`${path}/`),
  );
}

export function appliesTo(item: NavItem, capabilities: Capabilities): boolean {
  return item.applies ? item.applies(capabilities) : true;
}
