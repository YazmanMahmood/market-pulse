"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { FindingList } from "@/components/findings";
import { CATEGORY_LABELS, EmptyState, FeedList } from "@/components/intelligence";
import { IconFilter, IconRefresh, IconSparkle } from "@/components/icons";
import {
  Badge,
  Banner,
  Chip,
  FilterBar,
  Note,
  Pagination,
  PageHeader,
  SearchInput,
  Segmented,
  SelectField,
  SkeletonCards,
  StateView,
  type Option,
} from "@/components/ui";
import {
  ai,
  intelligence,
  type Finding,
  type ImpactLevel,
  type InsightCategory,
} from "@/lib/api";
import { countOf, daysAgo, humanise } from "@/lib/format";
import { useAsync, useDebounced } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * Market Intelligence: the central feed.
 *
 * Two kinds of thing arrive here and they are kept on separate tabs rather
 * than interleaved. The feed is rule-matched: a collected story that names
 * this business's industry, inputs or regions, with the reasons it matched
 * attached. A finding is agent-written: a development the model went
 * looking for and then interpreted. Mixing them would make the second look
 * as cheap as the first, and the first as speculative as the second.
 *
 * Only `category` is a server filter — the endpoint has no others — so the
 * page loads a working set of the most relevant hundred and narrows it in
 * the browser. The toolbar says which it is doing, because a filtered count
 * that silently excludes unloaded rows is a lie a reader cannot see.
 */

const WORKING_SET = 100;
const PAGE_SIZE = 20;

const CATEGORY_OPTIONS: Option[] = [
  { value: "", label: "All categories" },
  ...(Object.keys(CATEGORY_LABELS) as InsightCategory[]).map((key) => ({
    value: key,
    label: CATEGORY_LABELS[key],
  })),
];

const IMPACT_OPTIONS: Option[] = [
  { value: "", label: "Any impact" },
  { value: "critical", label: "Critical only" },
  { value: "high", label: "High and above" },
  { value: "medium", label: "Medium and above" },
];

const IMPACT_RANK: Record<ImpactLevel, number> = { critical: 3, high: 2, medium: 1, low: 0 };

const DATE_OPTIONS: Option[] = [
  { value: "", label: "Any date" },
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
];

const RELEVANCE_OPTIONS: Option[] = [
  { value: "", label: "Any relevance" },
  { value: "0.4", label: "40% and above" },
  { value: "0.6", label: "60% and above" },
  { value: "0.8", label: "80% and above" },
];

const STANCE_FILTERS = [
  { key: "", label: "Everything" },
  { key: "threat", label: "Threats" },
  { key: "opportunity", label: "Opportunities" },
  { key: "mixed", label: "Mixed" },
] as const;

export default function MarketIntelligencePage() {
  return (
    <AppShell title="Market Intelligence">
      <Suspense fallback={<SkeletonCards count={4} />}>
        <IntelligenceBody />
      </Suspense>
    </AppShell>
  );
}

function IntelligenceBody() {
  const router = useRouter();
  const params = useSearchParams();
  const { business, capabilities, aiStatus, config, dashboard } = useWorkspace();

  const tab = params.get("tab") === "findings" ? "findings" : "feed";
  const view = params.get("view");

  const setTab = useCallback(
    (next: "feed" | "findings") => {
      const query = new URLSearchParams(params.toString());
      if (next === "feed") query.delete("tab");
      else query.set("tab", next);
      query.delete("view");
      router.replace(`/intelligence${query.toString() ? `?${query}` : ""}`, { scroll: false });
    },
    [params, router],
  );

  return (
    <>
      <PageHeader
        title="Market Intelligence"
        description="News, policy, regulation and market developments matched to what your business does and where it operates."
        actions={
          capabilities.monitoring ? (
            <Segmented
              label="Intelligence source"
              value={tab}
              onChange={(next) => setTab(next)}
              options={[
                { value: "feed", label: "Matched feed" },
                {
                  value: "findings",
                  label: (
                    <span className="inline-flex items-center gap-1">
                      <IconSparkle size={12} />
                      Agent findings
                      {aiStatus && aiStatus.unread_findings > 0 ? (
                        <span className="tnum opacity-70">{aiStatus.unread_findings}</span>
                      ) : null}
                    </span>
                  ),
                },
              ]}
            />
          ) : null
        }
      />

      {tab === "findings" ? (
        <FindingsTab businessId={business.id} />
      ) : (
        <FeedTab
          businessId={business.id}
          initialCategory={
            view === "risks" ? "risk" : view === "opportunities" ? "opportunity" : ""
          }
          watchTerms={config?.payload.search_terms ?? []}
          articlesCollected={dashboard?.articles_collected ?? 0}
        />
      )}
    </>
  );
}

/* --- The rule-matched feed ---------------------------------------------- */

