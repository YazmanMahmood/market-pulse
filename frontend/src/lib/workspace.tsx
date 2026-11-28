"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import {
  ai,
  intelligence,
  prices as pricesApi,
  projects as projectsApi,
  social as socialApi,
  type AIStatus,
  type Business,
  type Dashboard,
  type IntelligenceConfig,
  type PriceOverview,
  type ProjectSummary,
  type SocialStatus,
} from "@/lib/api";

/**
 * The signed-in workspace.
 *
 * Every page used to fetch the business, the AI status and the social
 * status for itself, so navigating between two pages re-requested the same
 * four endpoints. They are loaded once here instead and shared, which is
 * also what lets the navigation adapt: the sidebar can only know that
 * prices are irrelevant to a software consultancy if something has already
 * asked whether any price is being tracked.
 *
 * Everything except `business` is optional. A section that fails to load
 * degrades to "unknown", never to a thrown error — this context sits above
 * every page and must not be able to blank the app.
 */

export interface Capabilities {
  /** Prices are monitored for this business, or configured to be. */
  prices: boolean;
  /** Public project and tender announcements are relevant to this industry. */
  projects: boolean;
  /** At least one social source can be collected, or has been. */
  social: boolean;
  /** The AI monitoring layer is configured and producing findings. */
  monitoring: boolean;
  /** There is at least one numeric series to plot over time. */
  indicators: boolean;
}

export interface WorkspaceValue {
  business: Business;
  dashboard: Dashboard | null;
  aiStatus: AIStatus | null;
  config: IntelligenceConfig | null;
  socialStatus: SocialStatus | null;
  priceOverview: PriceOverview | null;
  projectSummary: ProjectSummary | null;
  capabilities: Capabilities;
  /** Everything the reader has not opened yet, by section. */
  unread: { intelligence: number; social: number; total: number };
  loading: boolean;
  refresh: () => void;
  setBusiness: (next: Business) => void;
}

const WorkspaceContext = createContext<WorkspaceValue | null>(null);

/** One load of the shared endpoints, tagged with the request it answered. */
interface Snapshot {
  key: string;
  dashboard: Dashboard | null;
  aiStatus: AIStatus | null;
  config: IntelligenceConfig | null;
  socialStatus: SocialStatus | null;
  priceOverview: PriceOverview | null;
  projectSummary: ProjectSummary | null;
}

/** Resolves to null instead of throwing, so one dead endpoint is survivable. */
function soft<T>(promise: Promise<T>): Promise<T | null> {
  return promise.catch(() => null);
}

export function WorkspaceProvider({
  business,
  onBusinessChange,
  children,
}: {
  business: Business;
  onBusinessChange?: (next: Business) => void;
  children: React.ReactNode;
}) {
  const [nonce, setNonce] = useState(0);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);

  const key = `${business.id}:${nonce}`;

  useEffect(() => {
    let cancelled = false;

    void Promise.all([
      soft(intelligence.dashboard()),
      soft(ai.status()),
      soft(ai.config()),
      soft(socialApi.status()),
      soft(pricesApi.overview(5)),
      soft(projectsApi.summary()),
    ]).then(([dashboard, aiStatus, config, socialStatus, priceOverview, projectSummary]) => {
      if (cancelled) return;
      setSnapshot({
        key,
        dashboard,
        aiStatus,
        config,
        socialStatus,
        priceOverview,
        projectSummary,
      });
    });

    return () => {
      cancelled = true;
    };
  }, [key]);

  // Loading is derived from "the snapshot on hand does not answer the key
  // this render wants", so a refresh keeps the previous figures on screen
  // instead of blanking every panel in the app.
  const loading = snapshot?.key !== key;
  const dashboard = snapshot?.dashboard ?? null;
  const aiStatus = snapshot?.aiStatus ?? null;
  const config = snapshot?.config ?? null;
  const socialStatus = snapshot?.socialStatus ?? null;
  const priceOverview = snapshot?.priceOverview ?? null;
  const projectSummary = snapshot?.projectSummary ?? null;

  const capabilities = useMemo<Capabilities>(() => {
    // Nothing is known until the first load settles. Assume every section
    // applies until then: moving a row out of the sidebar once is one
    // transition a reader can follow, where starting from "nothing applies"
    // makes the navigation rebuild itself under the cursor on every visit.
    if (snapshot === null) {
      return {
        prices: true,
        projects: true,
        social: true,
        monitoring: true,
        indicators: true,
      };
    }

    const watched = config?.payload;

    // Each capability has to be answerable *for this business*, which rules
    // out most of the obvious signals. Project announcements and the
    // platform availability list are collected once and shared by every
    // tenant, so their mere existence says nothing about this owner.
    //
    // Prices are now scoped server-side to the industry's own categories,
    // so the product count is already this business's own answer — and it
    // is the honest one: a freight company whose industry has no price
    // collectors gets zero, and the section says so instead of showing
    // somebody else's cement.
    const prices = (priceOverview?.summary.products ?? 0) > 0;

    const projects =
      (projectSummary?.assessed ?? 0) > 0 ||
      (watched?.project_categories.length ?? 0) > 0 ||
      (watched?.tender_categories.length ?? 0) > 0;

    const social =
      (socialStatus?.watches_enabled ?? 0) > 0 || (socialStatus?.findings_total ?? 0) > 0;

    const indicators =
      (dashboard?.indicators ?? []).some((indicator) => indicator.is_live) ||
      (watched?.economic_indicators.length ?? 0) > 0;

    return {
      prices,
      projects,
      social,
      monitoring: Boolean(aiStatus?.has_config),
      indicators,
    };
  }, [snapshot, config, priceOverview, projectSummary, socialStatus, dashboard, aiStatus]);

  const unread = useMemo(() => {
    const feed = dashboard?.unread_count ?? 0;
    const findings = aiStatus?.unread_findings ?? 0;
    const social = socialStatus?.unread_findings ?? 0;
    return {
      intelligence: feed + findings,
      social,
      total: feed + findings + social,
    };
  }, [dashboard, aiStatus, socialStatus]);

  const refresh = useCallback(() => setNonce((value) => value + 1), []);

  const setBusiness = useCallback(
    (next: Business) => {
      onBusinessChange?.(next);
      setNonce((value) => value + 1);
    },
    [onBusinessChange],
  );

  const value = useMemo<WorkspaceValue>(
    () => ({
      business,
      dashboard,
      aiStatus,
      config,
      socialStatus,
      priceOverview,
      projectSummary,
      capabilities,
      unread,
      loading,
      refresh,
      setBusiness,
    }),
    [
      business,
      dashboard,
      aiStatus,
      config,
      socialStatus,
      priceOverview,
      projectSummary,
      capabilities,
      unread,
      loading,
      refresh,
      setBusiness,
    ],
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspace(): WorkspaceValue {
  const context = useContext(WorkspaceContext);
  if (!context) throw new Error("useWorkspace must be used inside the AppShell");
  return context;
}

/** Null outside the shell, for components that render on auth pages too. */
export function useOptionalWorkspace(): WorkspaceValue | null {
  return useContext(WorkspaceContext);
}
