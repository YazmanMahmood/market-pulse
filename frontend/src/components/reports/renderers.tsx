"use client";

import { useMemo } from "react";

import { StackedBars } from "@/components/charts/stacked-bars";
import { CATEGORY_COLOUR, CATEGORY_LABELS } from "@/components/intelligence";
import { CATEGORY_LABEL as SOCIAL_CATEGORY_LABEL } from "@/components/social";
import { ReportDocument, ReportEntry, ReportFigures, ReportSection } from "./document";
import { Badge, Note, SkeletonCards, SourceLink, Tag } from "@/components/ui";
import {
  ai,
  competitors as competitorsApi,
  intelligence,
  prices as pricesApi,
  projects as projectsApi,
  social as socialApi,
  socialReports,
  type Indicator,
} from "@/lib/api";
import {
  countOf,
  decimal,
  formatDate,
  formatDayMonth,
  hostOf,
  humanise,
  money,
  moneyShort,
  percent,
  relativeTime,
} from "@/lib/format";
import { inWindow, periodLabel, type ReportSpec } from "@/lib/reports";
import { useAsync } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * One renderer per report.
 *
 * Each fetches only what its own sections need and states, in its summary
 * line, how many rows it drew on. A section with nothing in it prints the
 * reason rather than disappearing: in a report, a missing heading is read
 * as "this did not happen", which is a different claim from "nothing was
 * collected".
 */

export function ReportRenderer({ spec }: { spec: ReportSpec }) {
  switch (spec.kind) {
    case "weekly":
      return <WeeklyReport spec={spec} />;
    case "market":
      return <MarketReport spec={spec} />;
    case "competitor":
      return <CompetitorReport spec={spec} />;
    case "industry":
      return <IndustryReport spec={spec} />;
    case "social":
      return <SocialReport spec={spec} />;
    case "projects":
      return <ProjectsReport spec={spec} />;
    case "prices":
      return <PricesReport spec={spec} />;
  }
}

function useFrame(spec: ReportSpec) {
  const { business } = useWorkspace();
  return {
    business: business.name,
    period: periodLabel(spec.windowDays),
  };
}

/* --- Weekly business intelligence --------------------------------------- */

