"use client";

import { useCallback, useMemo } from "react";

import { AppShell } from "@/components/app-shell";
import {
  AttentionWidget,
  CategoryMixWidget,
  CompetitorsWidget,
  CoverageRow,
  FindingsWidget,
  IndicatorsWidget,
  PricesWidget,
  ProjectsWidget,
  ProvenanceNote,
  RelevantNowWidget,
  SocialWidget,
  WatchlistWidget,
} from "@/components/dashboard/widgets";
import { IconCheck, IconSettings } from "@/components/icons";
import {
  ErrorState,
  Menu,
  MenuItem,
  MenuLabel,
  MenuSeparator,
  PageHeader,
  SkeletonCards,
  SkeletonStats,
} from "@/components/ui";
import {
  ai,
  intelligence,
  prices as pricesApi,
  projects as projectsApi,
  social as socialApi,
  socialReports,
  type CompetitorActivity,
  type Finding,
  type ProjectWithImpact,
  type SocialFinding,
} from "@/lib/api";
import { buildAlerts, useAlertPreferences } from "@/lib/alerts";
import { useLocalValue, writeLocal } from "@/lib/local-store";
import { humanise, relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * The executive dashboard.
 *
 * Ordered by what a reader has to decide, not by what the product has to
 * show: what needs a decision today, what the agent concluded, then the
 * standing picture of market, costs, projects and rivals. Anything with no
 * data behind it is not rendered as an empty card — the section simply is
 * not there, and the coverage row at the top is what tells a reader whether
 * that means "quiet" or "not monitored".
 *
 * Which panels appear is the reader's choice, kept per business in this
 * browser. The default layout is derived from the business's capabilities
 * rather than being the same eleven cards for everyone.
 */

const WIDGETS = [
  { key: "attention", label: "Needs attention" },
  { key: "findings", label: "Written for your business" },
  { key: "relevant", label: "Most relevant now" },
  { key: "social", label: "Social intelligence" },
  { key: "projects", label: "Projects and tenders" },
  { key: "prices", label: "Input costs" },
  { key: "indicators", label: "Market indicators" },
  { key: "competitors", label: "Competitor activity" },
  { key: "mix", label: "What has matched you" },
  { key: "watchlist", label: "What is being watched" },
] as const;

type WidgetKey = (typeof WIDGETS)[number]["key"];

const LAYOUT_KEY = "mp.dashboard.hidden.";

function useHiddenWidgets(businessId: string) {
  const key = `${LAYOUT_KEY}${businessId}`;
  const raw = useLocalValue(key);

  const hidden = useMemo(() => {
    if (!raw) return new Set<WidgetKey>();
    try {
      return new Set(JSON.parse(raw) as WidgetKey[]);
    } catch {
      return new Set<WidgetKey>();
    }
  }, [raw]);

  const toggle = useCallback(
    (widget: WidgetKey) => {
      const next = new Set(hidden);
      if (next.has(widget)) next.delete(widget);
      else next.add(widget);
      writeLocal(key, JSON.stringify([...next]));
    },
    [key, hidden],
  );

  const reset = useCallback(() => writeLocal(key, null), [key]);

  return { hidden, toggle, reset };
}

export default function DashboardPage() {
  return (
    <AppShell title="Overview">
      <DashboardBody />
    </AppShell>
  );
}

function DashboardBody() {
  const workspace = useWorkspace();
  const {
    business,
    dashboard,
    aiStatus,
    config,
    socialStatus,
    priceOverview,
    projectSummary,
    capabilities,
    loading,
  } = workspace;

  const { hidden, toggle, reset } = useHiddenWidgets(business.id);
  const { preferences } = useAlertPreferences(business.id);

  // Section data, each fetched independently so one failure leaves the rest
  // of the page intact. The shared summaries already live in the workspace.
  const findings = useAsync<Finding[]>(
    () => ai.findings({ limit: 3 }).then((page) => page.items),
    [business.id],
    { enabled: capabilities.monitoring },
  );

  const topProjects = useAsync<ProjectWithImpact[]>(
    () => projectsApi.list({ limit: 4 }).then((page) => page.items),
    [business.id],
    { enabled: capabilities.projects },
  );

  const socialFindings = useAsync<SocialFinding[]>(
    () => socialApi.feed({ limit: 2 }).then((feed) => feed.items),
    [business.id],
    { enabled: capabilities.social },
  );

  const rivals = useAsync<CompetitorActivity[]>(
    () => socialReports.competitorActivity(),
    [business.id],
    { enabled: capabilities.social },
  );

  // Alerts are rebuilt here from the same rows the sections show, so the
  // "needs attention" panel can never name something the page does not.
  const alertFeed = useAsync(
    () =>
      Promise.all([
        ai.findings({ limit: 25 }).catch(() => ({ items: [], total: 0, limit: 0, offset: 0 })),
        intelligence
          .feed({ limit: 25 })
          .catch(() => ({ items: [], total: 0, limit: 0, offset: 0 })),
        capabilities.prices
          ? pricesApi.list({ limit: 50 }).catch(() => ({ items: [], total: 0, limit: 0, offset: 0 }))
          : Promise.resolve({ items: [], total: 0, limit: 0, offset: 0 }),
        capabilities.projects
          ? projectsApi
              .list({ limit: 25 })
              .catch(() => ({ items: [], total: 0, limit: 0, offset: 0 }))
          : Promise.resolve({ items: [], total: 0, limit: 0, offset: 0 }),
        capabilities.social ? socialReports.events().catch(() => []) : Promise.resolve([]),
      ]),
    [business.id, capabilities.prices, capabilities.projects, capabilities.social],
  );

  const alerts = useMemo(() => {
    if (!alertFeed.data) return [];
    const [findingPage, feedPage, pricePage, projectPage, events] = alertFeed.data;
    return buildAlerts(
      {
        findings: findingPage.items,
        insights: feedPage.items,
        prices: pricePage.items,
        projects: projectPage.items,
        socialEvents: events,
      },
      preferences,
    );
  }, [alertFeed.data, preferences]);

  const visible = (key: WidgetKey) => !hidden.has(key);

  if (loading && !dashboard) {
    return (
      <>
        <PageHeader title="Overview" description="Loading your workspace" />
        <SkeletonStats />
        <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
          <SkeletonCards count={2} />
          <SkeletonCards count={2} lines={2} />
        </div>
      </>
    );
  }

  if (!dashboard) {
    return (
      <>
        <PageHeader title="Overview" />
        <ErrorState
          title="The overview could not be loaded"
          message="The dashboard endpoint did not respond. Other sections may still work."
          onRetry={workspace.refresh}
        />
      </>
    );
  }

  return (
    <>
      <PageHeader
        title={`Good to know, ${business.name}`}
        description={
          <>
            {humanise(business.category_key)} in {humanise(business.city_key)} ·{" "}
            {dashboard.last_collection_at
              ? `last collection ${relativeTime(dashboard.last_collection_at)}`
              : "no collection has run yet"}
          </>
        }
        actions={
          <Menu
            label="Customise dashboard"
            width={260}
            trigger={({ toggle: open }) => (
              <button type="button" onClick={open} className="btn-ghost btn-sm">
                <IconSettings size={14} />
                Customise
              </button>
            )}
          >
            {() => (
              <>
                <MenuLabel>Panels on this dashboard</MenuLabel>
                {WIDGETS.map((widget) => (
                  <MenuItem
                    key={widget.key}
                    onClick={() => toggle(widget.key)}
                    selected={visible(widget.key)}
                  >
                    <span className="flex w-full items-center gap-2">
                      <span className="min-w-0 flex-1 truncate">{widget.label}</span>
                      {visible(widget.key) ? <IconCheck size={13} /> : null}
                    </span>
                  </MenuItem>
                ))}
                <MenuSeparator />
                <MenuItem onClick={reset}>Show everything</MenuItem>
              </>
            )}
          </Menu>
        }
      />

      <CoverageRow dashboard={dashboard} alertCount={alerts.length} />

      <div className="mt-5 grid items-start gap-5 lg:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
        {/* --- Decisions first ------------------------------------------- */}
        <div className="min-w-0 space-y-5">
          {visible("attention") ? <AttentionWidget alerts={alerts} /> : null}

          {visible("findings") && capabilities.monitoring ? (
            <FindingsWidget
              findings={findings.data ?? []}
              total={aiStatus?.findings_total ?? 0}
              lastRunNote={aiStatus?.last_run_note ?? null}
            />
          ) : null}

          {visible("relevant") ? (
            <RelevantNowWidget
              items={dashboard.top_items.slice(0, 4)}
              articlesCollected={dashboard.articles_collected}
            />
          ) : null}

          {visible("social") && capabilities.social && socialStatus ? (
            <SocialWidget status={socialStatus} findings={socialFindings.data ?? []} />
          ) : null}
        </div>

        {/* --- Standing picture ------------------------------------------ */}
        <div className="min-w-0 space-y-5">
          {visible("projects") &&
          capabilities.projects &&
          projectSummary &&
          projectSummary.total > 0 ? (
            <ProjectsWidget summary={projectSummary} top={(topProjects.data ?? []).slice(0, 3)} />
          ) : null}

          {visible("prices") &&
          capabilities.prices &&
          priceOverview &&
          priceOverview.summary.products > 0 ? (
            <PricesWidget overview={priceOverview} />
          ) : null}

          {visible("indicators") ? <IndicatorsWidget indicators={dashboard.indicators} /> : null}

          {visible("competitors") && capabilities.social ? (
            <CompetitorsWidget activity={rivals.data ?? []} />
          ) : null}

          {visible("mix") ? <CategoryMixWidget dashboard={dashboard} /> : null}

          {visible("watchlist") && config ? (
            <WatchlistWidget
              terms={config.payload.search_terms}
              frequencyHours={config.monitoring_frequency_hours}
              summary={config.payload.summary}
            />
          ) : null}
        </div>
      </div>

      <ProvenanceNote dashboard={dashboard} />
    </>
  );
}
