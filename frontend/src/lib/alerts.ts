"use client";

import { useCallback, useMemo } from "react";

import type {
  Finding,
  FeedItem,
  ImpactLevel,
  PriceRow,
  ProjectWithImpact,
  SocialEvent,
} from "@/lib/api";
import { formatDayMonth, hostOf, percent } from "@/lib/format";
import { useLocalValue, writeLocal } from "@/lib/local-store";

/**
 * Alerts.
 *
 * There is no alerts table behind this. An alert here is a view over rows
 * the platform already collected and already showed a reader somewhere
 * else: a finding the analyser marked critical, a price that moved more
 * than the reader's threshold, a project assessed as a threat. Nothing is
 * generated, and nothing appears as an alert that is not also visible on
 * the page it came from.
 *
 * That is a deliberate limit, not an oversight: an alert that cannot be
 * traced to a stored observation is a notification about nothing. The
 * thresholds below are the reader's, stored in their browser, and the
 * section says so rather than implying a server-side subscription.
 */

export type AlertKind =
  | "price"
  | "competitor"
  | "project"
  | "regulatory"
  | "threat"
  | "opportunity"
  | "social";

export type AlertSeverity = "critical" | "high" | "medium";

export interface Alert {
  id: string;
  kind: AlertKind;
  severity: AlertSeverity;
  title: string;
  detail: string;
  /** When the underlying thing happened, not when this view was built. */
  at: string | null;
  href: string;
  source: { name: string; url: string | null } | null;
}

export const ALERT_KIND_LABEL: Record<AlertKind, string> = {
  price: "Price movement",
  competitor: "Competitor",
  project: "New project",
  regulatory: "Regulatory change",
  threat: "Market threat",
  opportunity: "Opportunity",
  social: "Social activity",
};

const SEVERITY_RANK: Record<AlertSeverity, number> = { critical: 0, high: 1, medium: 2 };

function severityOf(level: ImpactLevel): AlertSeverity | null {
  if (level === "critical") return "critical";
  if (level === "high") return "high";
  if (level === "medium") return "medium";
  return null;
}

/* --- Preferences -------------------------------------------------------- */

export interface AlertPreferences {
  kinds: Record<AlertKind, boolean>;
  /** Alerts below this are not surfaced. */
  minSeverity: AlertSeverity;
  /** Percentage move that makes a price worth an alert. */
  priceThreshold: number;
  /** Nothing older than this is surfaced as an alert. */
  windowDays: number;
}

/** A partial update. `kinds` may name a single category rather than all of them. */
export interface AlertPreferencesPatch {
  kinds?: Partial<Record<AlertKind, boolean>>;
  minSeverity?: AlertSeverity;
  priceThreshold?: number;
  windowDays?: number;
}

export const DEFAULT_PREFERENCES: AlertPreferences = {
  kinds: {
    price: true,
    competitor: true,
    project: true,
    regulatory: true,
    threat: true,
    opportunity: true,
    social: true,
  },
  minSeverity: "medium",
  priceThreshold: 5,
  windowDays: 30,
};

const STORAGE_PREFIX = "mp.alerts.";

/**
 * Preferences live in this browser.
 *
 * There is no endpoint to store them against, and inventing a server-side
 * subscription the backend does not honour would be worse than saying so.
 * The settings panel states it plainly.
 */
export function useAlertPreferences(businessId: string) {
  const key = `${STORAGE_PREFIX}${businessId}`;
  const raw = useLocalValue(key);

  const preferences = useMemo<AlertPreferences>(() => {
    if (!raw) return DEFAULT_PREFERENCES;
    try {
      const parsed = JSON.parse(raw) as Partial<AlertPreferences>;
      return {
        ...DEFAULT_PREFERENCES,
        ...parsed,
        kinds: { ...DEFAULT_PREFERENCES.kinds, ...(parsed.kinds ?? {}) },
      };
    } catch {
      // A corrupt store falls back to the defaults rather than taking the
      // page down with it.
      return DEFAULT_PREFERENCES;
    }
  }, [raw]);

  const update = useCallback(
    (next: AlertPreferencesPatch) => {
      const merged: AlertPreferences = {
        ...preferences,
        ...next,
        kinds: { ...preferences.kinds, ...(next.kinds ?? {}) },
      };
      writeLocal(key, JSON.stringify(merged));
    },
    [key, preferences],
  );

  const reset = useCallback(() => writeLocal(key, null), [key]);

  return { preferences, update, reset };
}

/* --- Derivation --------------------------------------------------------- */

export interface AlertSources {
  findings?: Finding[];
  insights?: FeedItem[];
  prices?: PriceRow[];
  projects?: ProjectWithImpact[];
  socialEvents?: SocialEvent[];
}