function WeeklyReport({ spec }: { spec: ReportSpec }) {
  const frame = useFrame(spec);
  const { business, capabilities, dashboard } = useWorkspace();

  const data = useAsync(
    () =>
      Promise.all([
        ai.findings({ limit: 50 }).catch(() => ({ items: [], total: 0, limit: 0, offset: 0 })),
        intelligence
          .feed({ limit: 100 })
          .catch(() => ({ items: [], total: 0, limit: 0, offset: 0 })),
        capabilities.prices
          ? pricesApi.list({ limit: 100 }).catch(() => ({ items: [], total: 0, limit: 0, offset: 0 }))
          : Promise.resolve({ items: [], total: 0, limit: 0, offset: 0 }),
        capabilities.projects
          ? projectsApi.list({ limit: 50 }).catch(() => ({ items: [], total: 0, limit: 0, offset: 0 }))
          : Promise.resolve({ items: [], total: 0, limit: 0, offset: 0 }),
      ]),
    [business.id, spec.kind],
  );

  if (!data.data) return <SkeletonCards count={3} lines={5} />;
  const [findings, feed, prices, projects] = data.data;

  const periodFindings = findings.items.filter((item) =>
    inWindow(item.facts.happened_on ?? item.created_at, spec.windowDays),
  );
  const periodInsights = feed.items.filter((item) =>
    inWindow(item.insight.published_at ?? item.insight.created_at, spec.windowDays),
  );
  const movedPrices = prices.items.filter(
    (row) =>
      row.latest.percent_change !== null &&
      Math.abs(row.latest.percent_change) >= 1 &&
      inWindow(row.latest.collected_at, spec.windowDays),
  );
  const newProjects = projects.items.filter((entry) =>
    inWindow(entry.project.announced_on ?? entry.project.created_at, spec.windowDays),
  );

  const actions = periodFindings
    .map((finding) => finding.interpretation.recommended_action)
    .filter((action): action is string => Boolean(action));

  return (
    <ReportDocument
      title={spec.title}
      business={frame.business}
      period={frame.period}
      summary={
        <>
          In the {spec.windowDays} days to today, {countOf(periodInsights.length, "item")} of
          collected coverage matched {business.name}, the monitoring agent wrote{" "}
          {countOf(periodFindings.length, "finding")}, {countOf(movedPrices.length, "tracked price")}{" "}
          moved, and {countOf(newProjects.length, "project announcement")} named your industry.
          {dashboard?.last_collection_at
            ? ` Collection last ran ${relativeTime(dashboard.last_collection_at)}.`
            : " No collection run has completed yet."}
        </>
      }
    >
      <ReportSection
        heading="What needs a decision"
        hint="Findings the analyser assessed at high or critical impact in this period."
        count={periodFindings.filter((f) =>
          ["high", "critical"].includes(f.interpretation.impact_level),
        ).length}
        empty="No development in this period was assessed at high or critical impact for your business."
      >
        <ul>
          {periodFindings
            .filter((finding) =>
              ["high", "critical"].includes(finding.interpretation.impact_level),
            )
            .map((finding) => (
              <ReportEntry
                key={finding.id}
                title={finding.facts.what_happened}
                tag={
                  <Badge
                    tone={
                      finding.interpretation.stance === "threat"
                        ? "critical"
                        : finding.interpretation.stance === "opportunity"
                          ? "good"
                          : "serious"
                    }
                    solid
                  >
                    {finding.interpretation.stance}
                  </Badge>
                }
                meta={
                  <>
                    {finding.facts.who_announced ?? finding.facts.source_name} ·{" "}
                    {formatDate(finding.facts.happened_on)} ·{" "}
                    <SourceLink href={finding.facts.source_url}>
                      {hostOf(finding.facts.source_url)}
                    </SourceLink>
                  </>
                }
              >
                <p>{finding.interpretation.why_it_matters}</p>
                {finding.interpretation.recommended_action ? (
                  <p className="mt-1">
                    <span className="font-semibold">Suggested: </span>
                    {finding.interpretation.recommended_action}
                  </p>
                ) : null}
              </ReportEntry>
            ))}
        </ul>
      </ReportSection>

      <ReportSection
        heading="Recommended actions"
        hint="Collected from the findings above. Each is a model's suggestion, not an instruction."
        count={actions.length}
        empty="No action was recommended for this period."
      >
        <ol className="ml-4 list-decimal space-y-1.5 text-[13px] leading-relaxed">
          {actions.map((action, index) => (
            <li key={index}>{action}</li>
          ))}
        </ol>
      </ReportSection>

      <ReportSection
        heading="Market developments"
        hint="Matched coverage published in this period, most relevant first."
        count={periodInsights.length}
      >
        <ul>
          {periodInsights.slice(0, 12).map((item) => (
            <ReportEntry
              key={item.insight.id}
              title={item.insight.title}
              tag={<Tag>{CATEGORY_LABELS[item.insight.category]}</Tag>}
              meta={
                <>
                  {item.insight.source_name} · {formatDate(item.insight.published_at)} ·
                  relevance {Math.round(item.relevance * 100)}%
                </>
              }
            >
              {item.insight.why_it_matters ?? item.insight.summary}
            </ReportEntry>
          ))}
        </ul>
        {periodInsights.length > 12 ? (
          <Note className="mt-2">
            {periodInsights.length - 12} further matched items are not listed here. The full feed
            holds them all.
          </Note>
        ) : null}
      </ReportSection>

      {capabilities.prices ? (
        <ReportSection
          heading="Input costs"
          hint="Tracked products whose latest reading differs from the previous one."
          count={movedPrices.length}
          empty="No tracked price changed against its previous stored reading in this period."
        >
          <PriceTable rows={movedPrices.slice(0, 15)} />
        </ReportSection>
      ) : null}

      {capabilities.projects ? (
        <ReportSection
          heading="Project announcements"
          count={newProjects.length}
          empty="No project announcement in this period named your industry or regions."
        >
          <ul>
            {newProjects.slice(0, 10).map((entry) => (
              <ReportEntry
                key={entry.project.id}
                title={entry.project.title}
                tag={<Tag>{humanise(entry.project.status)}</Tag>}
                meta={
                  <>
                    {entry.project.organisation ?? entry.project.source_name} ·{" "}
                    {formatDate(entry.project.announced_on)}
                    {entry.project.investment_amount !== null
                      ? ` · ${moneyShort(entry.project.investment_amount, entry.project.investment_currency ?? "PKR")}`
                      : ""}
                  </>
                }
              >
                {entry.impact ? entry.impact.reasoning : entry.project.summary}
              </ReportEntry>
            ))}
          </ul>
        </ReportSection>
      ) : null}
    </ReportDocument>
  );
}

/* --- Monthly market ------------------------------------------------------ */

