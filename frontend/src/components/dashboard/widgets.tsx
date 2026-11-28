"use client";

import Link from "next/link";

import { BarChart } from "@/components/charts/bar-chart";
import { MiniBars, Sparkline } from "@/components/charts/sparkline";
import { FindingCard } from "@/components/findings";
import {
  CATEGORY_COLOUR,
  CATEGORY_LABELS,
  CATEGORY_SLOT,
  IndicatorCard,
  InsightCard,
} from "@/components/intelligence";
import { SocialCard } from "@/components/social";
import { MovementTag } from "@/components/prices";
import {
  IconAlerts,
  IconChevronRight,
  IconMarket,
  IconPrices,
  IconProjects,
  IconSocial,
  IconSparkle,
} from "@/components/icons";
import {
  Badge,
  EmptyState,
  Note,
  Panel,
  SectionHeading,
  Stat,
  Swatch,
  Tag,
} from "@/components/ui";
import { ALERT_KIND_LABEL, type Alert } from "@/lib/alerts";
import { countOf, formatDate, humanise, money, relativeTime } from "@/lib/format";
import type {
  CompetitorActivity,
  Dashboard,
  Finding,
  FeedItem,
  Indicator,
  PriceOverview,
  ProjectSummary,
  ProjectWithImpact,
  SocialFinding,
  SocialStatus,
} from "@/lib/api";

/* --- Coverage ----------------------------------------------------------- */

/**
 * How much the product knows, before anything it concluded.
 *
 * This row is first on the page on purpose. A reader has to be able to see
 * that 812 articles were collected and 3 matched before they can weigh "3
 * things happened this week" — the same three items mean something
 * different if nothing was collected at all.
 */
export function CoverageRow({
  dashboard,
  alertCount,
}: {
  dashboard: Dashboard;
  alertCount: number;
}) {
  // `insights_available` is the platform-wide pool, identical for every
  // tenant — captioning it "matched to you" would inflate a reader's sense
  // of coverage by two orders of magnitude. What actually reached this
  // business is the sum of its own per-category counts.
  const matched = dashboard.counts_by_category.reduce(
    (sum, entry) => sum + entry.count,
    0,
  );

  return (
    <div className="stagger grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
      <Stat
        label="Needs attention"
        value={alertCount}
        icon={<IconAlerts size={15} />}
        href="/alerts"
        caption={
          alertCount === 0
            ? "nothing has crossed your thresholds"
            : "high-impact items awaiting a decision"
        }
      />
      <Stat
        label="Unread"
        value={dashboard.unread_count}
        icon={<IconMarket size={15} />}
        href="/intelligence"
        caption={`${countOf(matched, "item")} matched to you, from ${countOf(
          dashboard.insights_available,
          "insight",
        )} collected platform-wide`}
      />
      <Stat
        label="Articles collected"
        value={dashboard.articles_collected.toLocaleString("en-PK")}
        caption={
          dashboard.last_collection_at
            ? `last collection ${relativeTime(dashboard.last_collection_at)}`
            : "no collection has run yet"
        }
      />
      <Stat
        label="Live indicators"
        value={dashboard.live_indicator_count}
        href="/trends"
        caption={
          dashboard.pending_indicator_count > 0
            ? `${dashboard.pending_indicator_count} awaiting a collector`
            : "all configured series are collecting"
        }
      />
    </div>
  );
}

/* --- Needs attention ---------------------------------------------------- */

const SEVERITY_TONE = { critical: "critical", high: "serious", medium: "neutral" } as const;