function FeedTab({
  businessId,
  initialCategory,
  watchTerms,
  articlesCollected,
}: {
  businessId: string;
  initialCategory: string;
  watchTerms: string[];
  articlesCollected: number;
}) {
  const [category, setCategory] = useState(initialCategory);
  const [impact, setImpact] = useState("");
  const [source, setSource] = useState("");
  const [region, setRegion] = useState("");
  const [days, setDays] = useState("");
  const [relevance, setRelevance] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [note, setNote] = useState<string | null>(null);

  const term = useDebounced(search.trim().toLowerCase(), 220);

  const page = useAsync(
    () =>
      intelligence.feed({
        category: (category || undefined) as InsightCategory | undefined,
        limit: WORKING_SET,
      }),
    [businessId, category],
  );

  const items = useMemo(() => page.data?.items ?? [], [page.data]);

  // Facets are built from what is loaded, so a filter is never offered that
  // would return nothing.
  const sourceOptions = useMemo<Option[]>(
    () => [
      { value: "", label: "All sources" },
      ...[...new Set(items.map((item) => item.insight.source_name))]
        .sort()
        .map((name) => ({ value: name, label: name })),
    ],
    [items],
  );

  const regionOptions = useMemo<Option[]>(
    () => [
      { value: "", label: "All regions" },
      ...[...new Set(items.flatMap((item) => item.insight.region_keys))]
        .sort()
        .map((key) => ({ value: key, label: humanise(key) })),
    ],
    [items],
  );

  const filtered = useMemo(() => {
    const minImpact = impact ? IMPACT_RANK[impact as ImpactLevel] : null;
    const minRelevance = relevance ? Number(relevance) : null;
    const maxAge = days ? Number(days) : null;

    return items.filter((item) => {
      const { insight } = item;
      if (minImpact !== null && IMPACT_RANK[insight.impact_level] < minImpact) return false;
      if (source && insight.source_name !== source) return false;
      if (region && !insight.region_keys.includes(region)) return false;
      if (minRelevance !== null && item.relevance < minRelevance) return false;
      if (maxAge !== null) {
        const age = daysAgo(insight.published_at);
        if (age === null || age > maxAge) return false;
      }
      if (term) {
        const haystack = `${insight.title} ${insight.summary} ${insight.source_name}`.toLowerCase();
        if (!haystack.includes(term)) return false;
      }
      return true;
    });
  }, [items, impact, source, region, relevance, days, term]);

  const activeCount = [impact, source, region, days, relevance, term].filter(Boolean).length;

  const clear = () => {
    setImpact("");
    setSource("");
    setRegion("");
    setDays("");
    setRelevance("");
    setSearch("");
    setOffset(0);
  };

  const dismiss = (id: string) => {
    page.set((current) =>
      current
        ? { ...current, items: current.items.filter((item) => item.insight.id !== id) }
        : current,
    );
    setNote("Dismissed. It will not appear in your feed again.");
    void intelligence.dismiss(id).catch(() => page.reload());
  };

  const visible = filtered.slice(offset, offset + PAGE_SIZE);
  const total = page.data?.total ?? 0;
  const truncated = total > items.length;

  return (
    <>
      <div className="mb-4 flex flex-wrap gap-2 no-print">
        {CATEGORY_OPTIONS.map((option) => (
          <Chip
            key={option.value}
            selected={category === option.value}
            onClick={() => {
              setCategory(option.value);
              setOffset(0);
            }}
          >
            {option.label}
          </Chip>
        ))}
      </div>

      <FilterBar
        activeCount={activeCount}
        onClear={clear}
        summary={
          <>
            {activeCount > 0
              ? `${countOf(filtered.length, "item")} of ${items.length} loaded match these filters`
              : `${countOf(items.length, "item")} loaded`}
            {truncated
              ? ` · ${total} matched in total, the ${items.length} most relevant are loaded here`
              : ""}
          </>
        }
      >
        <SearchInput
          label="Search"
          value={search}
          onChange={(next) => {
            setSearch(next);
            setOffset(0);
          }}
          placeholder="Title, summary or publisher"
          className="min-w-52 flex-1"
        />
        <div className="w-36">
          <SelectField label="Impact" value={impact} options={IMPACT_OPTIONS} onChange={setImpact} />
        </div>
        <div className="w-40">
          <SelectField label="Source" value={source} options={sourceOptions} onChange={setSource} />
        </div>
        {regionOptions.length > 1 ? (
          <div className="w-36">
            <SelectField
              label="Location"
              value={region}
              options={regionOptions}
              onChange={setRegion}
            />
          </div>
        ) : null}
        <div className="w-36">
          <SelectField label="Date" value={days} options={DATE_OPTIONS} onChange={setDays} />
        </div>
        <div className="w-40">
          <SelectField
            label="Relevance"
            value={relevance}
            options={RELEVANCE_OPTIONS}
            onChange={setRelevance}
          />
        </div>
      </FilterBar>

      {note ? (
        <Banner tone="good" onDismiss={() => setNote(null)}>
          {note}
        </Banner>
      ) : null}

      <StateView
        status={page.status}
        error={page.error}
        refreshing={page.refreshing}
        onRetry={page.reload}
        isEmpty={filtered.length === 0}
        skeleton={<SkeletonCards count={4} />}
        empty={
          activeCount > 0 ? (
            <EmptyState
              icon={<IconFilter size={20} />}
              title="No item matches these filters"
              detail="Every filter here narrows what has already been matched to your business. Clearing one or more will widen the list."
              action={
                <button type="button" onClick={clear} className="btn-ghost btn-sm">
                  Clear filters
                </button>
              }
            />
          ) : (
            <EmptyState
              title={
                category
                  ? `No ${CATEGORY_LABELS[category as InsightCategory]?.toLowerCase()} items yet`
                  : "Nothing has matched your business yet"
              }
              detail={
                articlesCollected === 0
                  ? "No collection run has completed. Once sources are polled, anything relevant to your industry will appear here."
                  : `${articlesCollected.toLocaleString("en-PK")} articles have been collected and none mention your industry, the inputs you track or the regions you operate in. Nothing is generated to fill this page.`
              }
              watching={watchTerms}
            />
          )
        }
      >
        <FeedList items={visible} onDismiss={dismiss} empty={null} />
        <Pagination
          offset={offset}
          limit={PAGE_SIZE}
          total={filtered.length}
          onChange={setOffset}
          unit="items"
        />
      </StateView>

      <Note className="mt-5">
        An item appears here only when a collected story actually names your industry, an input
        you track or a region you operate in. Open &ldquo;Why this?&rdquo; on any card to see the
        match reasons and the relevance score behind its position.
      </Note>
    </>
  );
}