function MarketReport({ spec }: { spec: ReportSpec }) {
  const frame = useFrame(spec);
  const { business, dashboard } = useWorkspace();

  const data = useAsync(
    () => Promise.all([intelligence.feed({ limit: 100 }), intelligence.indicators()]),
    [business.id, spec.kind],
  );

  const mix = useMemo(() => {
    if (!data.data) return [];
    const counts = new Map<string, number>();
    for (const item of data.data[0].items) {
      if (!inWindow(item.insight.published_at ?? item.insight.created_at, spec.windowDays)) {
        continue;
      }
      counts.set(item.insight.category, (counts.get(item.insight.category) ?? 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]);
  }, [data.data, spec.windowDays]);

  if (!data.data) return <SkeletonCards count={3} lines={5} />;
  const [feed, indicators] = data.data;

  const periodItems = feed.items.filter((item) =>
    inWindow(item.insight.published_at ?? item.insight.created_at, spec.windowDays),
  );
  const live = indicators.filter((indicator) => indicator.is_live && indicator.latest);

  return (
    <ReportDocument
      title={spec.title}
      business={frame.business}
      period={frame.period}
      summary={
        <>
          {countOf(periodItems.length, "item")} of matched coverage was published in this period
          across {countOf(new Set(periodItems.map((i) => i.insight.source_name)).size, "source")}.{" "}
          {live.length} of {indicators.length} configured indicators have a stored observation.
          {dashboard
            ? ` ${dashboard.articles_collected.toLocaleString("en-PK")} articles have been collected in total.`
            : ""}
        </>
      }
    >
      <ReportSection heading="Coverage at a glance" count={periodItems.length}>
        <ReportFigures
          figures={[
            { label: "Matched items", value: periodItems.length, note: "in this period" },
            {
              label: "Sources",
              value: new Set(periodItems.map((item) => item.insight.source_name)).size,
              note: "distinct publishers",
            },
            {
              label: "High impact",
              value: periodItems.filter((item) =>
                ["high", "critical"].includes(item.insight.impact_level),
              ).length,
              note: "assessed high or critical",
            },
            { label: "Live indicators", value: live.length, note: `of ${indicators.length}` },
          ]}
        />
      </ReportSection>

      <ReportSection
        heading="What the coverage was about"
        hint="Counts of matched items by kind. A count of what was published, not of market activity."
        count={mix.length}
      >
        <ul className="space-y-1.5">
          {mix.map(([category, count]) => (
            <li key={category} className="flex items-center gap-2.5 text-[13px]">
              <span
                aria-hidden
                className="size-2 shrink-0 rounded-[3px]"
                style={{
                  backgroundColor:
                    CATEGORY_COLOUR[category as keyof typeof CATEGORY_COLOUR] ??
                    "var(--color-ink-muted)",
                }}
              />
              <span className="min-w-0 flex-1">
                {CATEGORY_LABELS[category as keyof typeof CATEGORY_LABELS] ?? category}
              </span>
              <span
                className="h-1.5 w-28 overflow-hidden rounded-full"
                style={{ backgroundColor: "var(--color-grid)" }}
              >
                <span
                  className="block h-full rounded-full"
                  style={{
                    width: `${(count / (mix[0]?.[1] || 1)) * 100}%`,
                    backgroundColor:
                      CATEGORY_COLOUR[category as keyof typeof CATEGORY_COLOUR] ??
                      "var(--color-s1)",
                  }}
                />
              </span>
              <span className="tnum w-8 text-right">{count}</span>
            </li>
          ))}
        </ul>
      </ReportSection>

      <ReportSection
        heading="Measured indicators"
        hint="Latest stored observation for each live series, with its movement against the previous."
        count={live.length}
        empty="No indicator has a stored observation yet, so there is nothing to report on."
      >
        <IndicatorTable indicators={live} />
      </ReportSection>

      <ReportSection
        heading="Notable developments"
        count={periodItems.filter((item) =>
          ["high", "critical"].includes(item.insight.impact_level),
        ).length}
        empty="Nothing in this period was assessed at high or critical impact."
      >
        <ul>
          {periodItems
            .filter((item) => ["high", "critical"].includes(item.insight.impact_level))
            .slice(0, 12)
            .map((item) => (
              <ReportEntry
                key={item.insight.id}
                title={item.insight.title}
                tag={<Tag>{CATEGORY_LABELS[item.insight.category]}</Tag>}
                meta={`${item.insight.source_name} · ${formatDate(item.insight.published_at)}`}
              >
                {item.insight.why_it_matters ?? item.insight.summary}
              </ReportEntry>
            ))}
        </ul>
      </ReportSection>
    </ReportDocument>
  );
}

/* --- Competitors --------------------------------------------------------- */

function CompetitorReport({ spec }: { spec: ReportSpec }) {
  const frame = useFrame(spec);
  const { business, capabilities } = useWorkspace();

  const data = useAsync(
    () =>
      Promise.all([
        competitorsApi.list(),
        capabilities.social ? socialReports.competitorActivity() : Promise.resolve([]),
        capabilities.social ? socialReports.events() : Promise.resolve([]),
      ]),
    [business.id, spec.kind],
  );

  if (!data.data) return <SkeletonCards count={3} lines={4} />;
  const [tracked, activity, events] = data.data;

  const activityByName = new Map(
    activity.map((item) => [item.name.trim().toLowerCase(), item]),
  );
  const totalMentions = tracked.reduce((sum, item) => sum + item.mention_count, 0);

  return (
    <ReportDocument
      title={spec.title}
      business={frame.business}
      period={frame.period}
      summary={
        <>
          {countOf(tracked.length, "competitor")} tracked, named{" "}
          {countOf(totalMentions, "time")} across everything collected.{" "}
          {tracked.filter((item) => item.mention_count === 0).length} have not appeared in any
          collected coverage.
        </>
      }
      footnote="Competitors are the names you entered. No pricing, hiring, revenue or market-share data is collected for any company, so none is reported — the platform reads no source that publishes it per firm."
    >
      <ReportSection
        heading="Who is tracked"
        count={tracked.length}
        empty="No competitor has been added yet. Competitors are entered by you, never auto-discovered."
      >
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-[12px]">
            <thead>
              <tr style={{ borderBottom: "1px solid var(--color-hairline)" }}>
                <th className="table-head">Competitor</th>
                <th className="table-head">Location</th>
                <th className="table-head text-right">Mentions</th>
                <th className="table-head text-right">Posts (8w)</th>
                <th className="table-head">Last seen</th>
              </tr>
            </thead>
            <tbody>
              {tracked.map((item) => {
                const found = activityByName.get(item.name.trim().toLowerCase());
                return (
                  <tr key={item.id} style={{ borderBottom: "1px solid var(--color-hairline)" }}>
                    <td className="px-4 py-2.5 font-medium">{item.name}</td>
                    <td className="px-4 py-2.5" style={{ color: "var(--color-ink-muted)" }}>
                      {item.city_key ? humanise(item.city_key) : "—"}
                    </td>
                    <td className="tnum px-4 py-2.5 text-right">{item.mention_count}</td>
                    <td className="tnum px-4 py-2.5 text-right">{found?.findings ?? 0}</td>
                    <td className="px-4 py-2.5" style={{ color: "var(--color-ink-muted)" }}>
                      {found?.last_seen ? formatDate(found.last_seen) : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </ReportSection>

      <ReportSection
        heading="Reported developments"
        hint="Grouped reports from the social feed naming a tracked competitor."
        count={events.filter((event) => event.competitor_id).length}
        empty="Nothing collected in this period reported a development at a tracked competitor."
      >
        <ul>
          {events
            .filter((event) => event.competitor_id)
            .map((event) => (
              <ReportEntry
                key={event.id}
                title={event.title}
                tag={<Tag>{event.competitor_name ?? "competitor"}</Tag>}
                meta={`${SOCIAL_CATEGORY_LABEL[event.category] ?? event.category} · ${countOf(event.finding_count, "post")} · ${formatDate(event.first_seen)}`}
              >
                {event.summary}
              </ReportEntry>
            ))}
        </ul>
      </ReportSection>

      <ReportSection
        heading="Quiet competitors"
        hint="Tracked, but absent from everything collected. Absence of coverage is information too."
        count={tracked.filter((item) => item.mention_count === 0).length}
        empty="Every tracked competitor has appeared in collected coverage."
      >
        <p className="text-[13px] leading-relaxed">
          {tracked
            .filter((item) => item.mention_count === 0)
            .map((item) => item.name)
            .join(", ")}
        </p>
      </ReportSection>
    </ReportDocument>
  );
}

/* --- Industry ------------------------------------------------------------ */

function IndustryReport({ spec }: { spec: ReportSpec }) {
  const frame = useFrame(spec);
  const { business, config, dashboard } = useWorkspace();

  const data = useAsync(
    () => Promise.all([intelligence.indicators(), intelligence.feed({ limit: 100 })]),
    [business.id, spec.kind],
  );

  if (!data.data) return <SkeletonCards count={3} lines={5} />;
  const [indicators, feed] = data.data;
  const live = indicators.filter((indicator) => indicator.is_live && indicator.latest);
  const watch = config?.payload;

  return (
    <ReportDocument
      title={spec.title}
      business={frame.business}
      period={frame.period}
      summary={
        <>
          The standing picture for {humanise(business.category_key)} in{" "}
          {humanise(business.city_key)}: {live.length} live indicator
          {live.length === 1 ? "" : "s"}, {countOf(feed.total, "matched item")} collected to date,
          and a monitoring configuration
          {config ? ` at version ${config.version}` : " not yet generated"}.
        </>
      }
    >
      <ReportSection
        heading="Measured indicators"
        count={live.length}
        empty="No indicator for this industry has a stored observation yet."
      >
        <IndicatorTable indicators={live} />
      </ReportSection>

      {watch ? (
        <>
          <ReportSection heading="What is being monitored" count={1}>
            <p className="text-[13px] leading-relaxed">{watch.summary}</p>
            <Note className="mt-2">
              Refreshed every {watch.monitoring_frequency_hours} hours.{" "}
              {watch.monitoring_frequency_reason}
            </Note>
          </ReportSection>

          <ReportSection
            heading="Risks the platform watches for"
            count={watch.threats.length}
            empty="No specific risk was named in the configuration."
          >
            <ul>
              {watch.threats.map((item) => (
                <ReportEntry key={item.name} title={item.name}>
                  {item.reason}
                </ReportEntry>
              ))}
            </ul>
          </ReportSection>

          <ReportSection
            heading="Opportunities the platform watches for"
            count={watch.opportunities.length}
            empty="No specific opportunity was named in the configuration."
          >
            <ul>
              {watch.opportunities.map((item) => (
                <ReportEntry key={item.name} title={item.name}>
                  {item.reason}
                </ReportEntry>
              ))}
            </ul>
          </ReportSection>

          <ReportSection
            heading="Regulatory areas followed"
            count={watch.regulatory_changes.length}
            empty="No regulator or regulatory area was named in the configuration."
          >
            <ul>
              {watch.regulatory_changes.map((item) => (
                <ReportEntry key={item.name} title={item.name}>
                  {item.reason}
                </ReportEntry>
              ))}
            </ul>
          </ReportSection>
        </>
      ) : (
        <ReportSection heading="What is being monitored" count={0}>
          <span />
        </ReportSection>
      )}

      <ReportSection
        heading="Collection coverage"
        hint="How much the platform has read on this industry's behalf."
        count={1}
      >
        <ReportFigures
          figures={[
            {
              label: "Articles",
              value: (dashboard?.articles_collected ?? 0).toLocaleString("en-PK"),
              note: "collected in total",
            },
            { label: "Matched", value: feed.total, note: "reached your business" },
            {
              label: "Indicators",
              value: `${live.length}/${indicators.length}`,
              note: "live of configured",
            },
            {
              label: "Last run",
              value: dashboard?.last_collection_at
                ? formatDayMonth(dashboard.last_collection_at)
                : "never",
              note: "most recent collection",
            },
          ]}
        />
      </ReportSection>
    </ReportDocument>
  );
}

/* --- Social -------------------------------------------------------------- */

function SocialReport({ spec }: { spec: ReportSpec }) {
  const frame = useFrame(spec);
  const { business, socialStatus } = useWorkspace();

  const data = useAsync(
    () =>
      Promise.all([
        socialApi.feed({ limit: 100, since_days: spec.windowDays }),
        socialApi.trends(spec.windowDays),
        socialReports.events(),
      ]),
    [business.id, spec.kind],
  );

  if (!data.data) return <SkeletonCards count={3} lines={4} />;
  const [feed, trends, events] = data.data;

  const unavailable = (socialStatus?.platforms ?? []).filter(
    (platform) => !platform.collectable,
  );
  const hasDaily = trends.sentiment_by_day.some(
    (point) =>
      point.positive + point.negative + point.mixed + point.neutral + point.unclear > 0,
  );

  return (
    <ReportDocument
      title={spec.title}
      business={frame.business}
      period={frame.period}
      summary={
        <>
          {countOf(feed.total, "finding")} were written from the public sources we are permitted
          to read in this period, across {countOf(trends.by_platform.length, "platform")}.{" "}
          {unavailable.length} further platform{unavailable.length === 1 ? "" : "s"} prohibit
          automated collection in their terms and were not read at all.
        </>
      }
      footnote="No engagement data is collected from any source — no likes, shares, views or follower counts appear in this report because no permitted source publishes them. Excerpts are the bounded text the platform stored under each source's terms."
    >
      {hasDaily ? (
        <ReportSection
          heading="How posts read, day by day"
          hint="Counts of findings per day, split by how each read."
          count={trends.sentiment_by_day.length}
        >
          <StackedBars
            height={110}
            unit="posts"
            dateLabels
            layers={[
              { key: "positive", label: "positive", colour: "var(--color-good)" },
              { key: "negative", label: "negative", colour: "var(--color-critical)" },
              { key: "mixed", label: "mixed", colour: "var(--color-serious)" },
              { key: "neither", label: "neither", colour: "var(--color-grid)" },
            ]}
            columns={trends.sentiment_by_day.map((point) => ({
              key: point.day,
              values: {
                positive: point.positive,
                negative: point.negative,
                mixed: point.mixed,
                neither: point.neutral + point.unclear,
              },
            }))}
          />
        </ReportSection>
      ) : null}

      <ReportSection
        heading="Grouped developments"
        hint="Several posts about one development, with the dates kept."
        count={events.length}
        empty="No development in this period drew more than isolated mentions."
      >
        <ul>
          {events.map((event) => (
            <ReportEntry
              key={event.id}
              title={event.title}
              tag={
                <Badge
                  tone={
                    event.stance === "threat"
                      ? "critical"
                      : event.stance === "opportunity"
                        ? "good"
                        : "neutral"
                  }
                  solid
                >
                  {event.stance}
                </Badge>
              }
              meta={`${countOf(event.finding_count, "post")} · ${formatDate(event.first_seen)} to ${formatDate(event.last_seen)}`}
            >
              {event.summary}
            </ReportEntry>
          ))}
        </ul>
      </ReportSection>

      <ReportSection
        heading="Individual findings"
        count={feed.items.length}
        empty="The sources we are permitted to read carried nothing about your market in this period."
      >
        <ul>
          {feed.items.slice(0, 20).map((finding) => (
            <ReportEntry
              key={finding.id}
              title={finding.facts.title}
              tag={<Tag>{finding.facts.platform}</Tag>}
              meta={
                <>
                  {finding.facts.author_handle
                    ? `@${finding.facts.author_handle}`
                    : (finding.facts.author_name ?? "unknown author")}{" "}
                  · {formatDate(finding.facts.posted_at)} ·{" "}
                  <SourceLink href={finding.facts.source_url}>
                    {hostOf(finding.facts.source_url)}
                  </SourceLink>
                </>
              }
            >
              {finding.interpretation.summary}
            </ReportEntry>
          ))}
        </ul>
      </ReportSection>

      <ReportSection
        heading="What could not be read"
        hint="Platforms whose terms prohibit automated collection. Listed so an empty section above is readable."
        count={unavailable.length}
        empty="Every configured platform could be collected."
      >
        <ul>
          {unavailable.map((platform) => (
            <ReportEntry key={platform.key} title={platform.label}>
              {platform.unavailable_reason ?? platform.limitations}
            </ReportEntry>
          ))}
        </ul>
      </ReportSection>
    </ReportDocument>
  );
}

/* --- Projects ------------------------------------------------------------ */

function ProjectsReport({ spec }: { spec: ReportSpec }) {
  const frame = useFrame(spec);
  const { business, projectSummary } = useWorkspace();

  const data = useAsync(() => projectsApi.list({ limit: 100 }), [business.id, spec.kind]);

  if (!data.data) return <SkeletonCards count={3} lines={5} />;

  const items = data.data.items.filter((entry) =>
    inWindow(entry.project.announced_on ?? entry.project.created_at, spec.windowDays),
  );
  const opportunities = items.filter((entry) => entry.impact?.impact === "positive");
  const threats = items.filter((entry) => entry.impact?.impact === "negative");
  const unassessed = items.filter((entry) => !entry.impact);

  return (
    <ReportDocument
      title={spec.title}
      business={frame.business}
      period={frame.period}
      summary={
        <>
          {countOf(items.length, "announcement")} in this period, of which{" "}
          {opportunities.length} were assessed as an opportunity for {business.name},{" "}
          {threats.length} as a threat, and {unassessed.length} have not been assessed yet.
          {projectSummary
            ? ` ${projectSummary.total} announcements are held in total.`
            : ""}
        </>
      }
      footnote="Values are shown only where the source published one; nothing is estimated. The announcement is shared public information, the assessment attached to each is a model's reading of it for this business."
    >
      <ReportSection
        heading="Opportunities"
        hint="Announcements assessed as positive for your business, with the reasoning given."
        count={opportunities.length}
        empty="No announcement in this period was assessed as an opportunity."
      >
        <ul>
          {opportunities.map((entry) => (
            <ProjectEntry key={entry.project.id} entry={entry} />
          ))}
        </ul>
      </ReportSection>

      <ReportSection
        heading="Threats"
        count={threats.length}
        empty="No announcement in this period was assessed as a threat."
      >
        <ul>
          {threats.map((entry) => (
            <ProjectEntry key={entry.project.id} entry={entry} />
          ))}
        </ul>
      </ReportSection>

      <ReportSection
        heading="Awaiting assessment"
        hint="Collected and stored; the reading is written on the next monitoring run."
        count={unassessed.length}
        empty="Every announcement in this period has been assessed."
      >
        <ul>
          {unassessed.map((entry) => (
            <ReportEntry
              key={entry.project.id}
              title={entry.project.title}
              tag={<Tag>{humanise(entry.project.status)}</Tag>}
              meta={`${entry.project.organisation ?? entry.project.source_name} · ${formatDate(entry.project.announced_on)}`}
            >
              {entry.project.summary}
            </ReportEntry>
          ))}
        </ul>
      </ReportSection>
    </ReportDocument>
  );
}

function ProjectEntry({
  entry,
}: {
  entry: { project: ProjectRow; impact: ImpactRow | null };
}) {
  const { project, impact } = entry;
  return (
    <ReportEntry
      title={project.title}
      tag={<Tag>{humanise(project.status)}</Tag>}
      meta={
        <>
          {project.organisation ?? project.source_name} · {formatDate(project.announced_on)}
          {project.city_key ? ` · ${humanise(project.city_key)}` : ""}
          {project.investment_amount !== null
            ? ` · ${moneyShort(project.investment_amount, project.investment_currency ?? "PKR")}`
            : project.investment_text
              ? ` · ${project.investment_text}`
              : ""}{" "}
          · <SourceLink href={project.source_url}>{hostOf(project.source_url)}</SourceLink>
        </>
      }
    >
      <p>{impact ? impact.reasoning : project.summary}</p>
      {impact && impact.opportunities.length > 0 ? (
        <p className="mt-1">
          <span className="font-semibold">Opportunities: </span>
          {impact.opportunities.join("; ")}
        </p>
      ) : null}
      {impact && impact.risks.length > 0 ? (
        <p className="mt-1">
          <span className="font-semibold">Risks: </span>
          {impact.risks.join("; ")}
        </p>
      ) : null}
      {impact && impact.recommended_actions.length > 0 ? (
        <p className="mt-1">
          <span className="font-semibold">Recommended: </span>
          {impact.recommended_actions.map((action) => action.action).join("; ")}
        </p>
      ) : null}
    </ReportEntry>
  );
}

type ProjectRow = import("@/lib/api").Project;
type ImpactRow = import("@/lib/api").ProjectImpact;

/* --- Prices -------------------------------------------------------------- */

function PricesReport({ spec }: { spec: ReportSpec }) {
  const frame = useFrame(spec);
  const { business, priceOverview } = useWorkspace();

  const data = useAsync(() => pricesApi.list({ limit: 200 }), [business.id, spec.kind]);

  if (!data.data) return <SkeletonCards count={3} lines={5} />;

  const moved = data.data.items.filter(
    (row) => row.latest.percent_change !== null && row.latest.movement !== "unchanged",
  );
  const up = moved.filter((row) => row.latest.movement === "increased");
  const down = moved.filter((row) => row.latest.movement === "decreased");
  const summary = priceOverview?.summary;

  return (
    <ReportDocument
      title={spec.title}
      business={frame.business}
      period={frame.period}
      summary={
        <>
          {countOf(data.data.total, "product")} are tracked.{" "}
          {up.length} rose and {down.length} fell against their previous stored reading.
          {summary?.last_collected_at
            ? ` Rates were last read ${formatDate(summary.last_collected_at)}.`
            : " No reading has been collected yet."}
        </>
      }
      footnote="Each row is the latest stored observation for that product, against the one before it. Readings of different kinds — a mill's list rate, an observed market band, a government schedule — are never averaged together, and no figure is interpolated between observations."
    >
      <ReportSection heading="Summary" count={1}>
        <ReportFigures
          figures={[
            { label: "Tracked", value: summary?.products ?? data.data.total },
            { label: "Increased", value: up.length, note: "against previous reading" },
            { label: "Decreased", value: down.length, note: "against previous reading" },
            {
              label: "Observations",
              value: (summary?.observations ?? 0).toLocaleString("en-PK"),
              note: "stored in total",
            },
          ]}
        />
      </ReportSection>

      <ReportSection
        heading="Increases"
        count={up.length}
        empty="No tracked product rose against its previous stored reading."
      >
        <PriceTable
          rows={[...up].sort(
            (a, b) => (b.latest.percent_change ?? 0) - (a.latest.percent_change ?? 0),
          )}
        />
      </ReportSection>

      <ReportSection
        heading="Decreases"
        count={down.length}
        empty="No tracked product fell against its previous stored reading."
      >
        <PriceTable
          rows={[...down].sort(
            (a, b) => (a.latest.percent_change ?? 0) - (b.latest.percent_change ?? 0),
          )}
        />
      </ReportSection>

      <ReportSection
        heading="Holding"
        hint="Tracked products whose latest reading matched the previous one, or that have only one reading."
        count={data.data.items.length - moved.length}
        empty="Every tracked product moved in this period."
      >
        <p className="text-[13px] leading-relaxed">
          {data.data.items
            .filter((row) => !moved.includes(row))
            .map((row) => row.product.name)
            .join(", ")}
        </p>
      </ReportSection>
    </ReportDocument>
  );
}

/* --- Shared tables ------------------------------------------------------- */

function PriceTable({ rows }: { rows: import("@/lib/api").PriceRow[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[12px]">
        <thead>
          <tr style={{ borderBottom: "1px solid var(--color-hairline)" }}>
            <th className="table-head">Product</th>
            <th className="table-head">Location</th>
            <th className="table-head text-right">Latest</th>
            <th className="table-head text-right">Previous</th>
            <th className="table-head text-right">Change</th>
            <th className="table-head">Source</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.product.id} style={{ borderBottom: "1px solid var(--color-hairline)" }}>
              <td className="px-4 py-2.5">
                <span className="font-medium">{row.product.name}</span>
                {row.product.brand ? (
                  <span style={{ color: "var(--color-ink-muted)" }}> · {row.product.brand}</span>
                ) : null}
                <span className="block text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                  per {row.product.unit}
                </span>
              </td>
              <td className="px-4 py-2.5 capitalize" style={{ color: "var(--color-ink-muted)" }}>
                {row.product.city}
              </td>
              <td className="tnum px-4 py-2.5 text-right font-semibold">
                {money(row.latest.price, row.latest.currency)}
              </td>
              <td className="tnum px-4 py-2.5 text-right">
                {row.latest.previous_price !== null
                  ? money(row.latest.previous_price, row.latest.currency)
                  : "—"}
              </td>
              <td
                className="tnum px-4 py-2.5 text-right font-semibold"
                style={{
                  color:
                    row.latest.movement === "increased"
                      ? "var(--color-critical-ink)"
                      : row.latest.movement === "decreased"
                        ? "var(--color-good-ink)"
                        : "var(--color-ink-muted)",
                }}
              >
                {row.latest.percent_change !== null
                  ? percent(row.latest.percent_change)
                  : "new"}
              </td>
              <td className="px-4 py-2.5" style={{ color: "var(--color-ink-muted)" }}>
                {row.latest.source_name}
                <span className="block text-[11px]">{formatDayMonth(row.latest.collected_at)}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function IndicatorTable({ indicators }: { indicators: Indicator[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[12px]">
        <thead>
          <tr style={{ borderBottom: "1px solid var(--color-hairline)" }}>
            <th className="table-head">Indicator</th>
            <th className="table-head text-right">Latest</th>
            <th className="table-head text-right">Change</th>
            <th className="table-head text-right">Points</th>
            <th className="table-head">Source</th>
          </tr>
        </thead>
        <tbody>
          {indicators.map((indicator) => (
            <tr key={indicator.key} style={{ borderBottom: "1px solid var(--color-hairline)" }}>
              <td className="px-4 py-2.5">
                <span className="font-medium">{indicator.label}</span>
                <span className="block text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                  {indicator.unit}
                </span>
              </td>
              <td className="tnum px-4 py-2.5 text-right font-semibold">
                {decimal(indicator.latest?.value ?? null)}
              </td>
              <td className="tnum px-4 py-2.5 text-right">
                {indicator.change_percent !== null ? percent(indicator.change_percent, 2) : "—"}
              </td>
              <td className="tnum px-4 py-2.5 text-right">{indicator.series.length}</td>
              <td className="px-4 py-2.5" style={{ color: "var(--color-ink-muted)" }}>
                {indicator.source_name}
                <span className="block text-[11px]">
                  updated {formatDate(indicator.last_updated)}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
