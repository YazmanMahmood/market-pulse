"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";

import { FullPageLoader } from "@/components/brand";
import { CommandPalette } from "@/components/shell/command-palette";
import { Sidebar } from "@/components/shell/sidebar";
import { Topbar } from "@/components/shell/topbar";
import {
  ai,
  intelligence,
  prices as pricesApi,
  projects as projectsApi,
  socialReports,
  businesses,
  type Business,
} from "@/lib/api";
import { buildAlerts, useAlertPreferences, useSeenAlerts, type Alert } from "@/lib/alerts";
import { useLocalValue, writeLocal } from "@/lib/local-store";
import { WorkspaceProvider, useWorkspace } from "@/lib/workspace";
import { useAuth } from "@/lib/auth-context";

const COLLAPSE_KEY = "mp.sidebar.collapsed";

/**
 * Signed-in chrome: sidebar, top bar, and the two guards every page needs.
 *
 * The guards live here rather than in each page so that a new page cannot
 * forget them: no session sends the visitor to /login, and a session with
 * no business sends them to /onboarding, because every intelligence
 * endpoint 404s until a business exists.
 *
 * Shared workspace data is loaded once, here, and handed down through
 * context. Before this, four pages each fetched the business, the AI status
 * and the social status on mount, so moving between two of them re-ran the
 * same requests.
 */
export function AppShell({
  title,
  children,
  /** Wide pages (tables, maps) opt out of the reading-width container. */
  wide = false,
}: {
  /** Sets the document title. The visible heading is the page's own
   *  `PageHeader`, so a page can give it actions and tabs. */
  title?: string;
  children: ReactNode;
  wide?: boolean;
}) {
  const { user, loading } = useAuth();
  const router = useRouter();

  const [business, setBusiness] = useState<Business | null>(null);
  const [checked, setChecked] = useState(false);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [user, loading, router]);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    void businesses.mine().then((found) => {
      if (cancelled) return;
      setBusiness(found);
      setChecked(true);
      if (!found) router.replace("/onboarding");
    });
    return () => {
      cancelled = true;
    };
  }, [user, router]);

  useEffect(() => {
    if (title) document.title = `${title} · Market Pulse`;
  }, [title]);

  if (loading || !user || !checked || !business) {
    return <FullPageLoader message="Loading your workspace" />;
  }

  return (
    <WorkspaceProvider business={business} onBusinessChange={setBusiness}>
      <ShellFrame wide={wide}>{children}</ShellFrame>
    </WorkspaceProvider>
  );
}

function ShellFrame({ children, wide }: { children: ReactNode; wide: boolean }) {
  const workspace = useWorkspace();
  const [navOpen, setNavOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [alerts, setAlerts] = useState<Alert[]>([]);

  const { preferences } = useAlertPreferences(workspace.business.id);
  const { seen, markSeen } = useSeenAlerts(workspace.business.id);

  // The collapse preference is a per-device convenience, so it stays in
  // this browser rather than travelling with the account.
  const collapsed = useLocalValue(COLLAPSE_KEY) === "1";
  const toggleCollapsed = useCallback(
    () => writeLocal(COLLAPSE_KEY, collapsed ? "0" : "1"),
    [collapsed],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setSearchOpen(true);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  // Alerts are a view over rows other sections already hold, so they are
  // assembled from the same endpoints rather than from a table of their
  // own. Every leg is optional: a failure anywhere leaves the bell quieter,
  // never the app broken.
  const { capabilities } = workspace;
  useEffect(() => {
    let cancelled = false;
    const soft = <T,>(promise: Promise<T>, fallback: T) => promise.catch(() => fallback);

    void Promise.all([
      soft(ai.findings({ limit: 30 }), { items: [], total: 0, limit: 0, offset: 0 }),
      soft(intelligence.feed({ limit: 30 }), { items: [], total: 0, limit: 0, offset: 0 }),
      capabilities.prices
        ? soft(pricesApi.list({ limit: 60 }), { items: [], total: 0, limit: 0, offset: 0 })
        : Promise.resolve({ items: [], total: 0, limit: 0, offset: 0 }),
      capabilities.projects
        ? soft(projectsApi.list({ limit: 30 }), { items: [], total: 0, limit: 0, offset: 0 })
        : Promise.resolve({ items: [], total: 0, limit: 0, offset: 0 }),
      capabilities.social ? soft(socialReports.events(), []) : Promise.resolve([]),
    ]).then(([findings, feed, priceRows, projectRows, events]) => {
      if (cancelled) return;
      setAlerts(
        buildAlerts(
          {
            findings: findings.items,
            insights: feed.items,
            prices: priceRows.items,
            projects: projectRows.items,
            socialEvents: events,
          },
          preferences,
        ),
      );
    });

    return () => {
      cancelled = true;
    };
  }, [preferences, capabilities]);

  const unseenCount = useMemo(
    () => alerts.filter((alert) => !seen.has(alert.id)).length,
    [alerts, seen],
  );

  const markAlertsSeen = useCallback(() => {
    markSeen(alerts.map((alert) => alert.id));
  }, [alerts, markSeen]);

  return (
    <div className="flex min-h-dvh">
      <Sidebar
        open={navOpen}
        onClose={() => setNavOpen(false)}
        collapsed={collapsed}
        onToggleCollapsed={toggleCollapsed}
        alertCount={unseenCount}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar
          onOpenNav={() => setNavOpen(true)}
          onOpenSearch={() => setSearchOpen(true)}
          alerts={alerts}
          unseenCount={unseenCount}
          onMarkAlertsSeen={markAlertsSeen}
        />

        <main
          className={`print-full mx-auto w-full flex-1 px-4 py-6 sm:px-6 lg:px-8 ${
            wide ? "max-w-[100rem]" : "max-w-[76rem]"
          }`}
        >
          {children}
        </main>
      </div>

      {searchOpen ? <CommandPalette onClose={() => setSearchOpen(false)} /> : null}
    </div>
  );
}

/** Re-exported so pages can read alert state without re-deriving it. */
export { useWorkspace };
