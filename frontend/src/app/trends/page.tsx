"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { StackedBars, type StackColumn } from "@/components/charts/stacked-bars";
import { TimeSeriesChart, type RangeKey } from "@/components/charts/time-series";
import {
  CATEGORY_COLOUR,
  CATEGORY_LABELS,
  EmptyState,
  IndicatorCard,
} from "@/components/intelligence";
import { RangePicker } from "@/components/prices";
import { IconSparkle, IconTrends } from "@/components/icons";
import {
  Badge,
  Chip,
  InfoNote,
  Note,
  PageHeader,
  Panel,
  SectionHeading,
  Segmented,
  SkeletonCards,
  SourceLink,
  Stat,
  StateView,
  Tag,
} from "@/components/ui";
import {
  intelligence,
  social as socialApi,
  type FeedItem,
  type Indicator,
  type InsightCategory,
} from "@/lib/api";
import { countOf, decimal, formatDate, humanise, percent, relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * Industry trends.
 *
 * The honest version of a trends page. Nothing here is a market forecast,
 * because nothing in this product measures a market: what it has is a
 * stored series per indicator, a count of what has been published, and the
 * watchlist the configuration model derived from the business profile. So
 * the page shows exactly those three, each labelled as what it is.
 *
 * The coverage chart in particular counts *articles matched*, not demand.
 * It is a useful signal — a quiet quarter for regulation looks different
 * from a loud one — and it is captioned so it cannot be read as anything
 * larger.
 */

const WEEK_MS = 7 * 86_400_000;

export default function TrendsPage() {
  return (
    <AppShell title="Industry Trends">
      <TrendsBody />
    </AppShell>
  );
}

function TrendsBody() {
  const { business, dashboard, config, capabilities, socialStatus } = useWorkspace();

  const [range, setRange] = useState<RangeKey>("90d");
  const [weeks, setWeeks] = useState(12);
  const [selected, setSelected] = useState<string[]>([]);

  const feed = useAsync(() => intelligence.feed({ limit: 100 }), [business.id]);
  const indicators = useAsync<Indicator[]>(() => intelligence.indicators(), [business.id]);
  const socialTrends = useAsync(() => socialApi.trends(90), [business.id], {
    enabled: capabilities.social,
  });

  const live = useMemo(
    () => (indicators.data ?? dashboard?.indicators ?? []).filter((item) => item.is_live),
    [indicators.data, dashboard],
  );
  const pending = useMemo(
    () => (indicators.data ?? dashboard?.indicators ?? []).filter((item) => !item.is_live),
    [indicators.data, dashboard],
  );

  const plottable = useMemo(
    () => live.filter((indicator) => indicator.series.length > 1),
    [live],
  );

  // Indicators are plotted together only when the reader asks for it: the
  // series have different units, so the combined chart is explicitly a
  // shape comparison and says so.
  const comparing = useMemo(
    () => plottable.filter((indicator) => selected.includes(indicator.key)),
    [plottable, selected],
  );

  const coverage = useMemo(
    () => buildCoverage(feed.data?.items ?? [], weeks),
    [feed.data, weeks],
  );

  const categoryTotals = useMemo(() => {
    const counts = new Map<InsightCategory, number>();
    for (const item of feed.data?.items ?? []) {
      counts.set(item.insight.category, (counts.get(item.insight.category) ?? 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]);
  }, [feed.data]);

  const watchlist = config?.payload;

  return (
    <>
      <PageHeader
        title="Industry Trends"
        description={`Longer-run movement in ${humanise(business.category_key)}: the series being collected, how much is being published, and what the platform has been told to watch.`}
      />

      <div className="stagger grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          label="Live series"
          value={live.length}
          icon={<IconTrends size={15} />}
          caption={
            pending.length > 0
              ? `${pending.length} defined but awaiting a collector`
              : "all configured series are collecting"
          }
        />
        <Stat
          label="Matched coverage"
          value={feed.data?.total ?? 0}
          caption="items matched to your business so far"
        />
        <Stat
          label="Watched topics"
          value={
            (watchlist?.commodities.length ?? 0) +
            (watchlist?.regulatory_changes.length ?? 0) +
            (watchlist?.economic_indicators.length ?? 0)
          }
          caption={
            config
              ? `configuration v${config.version}, every ${config.monitoring_frequency_hours}h`
              : "no configuration generated yet"
          }
        />
        <Stat
          label="Emerging topics"
          value={socialTrends.data?.emerging_subjects.length ?? 0}
          caption={
            capabilities.social
              ? "rising in the social feed over 90 days"
              : "social collection is not active"
          }
        />
      </div>

      {/* --- Measured series ---------------------------------------------- */}
      <section className="mt-6">
        <SectionHeading
          title="Measured indicators"
          hint="Each point is a stored observation from a named source. Gaps are gaps in collection, not zeroes."
          action={plottable.length > 1 ? <RangePicker value={range} onChange={setRange} /> : null}
        />

        <StateView
          status={indicators.status}
          error={indicators.error}
          refreshing={indicators.refreshing}
          onRetry={indicators.reload}
          isEmpty={live.length === 0}
          skeleton={<SkeletonCards count={2} lines={5} />}
          empty={
            <EmptyState
              icon={<IconTrends size={20} />}
              title="No indicator has a stored observation yet"
              detail={
                pending.length > 0
                  ? `${pending.length} series are defined for your industry and will populate once a collector is configured for each source. They are listed below so the gap is visible rather than hidden.`
                  : "No numeric series is configured for your industry yet. Indicators are defined per industry and collected on a schedule."
              }
            />
          }
        >
          {plottable.length > 1 ? (
            <Panel
              title="Compare shapes"
              hint="Different units, so this compares direction and timing only — never levels. Pick two or more series."
              className="mb-2.5"
            >
              <div className="mb-3 flex flex-wrap gap-2">
                {plottable.map((indicator) => (
                  <Chip
                    key={indicator.key}
                    selected={selected.includes(indicator.key)}
                    onClick={() =>
                      setSelected((current) =>
                        current.includes(indicator.key)
                          ? current.filter((key) => key !== indicator.key)
                          : [...current, indicator.key],
                      )
                    }
                  >
                    {indicator.label}
                  </Chip>
                ))}
              </div>

              {comparing.length === 0 ? (
                <Note>
                  Select a series above to plot it. Each indicator also has its own card below,
                  with its unit and source.
                </Note>
              ) : (
                <>
                  <TimeSeriesChart
                    height={220}
                    range={range}
                    showLegend
                    valueFormat={decimal}
                    series={comparing.map((indicator, index) => ({
                      key: indicator.key,
                      label: `${indicator.label} (${indicator.unit})`,
                      slot: index,
                      points: indicator.series.map((point) => ({
                        at: point.observed_on,
                        value: point.value,
                      })),
                      area: comparing.length === 1,
                    }))}
                  />
                  <Note className="mt-1">
                    {comparing.length > 1
                      ? "Series share one axis despite different units. Read the direction, not the distance between lines."
                      : `${comparing[0].unit}, as published by ${comparing[0].source_name}.`}
                  </Note>
                </>
              )}
            </Panel>
          ) : null}

          <div className="grid gap-2.5 sm:grid-cols-2">
            {live.map((indicator) => (
              <IndicatorCard key={indicator.key} indicator={indicator} />
            ))}
          </div>
        </StateView>

        {pending.length > 0 ? (
          <div className="mt-2.5">
            <Panel
              title={`Awaiting integration (${pending.length})`}
              hint="Defined for your industry; will populate once a collector exists for the source. Listed so the gap is visible rather than hidden."
            >
              <ul className="space-y-1.5">
                {pending.map((indicator) => (
                  <li
                    key={indicator.key}
                    className="flex flex-wrap items-baseline gap-x-2 text-[12px]"
                  >
                    <span className="font-medium">{indicator.label}</span>
                    <span style={{ color: "var(--color-ink-muted)" }}>{indicator.unit}</span>
                    <span className="ml-auto">
                      <SourceLink href={indicator.source_url}>{indicator.source_name}</SourceLink>
                    </span>
                  </li>
                ))}
              </ul>
            </Panel>
          </div>
        ) : null}
      </section>

      {/* --- Coverage volume ---------------------------------------------- */}
      {coverage.columns.length > 1 ? (
        <section className="mt-6">
          <Panel
            title="How much is being published about your industry"
            hint="Items matched to your business per week, split by kind. A count of coverage — not of demand, output or market size."
            action={
              <Segmented
                size="sm"
                label="Window"
                value={weeks}
                onChange={setWeeks}
                options={[
                  { value: 8, label: "8w" },
                  { value: 12, label: "12w" },
                  { value: 26, label: "26w" },
                ]}
              />
            }
          >
            <StackedBars
              height={150}
              unit="items"
              columns={coverage.columns}
              layers={coverage.layers}
            />
            <Note className="mt-2">
              Built from the {countOf(feed.data?.items.length ?? 0, "item")} currently loaded in
              your feed, placed by publication date. Weeks before collection began show as empty
              rather than as a decline.
            </Note>
          </Panel>
        </section>
      ) : null}

      {/* --- What the mix says -------------------------------------------- */}
      {categoryTotals.length > 0 ? (
        <section className="mt-6">
          <SectionHeading
            title="What the coverage is about"
            hint="The balance of kinds is itself a signal: a quarter dominated by regulation reads differently from one dominated by cost."
            href="/intelligence"
            hrefLabel="Open the feed"
          />
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {categoryTotals.slice(0, 4).map(([category, total]) => (
              <Link
                key={category}
                href={`/intelligence?view=${category}`}
                className="card card-hover block p-4"
              >
                <span className="flex items-center gap-1.5">
                  <span
                    aria-hidden
                    className="size-2 rounded-[3px]"
                    style={{ backgroundColor: CATEGORY_COLOUR[category] }}
                  />
                  <span className="label">{CATEGORY_LABELS[category]}</span>
                </span>
                <p className="tnum mt-2 text-[24px] leading-none font-semibold">{total}</p>
                <Note className="mt-1.5">
                  {percent((total / (feed.data?.items.length || 1)) * 100, 0).replace("+", "")} of
                  loaded coverage
                </Note>
              </Link>
            ))}
          </div>
        </section>
      ) : null}

      {/* --- Emerging topics ---------------------------------------------- */}
      {capabilities.social && (socialTrends.data?.emerging_subjects.length ?? 0) > 0 ? (
        <section className="mt-6">
          <Panel
            title="Emerging in public discussion"
            hint="Subjects whose share of the social feed rose over the last 90 days."
            action={
              <Link href="/social" className="link text-[12px] font-medium">
                Social intelligence
              </Link>
            }
          >
            <div className="flex flex-wrap gap-1.5">
              {socialTrends.data?.emerging_subjects.map((item) => (
                <Badge key={item.key} tone="accent" solid>
                  {item.label} +{item.count}
                </Badge>
              ))}
            </div>
            <Note className="mt-3">
              Counted from {countOf(socialStatus?.posts_collected ?? 0, "collected item")} across
              the sources we are permitted to read. The open platforms carry a narrow slice of
              Pakistani business discussion, so read this as a signal, not a survey.
            </Note>
          </Panel>
        </section>
      ) : null}

      {/* --- The watchlist, which is where AI analysis actually lives ----- */}
      {watchlist ? (
        <section className="mt-6">
          <SectionHeading
            title={
              <span className="inline-flex items-center gap-1.5">
                <IconSparkle size={14} />
                What the platform has been told to watch
              </span>
            }
            hint="Derived from your business profile by the configuration model. This is what shapes everything above."
            href="/profile"
            hrefLabel="Edit profile"
          />

          <Panel>
            <p className="text-[13px] leading-relaxed">{watchlist.summary}</p>
            <Note className="mt-2">
              {config
                ? `Configuration v${config.version} by ${config.producer}${config.model ? ` (${config.model})` : ""}, generated ${formatDate(config.created_at)}. Refreshed every ${config.monitoring_frequency_hours} hours — ${watchlist.monitoring_frequency_reason}`
                : null}
            </Note>

            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <WatchGroup title="Market risks watched for" items={watchlist.threats} tone="critical" />
              <WatchGroup
                title="Opportunities watched for"
                items={watchlist.opportunities}
                tone="good"
              />
              <WatchGroup
                title="Regulatory areas"
                items={watchlist.regulatory_changes}
                tone="neutral"
              />
              <WatchGroup
                title="Economic indicators"
                items={watchlist.economic_indicators}
                tone="neutral"
              />
            </div>

            {watchlist.industry_categories.length > 0 ? (
              <div className="mt-4">
                <p className="label mb-1.5">Industry categories</p>
                <div className="flex flex-wrap gap-1.5">
                  {watchlist.industry_categories.map((item) => (
                    <Tag key={item}>{humanise(item)}</Tag>
                  ))}
                </div>
              </div>
            ) : null}
          </Panel>
        </section>
      ) : (
        <section className="mt-6">
          <InfoNote>
            No intelligence configuration has been generated yet, so there is no watchlist to
            show. Generating one from your business profile is what tells the platform which
            commodities, regulators and topics to follow.
          </InfoNote>
        </section>
      )}

      <Note className="mt-6">
        Nothing on this page is a forecast. Every line is a stored observation and every count is
        a count of items actually collected. Where a series has too few points to plot, the panel
        says so rather than drawing a trend through one reading.
        {dashboard?.last_collection_at
          ? ` Collection last ran ${relativeTime(dashboard.last_collection_at)}.`
          : ""}
      </Note>
    </>
  );
}

function WatchGroup({
  title,
  items,
  tone,
}: {
  title: string;
  items: { name: string; reason: string }[];
  tone: "critical" | "good" | "neutral";
}) {
  if (items.length === 0) return null;
  const ink =
    tone === "critical"
      ? "var(--color-critical-ink)"
      : tone === "good"
        ? "var(--color-good-ink)"
        : "var(--color-ink-soft)";

  return (
    <div>
      <p className="label mb-1.5" style={{ color: ink }}>
        {title}
      </p>
      <ul className="space-y-1.5">
        {items.map((item) => (
          <li key={item.name} className="text-[13px] leading-snug">
            <span className="font-medium">{item.name}</span>
            <span style={{ color: "var(--color-ink-muted)" }}> — {item.reason}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * Items per week, split by category.
 *
 * Bucketed by real elapsed weeks back from today, so a week with nothing
 * published is an empty column rather than being skipped — which is what
 * makes a lull visible at all.
 */
function buildCoverage(items: FeedItem[], weeks: number) {
  const now = Date.now();
  const present = new Set<InsightCategory>();

  const buckets: StackColumn[] = Array.from({ length: weeks }, (_, index) => {
    const start = now - (weeks - index) * WEEK_MS;
    return {
      key: new Date(start).toISOString().slice(0, 10),
      label: new Date(start).toLocaleDateString("en-PK", { day: "numeric", month: "short" }),
      values: {} as Record<string, number>,
    };
  });

  for (const item of items) {
    const published = item.insight.published_at ?? item.insight.created_at;
    const time = new Date(published).getTime();
    if (Number.isNaN(time)) continue;

    const weeksAgo = Math.floor((now - time) / WEEK_MS);
    if (weeksAgo < 0 || weeksAgo >= weeks) continue;

    const column = buckets[weeks - 1 - weeksAgo];
    const key = item.insight.category;
    column.values[key] = (column.values[key] ?? 0) + 1;
    present.add(key);
  }

  const layers = (Object.keys(CATEGORY_LABELS) as InsightCategory[])
    .filter((category) => present.has(category))
    .map((category) => ({
      key: category,
      label: CATEGORY_LABELS[category],
      colour: CATEGORY_COLOUR[category],
    }));

  const anyData = buckets.some((column) => Object.keys(column.values).length > 0);

  return { columns: anyData ? buckets : [], layers };
}