export function AttentionWidget({ alerts }: { alerts: Alert[] }) {
  const top = alerts.slice(0, 5);

  return (
    <Panel
      title="Needs attention"
      hint="Everything that crossed a threshold you set, newest and most severe first."
      action={
        <Link href="/alerts" className="link text-[12px] font-medium">
          All alerts
        </Link>
      }
      bodyClassName="mt-3"
    >
      {top.length === 0 ? (
        <Note>
          Nothing collected has crossed your alert thresholds in the last 30 days. Alerts are
          raised from stored observations, so quiet here means quiet in the data rather than a
          gap in monitoring.
        </Note>
      ) : (
        <ul className="space-y-2">
          {top.map((alert) => (
            <li key={alert.id}>
              <Link
                href={alert.href}
                className="group block rounded-lg border p-3 transition-colors hover:border-[var(--color-hairline-strong)]"
                style={{ borderColor: "var(--color-hairline)" }}
              >
                <span className="flex flex-wrap items-center gap-2">
                  <Badge tone={SEVERITY_TONE[alert.severity]} solid>
                    {ALERT_KIND_LABEL[alert.kind]}
                  </Badge>
                  <span
                    className="ml-auto shrink-0 text-[11px]"
                    style={{ color: "var(--color-ink-muted)" }}
                  >
                    {relativeTime(alert.at)}
                  </span>
                </span>
                <span className="mt-1.5 flex items-start gap-2">
                  <span className="min-w-0 flex-1">
                    <span className="block text-[13px] leading-snug font-semibold">
                      {alert.title}
                    </span>
                    <span
                      className="mt-0.5 block line-clamp-2 text-[12px] leading-relaxed"
                      style={{ color: "var(--color-ink-muted)" }}
                    >
                      {alert.detail}
                    </span>
                  </span>
                  <IconChevronRight
                    size={14}
                    className="mt-0.5 shrink-0 opacity-0 transition-opacity group-hover:opacity-60"
                  />
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/* --- Intelligence mix --------------------------------------------------- */

export function CategoryMixWidget({ dashboard }: { dashboard: Dashboard }) {
  const data = [...dashboard.counts_by_category]
    .sort((a, b) => b.count - a.count)
    .map((entry) => ({
      key: entry.category,
      label: CATEGORY_LABELS[entry.category] ?? entry.category,
      value: entry.count,
      slot: CATEGORY_SLOT[entry.category] ?? 7,
    }));

  if (data.length === 0) return null;

  return (
    <Panel
      title="What has matched you"
      hint="Insights currently matched to your profile, by kind."
      bodyClassName="mt-3"
    >
      <BarChart unit="insights" data={data} />
    </Panel>
  );
}

/* --- AI findings -------------------------------------------------------- */

export function FindingsWidget({
  findings,
  total,
  lastRunNote,
}: {
  findings: Finding[];
  total: number;
  lastRunNote: string | null;
}) {
  return (
    <section>
      <SectionHeading
        title={
          <span className="inline-flex items-center gap-1.5">
            <IconSparkle size={14} />
            Written for your business
          </span>
        }
        hint="Developments the monitoring agent judged relevant to you specifically."
        href="/intelligence?tab=findings"
        hrefLabel={total > findings.length ? `All ${total}` : "View all"}
      />
      {findings.length > 0 ? (
        <div className="stagger space-y-2.5">
          {findings.map((finding) => (
            <FindingCard key={finding.id} finding={finding} />
          ))}
        </div>
      ) : (
        <div className="card px-4 py-3.5">
          <Note>
            The monitoring agent has not found anything affecting your business yet.
            {lastRunNote ? ` Last run: ${lastRunNote}.` : ""}
          </Note>
        </div>
      )}
    </section>
  );
}

/* --- Projects ----------------------------------------------------------- */

const PROJECT_IMPACT_TONE = {
  positive: "good",
  negative: "critical",
  mixed: "serious",
  neutral: "neutral",
} as const;

export function ProjectsWidget({
  summary,
  top,
}: {
  summary: ProjectSummary;
  top: ProjectWithImpact[];
}) {
  return (
    <Panel
      title={
        <span className="inline-flex items-center gap-1.5">
          <IconProjects size={14} />
          Projects and tenders
        </span>
      }
      hint={`${countOf(summary.total, "announcement")} collected · ${summary.assessed} assessed against your profile.`}
      action={
        <Link href="/projects" className="link text-[12px] font-medium">
          View all
        </Link>
      }
      bodyClassName="mt-3"
    >
      <div className="mb-3 grid grid-cols-3 gap-2">
        <MiniFigure label="Opportunities" value={summary.opportunities} tone="good" />
        <MiniFigure label="Threats" value={summary.threats} tone="critical" />
        <MiniFigure label="Mixed" value={summary.mixed} tone="serious" />
      </div>

      {top.length === 0 ? (
        <Note>No announcements have been collected for your industry yet.</Note>
      ) : (
        <ul className="-mx-5 -mb-5">
          {top.map((item) => (
            <li
              key={item.project.id}
              className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t px-5 py-2.5"
              style={{ borderColor: "var(--color-hairline)" }}
            >
              <span className="min-w-0 flex-1 truncate text-[13px]">{item.project.title}</span>
              <Tag>{humanise(item.project.status)}</Tag>
              {item.impact ? (
                <Badge tone={PROJECT_IMPACT_TONE[item.impact.impact]}>
                  {item.impact.impact}
                </Badge>
              ) : (
                <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                  not assessed
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function MiniFigure({
  label,
  value,
  tone,
}: {
  label: string;
  value: number;
  tone: "good" | "critical" | "serious";
}) {
  const ink =
    tone === "good"
      ? "var(--color-good-ink)"
      : tone === "critical"
        ? "var(--color-critical-ink)"
        : "var(--color-serious-ink)";

  return (
    <div
      className="rounded-lg px-2.5 py-2"
      style={{ backgroundColor: "var(--color-sunken)" }}
    >
      <p className="tnum text-[20px] leading-none font-semibold" style={{ color: ink }}>
        {value}
      </p>
      <p className="mt-1 text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
        {label}
      </p>
    </div>
  );
}

/* --- Prices ------------------------------------------------------------- */

export function PricesWidget({ overview }: { overview: PriceOverview }) {
  const movers = [...overview.top_increases, ...overview.top_decreases]
    .filter((row) => row.latest.percent_change !== null)
    .sort(
      (a, b) =>
        Math.abs(b.latest.percent_change ?? 0) - Math.abs(a.latest.percent_change ?? 0),
    )
    .slice(0, 5);

  return (
    <Panel
      title={
        <span className="inline-flex items-center gap-1.5">
          <IconPrices size={14} />
          Input costs
        </span>
      }
      hint={
        overview.summary.last_collected_at
          ? `${countOf(overview.summary.products, "product")} tracked · last read ${relativeTime(overview.summary.last_collected_at)}.`
          : `${countOf(overview.summary.products, "product")} tracked · no reading collected yet.`
      }
      action={
        <Link href="/prices" className="link text-[12px] font-medium">
          All prices
        </Link>
      }
      bodyClassName="mt-3"
    >
      <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
        <span style={{ color: "var(--color-critical-ink)" }}>
          <span className="tnum font-semibold">{overview.summary.increased}</span> up
        </span>
        <span style={{ color: "var(--color-good-ink)" }}>
          <span className="tnum font-semibold">{overview.summary.decreased}</span> down
        </span>
        <span style={{ color: "var(--color-ink-muted)" }}>
          <span className="tnum font-semibold">{overview.summary.unchanged}</span> holding
        </span>
        {/* Shown only when it is not zero. Three zeroes and nothing else
            reads as a broken panel; "73 newly tracked" reads as a product
            that has collected once and not yet twice. */}
        {overview.summary.new_record > 0 ? (
          <span style={{ color: "var(--color-ink-muted)" }}>
            <span className="tnum font-semibold">{overview.summary.new_record}</span> newly tracked
          </span>
        ) : null}
      </div>

      {movers.length === 0 ? (
        <>
          <Note>
            Nothing has moved yet: every tracked product has a single stored reading, and a
            movement needs two. These are the most recent.
          </Note>
          <ul className="-mx-5 -mb-5 mt-3">
            {overview.recently_updated.slice(0, 4).map((row) => (
              <li
                key={row.product.id}
                className="flex items-baseline gap-3 border-t px-5 py-2.5"
                style={{ borderColor: "var(--color-hairline)" }}
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px]">{row.product.name}</span>
                  <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                    {row.product.city}
                    {row.product.brand ? ` · ${row.product.brand}` : ""}
                  </span>
                </span>
                <span className="tnum shrink-0 text-right text-[12px]">
                  {money(row.latest.price, row.latest.currency)}
                </span>
                <span
                  className="w-20 shrink-0 text-right text-[11px]"
                  style={{ color: "var(--color-ink-muted)" }}
                >
                  per {row.product.unit}
                </span>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <ul className="-mx-5 -mb-5">
          {movers.map((row) => (
            <li
              key={row.product.id}
              className="flex items-baseline gap-3 border-t px-5 py-2.5"
              style={{ borderColor: "var(--color-hairline)" }}
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[13px]">{row.product.name}</span>
                <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                  {row.product.city}
                  {row.product.brand ? ` · ${row.product.brand}` : ""}
                </span>
              </span>
              <span className="tnum shrink-0 text-right text-[12px]">
                {money(row.latest.price, row.latest.currency)}
              </span>
              <span className="w-20 shrink-0 text-right">
                <MovementTag observation={row.latest} showWord={false} />
              </span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/* --- Market indicators -------------------------------------------------- */

export function IndicatorsWidget({ indicators }: { indicators: Indicator[] }) {
  const live = indicators.filter((indicator) => indicator.is_live && indicator.latest);
  if (live.length === 0) return null;

  const [headline, ...rest] = live;

  return (
    <div className="space-y-2.5">
      <IndicatorCard indicator={headline} />
      {rest.length > 0 ? (
        <Panel title="Other indicators" bodyClassName="mt-3" >
          <ul className="space-y-2.5">
            {rest.slice(0, 4).map((indicator) => (
              <li key={indicator.key} className="flex items-center gap-3">
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[12px] font-medium">
                    {indicator.label}
                  </span>
                  <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                    {indicator.unit}
                  </span>
                </span>
                <Sparkline values={indicator.series.map((point) => point.value)} width={56} />
                <span className="tnum w-16 shrink-0 text-right text-[12px] font-semibold">
                  {indicator.latest?.value.toLocaleString("en-PK", {
                    maximumFractionDigits: 2,
                  })}
                </span>
              </li>
            ))}
          </ul>
          <Link href="/trends" className="link mt-3 block text-[12px] font-medium">
            Industry trends
          </Link>
        </Panel>
      ) : null}
    </div>
  );
}

/* --- Competitors -------------------------------------------------------- */

export function CompetitorsWidget({ activity }: { activity: CompetitorActivity[] }) {
  const rows = activity.filter((item) => item.findings > 0).slice(0, 5);
  if (rows.length === 0) return null;

  return (
    <Panel
      title="Competitor activity"
      hint="Posts and articles naming a competitor you track, by week."
      action={
        <Link href="/competitors" className="link text-[12px] font-medium">
          View all
        </Link>
      }
      bodyClassName="mt-3"
    >
      <ul className="space-y-2.5">
        {rows.map((item) => (
          <li key={item.name} className="flex items-center gap-3">
            <span className="min-w-0 flex-1 truncate text-[12px] font-medium">{item.name}</span>
            <MiniBars
              values={item.weekly}
              width={60}
              height={18}
              titleFor={(index, value) => `week ${index + 1}: ${value}`}
            />
            <span
              className="tnum w-6 shrink-0 text-right text-[12px]"
              style={{ color: "var(--color-ink-muted)" }}
            >
              {item.findings}
            </span>
          </li>
        ))}
      </ul>
      <Note className="mt-3">
        Competitors are the ones you named. Sharing an industry does not make two firms rivals,
        so nothing here was guessed.
      </Note>
    </Panel>
  );
}

/* --- Social ------------------------------------------------------------- */

export function SocialWidget({
  status,
  findings,
}: {
  status: SocialStatus;
  findings: SocialFinding[];
}) {
  const blocked = status.platforms.filter((platform) => !platform.collectable).length;

  return (
    <section>
      <SectionHeading
        title={
          <span className="inline-flex items-center gap-1.5">
            <IconSocial size={14} />
            From social and the public web
          </span>
        }
        href="/social"
      />
      {findings.length > 0 ? (
        <div className="stagger space-y-2.5">
          {findings.map((finding) => (
            <SocialCard key={finding.id} finding={finding} />
          ))}
        </div>
      ) : (
        <div className="card px-4 py-3.5">
          <Note>
            Nothing from the {status.watches_enabled} public source(s) we are permitted to read.
            {blocked > 0
              ? ` ${blocked} other platform(s) prohibit automated collection in their terms — the social page lists each one and why.`
              : ""}
          </Note>
        </div>
      )}
    </section>
  );
}

/* --- Market feed -------------------------------------------------------- */

export function RelevantNowWidget({
  items,
  articlesCollected,
}: {
  items: FeedItem[];
  articlesCollected: number;
}) {
  return (
    <section>
      <SectionHeading
        title="Most relevant now"
        hint="Ranked by how closely each item matched your industry, inputs and regions."
        href="/intelligence"
      />
      {items.length === 0 ? (
        <EmptyState
          title="Nothing has matched your business yet"
          detail={
            articlesCollected === 0
              ? "No collection run has completed. Once sources are polled, anything relevant to your industry will appear here."
              : `${articlesCollected.toLocaleString("en-PK")} articles collected, none mentioning your industry, inputs or regions. This is what an honest empty feed looks like.`
          }
        />
      ) : (
        <div className="stagger space-y-2.5">
          {items.map((item) => (
            <InsightCard key={item.insight.id} item={item} />
          ))}
        </div>
      )}
    </section>
  );
}

/* --- Monitoring summary ------------------------------------------------- */

/** What the platform is watching, so an empty page is readable as working. */
export function WatchlistWidget({
  terms,
  frequencyHours,
  summary,
}: {
  terms: string[];
  frequencyHours: number | null;
  summary: string | null;
}) {
  if (terms.length === 0 && !summary) return null;

  return (
    <Panel
      title="What is being watched for you"
      hint={
        frequencyHours
          ? `Refreshed every ${frequencyHours} hours, from your business profile.`
          : "Derived from your business profile."
      }
      action={
        <Link href="/profile" className="link text-[12px] font-medium">
          Adjust
        </Link>
      }
      bodyClassName="mt-3"
    >
      {summary ? (
        <p className="text-[13px] leading-relaxed" style={{ color: "var(--color-ink-soft)" }}>
          {summary}
        </p>
      ) : null}
      {terms.length > 0 ? (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {terms.slice(0, 14).map((term) => (
            <Tag key={term}>{term}</Tag>
          ))}
          {terms.length > 14 ? <Tag>+{terms.length - 14} more</Tag> : null}
        </div>
      ) : null}
    </Panel>
  );
}

/* --- Shared footer note ------------------------------------------------- */

export function ProvenanceNote({ dashboard }: { dashboard: Dashboard }) {
  return (
    <p className="pt-2">
      <Note>
        Every figure on this page comes from a stored observation. Nothing is projected, filled
        in or generated to populate a chart. Collection last ran{" "}
        {dashboard.last_collection_at ? formatDate(dashboard.last_collection_at) : "never"}.
      </Note>
    </p>
  );
}

/** Used by the dashboard's section headers to colour a category dot. */
export function CategoryDot({ category }: { category: keyof typeof CATEGORY_COLOUR }) {
  return <Swatch colour={CATEGORY_COLOUR[category]} />;
}