/* --- Agent findings ------------------------------------------------------ */

function FindingsTab({ businessId }: { businessId: string }) {
  const { aiStatus } = useWorkspace();
  const [stance, setStance] = useState<string>("");
  const [running, setRunning] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const page = useAsync(
    () => ai.findings({ stance: stance || undefined, limit: 50 }),
    [businessId, stance],
  );

  const findings: Finding[] = page.data?.items ?? [];

  async function checkNow() {
    setRunning(true);
    setNote(null);
    try {
      const run = await ai.monitor(true);
      setNote(
        run.status === "completed"
          ? `Checked ${run.rows_returned} items across ${run.tool_calls} searches — ${run.findings_created} new.`
          : `Run ${run.status}: ${run.note ?? "no reason given"}`,
      );
      page.reload();
    } catch {
      setNote("The run could not start. The monitoring settings page shows why.");
    } finally {
      setRunning(false);
    }
  }

  function dismiss(id: string) {
    page.set((current) =>
      current ? { ...current, items: current.items.filter((item) => item.id !== id) } : current,
    );
    void ai.dismissFinding(id).catch(() => page.reload());
  }

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2 no-print">
        {STANCE_FILTERS.map((option) => (
          <Chip
            key={option.key}
            selected={stance === option.key}
            onClick={() => setStance(option.key)}
          >
            {option.label}
          </Chip>
        ))}
        <span className="ml-auto flex items-center gap-2">
          {aiStatus?.config_version ? (
            <Badge tone="neutral" solid>
              config v{aiStatus.config_version}
            </Badge>
          ) : null}
          <button
            type="button"
            onClick={() => void checkNow()}
            disabled={running || !aiStatus?.llm_enabled}
            className="btn-ghost btn-sm"
            title={
              aiStatus?.llm_enabled
                ? "Run the monitoring agent now"
                : "No model is configured, so the agent cannot run"
            }
          >
            <IconRefresh size={13} className={running ? "animate-spin" : ""} />
            {running ? "Checking…" : "Check now"}
          </button>
        </span>
      </div>

      {note ? <Banner onDismiss={() => setNote(null)}>{note}</Banner> : null}

      <StateView
        status={page.status}
        error={page.error}
        refreshing={page.refreshing}
        onRetry={page.reload}
        isEmpty={findings.length === 0}
        skeleton={<SkeletonCards count={3} lines={4} />}
        empty={
          <EmptyState
            icon={<IconSparkle size={20} />}
            title={
              aiStatus?.has_config
                ? "Nothing has been found for you yet"
                : "No monitoring configuration yet"
            }
            detail={
              !aiStatus?.llm_enabled
                ? "No model is configured, so the monitoring agent cannot run. The matched feed on the other tab is unaffected."
                : aiStatus?.has_config
                  ? "The agent has run and found nothing in the collected archive that affects your business. That is a real answer, not an empty page — use “Check now” after the next collection."
                  : "Generate one from your business profile and the agent will start monitoring on the schedule it chooses."
            }
            action={
              aiStatus?.has_config ? null : (
                <a href="/profile" className="btn-primary btn-sm">
                  Go to business profile
                </a>
              )
            }
          />
        }
      >
        <FindingList findings={findings} onDismiss={dismiss} empty={null} />
      </StateView>

      {aiStatus?.last_run_note ? (
        <Note className="mt-5">Last run: {aiStatus.last_run_note}</Note>
      ) : null}
      <Note className="mt-2">
        Each finding separates what a publisher reported from what the model concluded. Open
        &ldquo;What is this based on?&rdquo; to see the searches and sources behind it. The full
        run and tool-call log is in Settings → Monitoring.
      </Note>
    </>
  );
}
