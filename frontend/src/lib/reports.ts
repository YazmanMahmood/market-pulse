/**
 * Report definitions.
 *
 * A report here is a rendering of rows the platform already holds over a
 * stated period — not a new analysis and not a second opinion. That is why
 * each one carries its period, its source sections and a count of what it
 * drew on: a reader has to be able to tell a quiet week from a week the
 * collector was down, and a report that hides the difference is worse than
 * no report.
 *
 * Export is the browser's own print-to-PDF. The app ships no PDF engine and
 * adding one to render what the page can already print would be weight for
 * nothing; the print stylesheet in `globals.css` is what makes the output
 * look like a document rather than a screenshot.
 */

import type { Capabilities } from "@/lib/workspace";

export type ReportKind =
  | "weekly"
  | "market"
  | "competitor"
  | "industry"
  | "social"
  | "projects"
  | "prices";

export interface ReportSpec {
  kind: ReportKind;
  title: string;
  description: string;
  /** Period covered, in days. */
  windowDays: number;
  cadence: string;
  /** Which sections of the product it draws on, named for the reader. */
  draws: string[];
  applies?: (capabilities: Capabilities) => boolean;
}

export const REPORTS: ReportSpec[] = [
  {
    kind: "weekly",
    title: "Weekly business intelligence",
    description:
      "Everything that crossed your desk this week: high-impact findings, new matched coverage, price moves and project announcements, with what each means for you.",
    windowDays: 7,
    cadence: "Weekly",
    draws: ["Agent findings", "Matched coverage", "Prices", "Projects", "Alerts"],
  },
  {
    kind: "market",
    title: "Monthly market report",
    description:
      "A month of matched coverage and measured indicators, with the balance of what was published and where each series stands.",
    windowDays: 30,
    cadence: "Monthly",
    draws: ["Matched coverage", "Market indicators"],
  },
  {
    kind: "competitor",
    title: "Competitor report",
    description:
      "Each competitor you track, how often they appeared in collected coverage, and the developments reported about them.",
    windowDays: 90,
    cadence: "On demand",
    draws: ["Competitors", "Social reports"],
  },
  {
    kind: "industry",
    title: "Industry report",
    description:
      "The standing picture: which indicators are live, what the coverage has been about, and what the platform has been told to watch on your behalf.",
    windowDays: 90,
    cadence: "Quarterly",
    draws: ["Market indicators", "Matched coverage", "Monitoring configuration"],
  },
  {
    kind: "social",
    title: "Social intelligence report",
    description:
      "What was said publicly about your market, how it read, and an account of which platforms could not be collected at all.",
    windowDays: 30,
    cadence: "Monthly",
    draws: ["Social feed", "Social reports", "Platform availability"],
    applies: (capabilities) => capabilities.social,
  },
  {
    kind: "projects",
    title: "Project opportunities report",
    description:
      "Announced projects and tenders assessed as relevant, with the opportunities, risks and recommended actions attached to each.",
    windowDays: 90,
    cadence: "On demand",
    draws: ["Projects", "Impact assessments"],
    applies: (capabilities) => capabilities.projects,
  },
  {
    kind: "prices",
    title: "Price movement report",
    description:
      "Every tracked product with a movement in the period, against the previous stored reading, with its source and the kind of price it is.",
    windowDays: 30,
    cadence: "Monthly",
    draws: ["Prices"],
    applies: (capabilities) => capabilities.prices,
  },
];

export function reportByKind(kind: string | null): ReportSpec | null {
  return REPORTS.find((report) => report.kind === kind) ?? null;
}

export function periodLabel(windowDays: number, now = new Date()): string {
  const start = new Date(now.getTime() - windowDays * 86_400_000);
  const format = (date: Date) =>
    date.toLocaleDateString("en-PK", { day: "numeric", month: "short", year: "numeric" });
  return `${format(start)} – ${format(now)}`;
}

/** True when a dated row falls inside the report's window. */
export function inWindow(value: string | null | undefined, windowDays: number): boolean {
  if (!value) return false;
  const time = new Date(value).getTime();
  if (Number.isNaN(time)) return false;
  return time >= Date.now() - windowDays * 86_400_000;
}