export function buildAlerts(sources: AlertSources, preferences: AlertPreferences): Alert[] {
  const alerts: Alert[] = [];

  for (const finding of sources.findings ?? []) {
    const severity = severityOf(finding.interpretation.impact_level);
    if (!severity) continue;
    const kind: AlertKind =
      finding.interpretation.stance === "opportunity" ? "opportunity" : "threat";
    alerts.push({
      id: `finding:${finding.id}`,
      kind,
      severity,
      title: finding.facts.what_happened,
      detail: finding.interpretation.why_it_matters,
      at: finding.facts.happened_on ?? finding.created_at,
      href: "/intelligence?tab=findings",
      source: { name: finding.facts.source_name, url: finding.facts.source_url },
    });
  }

  for (const item of sources.insights ?? []) {
    const { insight } = item;
    const severity = severityOf(insight.impact_level);
    if (!severity) continue;

    const kind: AlertKind =
      insight.category === "regulatory_update"
        ? "regulatory"
        : insight.category === "competitor_update"
          ? "competitor"
          : insight.category === "opportunity"
            ? "opportunity"
            : "threat";

    alerts.push({
      id: `insight:${insight.id}`,
      kind,
      severity,
      title: insight.title,
      detail: insight.why_it_matters ?? insight.summary,
      at: insight.published_at ?? insight.created_at,
      href: "/intelligence",
      source: { name: insight.source_name, url: insight.source_url },
    });
  }

  for (const row of sources.prices ?? []) {
    const change = row.latest.percent_change;
    if (change === null || Math.abs(change) < preferences.priceThreshold) continue;

    const magnitude = Math.abs(change);
    const severity: AlertSeverity =
      magnitude >= preferences.priceThreshold * 3
        ? "critical"
        : magnitude >= preferences.priceThreshold * 1.8
          ? "high"
          : "medium";

    alerts.push({
      id: `price:${row.product.id}:${row.latest.id}`,
      kind: "price",
      severity,
      title: `${row.product.name} ${change > 0 ? "up" : "down"} ${percent(Math.abs(change))}`,
      detail:
        `${row.product.name}${row.product.brand ? ` (${row.product.brand})` : ""} in ` +
        `${row.product.city} moved to ${row.latest.price.toLocaleString("en-PK")} ` +
        `${row.latest.currency} per ${row.product.unit}` +
        (row.latest.previous_price !== null
          ? `, from ${row.latest.previous_price.toLocaleString("en-PK")} on ${formatDayMonth(
              row.latest.previous_observed_at,
            )}.`
          : "."),
      at: row.latest.collected_at,
      href: "/prices",
      source: { name: row.latest.source_name, url: row.latest.source_url },
    });
  }

  for (const entry of sources.projects ?? []) {
    if (!entry.impact) continue;
    const severity = severityOf(entry.impact.impact_level);
    if (!severity) continue;
    if (entry.impact.impact === "neutral") continue;

    alerts.push({
      id: `project:${entry.project.id}`,
      kind: entry.impact.impact === "positive" ? "project" : "threat",
      severity,
      title: entry.project.title,
      detail: entry.impact.reasoning,
      at: entry.project.announced_on ?? entry.project.created_at,
      href: "/projects",
      source: { name: entry.project.source_name, url: entry.project.source_url },
    });
  }

  for (const event of sources.socialEvents ?? []) {
    const severity = severityOf(event.impact_level);
    if (!severity) continue;

    alerts.push({
      id: `social:${event.id}`,
      kind: event.competitor_id ? "competitor" : "social",
      severity,
      title: event.title,
      detail: event.summary,
      at: event.last_seen,
      href: "/social",
      source: null,
    });
  }

  const cutoff = Date.now() - preferences.windowDays * 86_400_000;
  const floor = SEVERITY_RANK[preferences.minSeverity];

  return alerts
    .filter((alert) => preferences.kinds[alert.kind])
    .filter((alert) => SEVERITY_RANK[alert.severity] <= floor)
    .filter((alert) => {
      if (!alert.at) return true;
      const time = new Date(alert.at).getTime();
      return Number.isNaN(time) ? true : time >= cutoff;
    })
    .sort((a, b) => {
      const bySeverity = SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity];
      if (bySeverity !== 0) return bySeverity;
      const aTime = a.at ? new Date(a.at).getTime() : 0;
      const bTime = b.at ? new Date(b.at).getTime() : 0;
      return bTime - aTime;
    });
}

export function alertSourceLabel(alert: Alert): string | null {
  if (!alert.source) return null;
  return alert.source.url ? hostOf(alert.source.url) : alert.source.name;
}

/* --- Read state --------------------------------------------------------- */

/**
 * Which alerts the reader has already seen, by id.
 *
 * Also browser-local. Dismissing the underlying finding is the durable
 * action and goes to the server; this only stops the bell counting
 * something twice.
 */
export function useSeenAlerts(businessId: string) {
  const key = `${STORAGE_PREFIX}seen.${businessId}`;
  const raw = useLocalValue(key);

  const seen = useMemo(() => {
    if (!raw) return new Set<string>();
    try {
      return new Set(JSON.parse(raw) as string[]);
    } catch {
      return new Set<string>();
    }
  }, [raw]);

  const markSeen = useCallback(
    (ids: string[]) => {
      // Nothing to write is nothing to write: an unconditional save here
      // would notify every subscriber on each render pass.
      if (ids.every((id) => seen.has(id))) return;
      const next = new Set(seen);
      for (const id of ids) next.add(id);
      // Capped so a long-lived workspace does not grow this unbounded.
      writeLocal(key, JSON.stringify([...next].slice(-500)));
    },
    [key, seen],
  );

  return { seen, markSeen };
}
