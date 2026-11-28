"use client";

import { useCallback, useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { BarChart } from "@/components/charts/bar-chart";
import { EmptyState } from "@/components/intelligence";
import {
  CATEGORY_LABEL,
  CompetitorActivityRow,
  PlatformNotice,
  ReportCard,
  SentimentBars,
  SocialCard,
} from "@/components/social";
import { IconExternal, IconRefresh } from "@/components/icons";
import {
  Badge,
  Banner,
  Chip,
  FilterBar,
  InfoNote,
  Note,
  Pagination,
  PageHeader,
  Panel,
  SearchInput,
  SectionHeading,
  Segmented,
  SelectField,
  SkeletonCards,
  SkeletonStats,
  Stat,
  StateView,
  Tag,
  type Option,
} from "@/components/ui";
import {
  ApiError,
  competitors as competitorsApi,
  social,
  socialReports,
  type SocialFeedFilters,
} from "@/lib/api";
import { countOf, formatDate, relativeTime } from "@/lib/format";
import { useAsync, useDebounced } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * Social intelligence.
 *
 * Built around a fact the rest of this product does not have to handle:
 * most of the platforms a business would name cannot be collected at all.
 * So "what we watch" and "what we cannot, and why" are given equal room,
 * and the sources panel is not an afterthought in a settings screen.
 *
 * Every filter on this page is a server filter — the social endpoint takes
 * all of them — so the counts shown are counts of everything stored, not of
 * a loaded window.
 */

const SENTIMENT_OPTIONS: Option[] = [
  { value: "", label: "Any sentiment" },
  { value: "positive", label: "Positive" },
  { value: "negative", label: "Negative" },
  { value: "mixed", label: "Mixed" },
  { value: "neutral", label: "Neutral" },
  { value: "unclear", label: "Unclear" },
];

const IMPACT_OPTIONS: Option[] = [
  { value: "", label: "Any impact" },
  { value: "critical", label: "Critical" },
  { value: "high", label: "High" },
  { value: "medium", label: "Medium" },
  { value: "low", label: "Low" },
];

const WINDOW_OPTIONS = [
  { value: 7, label: "7d" },
  { value: 30, label: "30d" },
  { value: 90, label: "90d" },
];

const PAGE_SIZE = 20;

export default function SocialPage() {
  return (
    <AppShell title="Social Intelligence">
      <SocialBody />
    </AppShell>
  );
}

function SocialBody() {
  const { business, socialStatus, refresh } = useWorkspace();

  const [platform, setPlatform] = useState("");
  const [category, setCategory] = useState("");
  const [sentiment, setSentiment] = useState("");
  const [impact, setImpact] = useState("");
  const [subject, setSubject] = useState("");
  const [location, setLocation] = useState("");
  const [sinceDays, setSinceDays] = useState("");
  const [competitorId, setCompetitorId] = useState("");
  const [keyword, setKeyword] = useState("");
  const [offset, setOffset] = useState(0);

  const [windowDays, setWindowDays] = useState(30);
  const [showAllSources, setShowAllSources] = useState(false);
  const [collecting, setCollecting] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const term = useDebounced(keyword.trim(), 300);

  const filters = useMemo<SocialFeedFilters>(
    () => ({
      platform: platform || undefined,
      category: category || undefined,
      sentiment: sentiment || undefined,
      impact_level: impact || undefined,
      subject: subject || undefined,
      location: location || undefined,
      competitor_id: competitorId || undefined,
      since_days: sinceDays ? Number(sinceDays) : undefined,
      keyword: term || undefined,
      limit: PAGE_SIZE,
      offset,
    }),
    [
      platform,
      category,
      sentiment,
      impact,
      subject,
      location,
      competitorId,
      sinceDays,
      term,
      offset,
    ],
  );

  // The dependency list is the primitives, not the assembled `filters`
  // object: the object is a new reference on every render and would make
  // every render a new request key.
  const feed = useAsync(() => social.feed(filters), [
    business.id,
    platform,
    category,
    sentiment,
    impact,
    subject,
    location,
    competitorId,
    sinceDays,
    term,
    offset,
  ]);
  const trends = useAsync(() => social.trends(windowDays), [business.id, windowDays]);
  const watches = useAsync(() => social.watches(), [business.id]);
  const events = useAsync(() => socialReports.events(), [business.id]);
  const rivals = useAsync(() => socialReports.competitorActivity(), [business.id]);
  // The feed filters by competitor id, which only the competitors endpoint
  // carries — the activity rollup has a name but not always an id.
  const tracked = useAsync(() => competitorsApi.list(), [business.id]);

  const status = socialStatus;
  const platforms = status?.platforms ?? [];
  const collectable = platforms.filter((item) => item.collectable);
  const unavailable = platforms.filter((item) => !item.collectable);
  const disabledWatches = (watches.data ?? []).filter((watch) => !watch.enabled);

  const activeCount = [
    platform,
    category,
    sentiment,
    impact,
    subject,
    location,
    competitorId,
    sinceDays,
    term,
  ].filter(Boolean).length;

  const clear = useCallback(() => {
    setPlatform("");
    setCategory("");
    setSentiment("");
    setImpact("");
    setSubject("");
    setLocation("");
    setCompetitorId("");
    setSinceDays("");
    setKeyword("");
    setOffset(0);
  }, []);

  async function collectNow() {
    setCollecting(true);
    setNote(null);
    try {
      const result = await social.collect();
      setNote(
        result.note ??
          `Checked ${result.watches} source(s): ${result.new_posts} new item(s), ` +
            `${result.findings_written} worth telling you about.`,
      );
      feed.reload();
      trends.reload();
      events.reload();
      refresh();
    } catch (caught) {
      setNote(
        caught instanceof ApiError ? caught.message : "Collection could not run just now.",
      );
    } finally {
      setCollecting(false);
    }
  }

  function dismissFinding(id: string) {
    feed.set((current) =>
      current ? { ...current, items: current.items.filter((item) => item.id !== id) } : current,
    );
    void social.dismiss(id).catch(() => feed.reload());
  }

  function dismissReport(id: string) {
    events.set((current) => (current ?? []).filter((item) => item.id !== id));
    void socialReports.dismissEvent(id).catch(() => events.reload());
  }

  const platformOptions: Option[] = [
    { value: "", label: "All platforms" },
    ...collectable.map((item) => ({ value: item.key, label: item.label })),
  ];

  const categoryOptions: Option[] = [
    { value: "", label: "All categories" },
    ...(trends.data?.by_category ?? []).map((item) => ({
      value: item.key,
      label: `${CATEGORY_LABEL[item.key] ?? item.label} (${item.count})`,
    })),
  ];

  const competitorOptions: Option[] = [
    { value: "", label: "All competitors" },
    ...(tracked.data ?? []).map((item) => ({ value: item.id, label: item.name })),
  ];

  const locationOptions: Option[] = [
    { value: "", label: "All locations" },
    ...[
      ...new Set(
        (feed.data?.items ?? [])
          .map((item) => item.interpretation.location)
          .filter((value): value is string => Boolean(value)),
      ),
    ]
      .sort()
      .map((value) => ({ value, label: value })),
  ];

  const hasTrendData = (trends.data?.sentiment_by_day ?? []).some(
    (point) =>
      point.positive + point.negative + point.mixed + point.neutral + point.unclear > 0,
  );

  return (
    <>
      <PageHeader
        title="Social Intelligence"
        description="Public posts about your market, and an honest account of what cannot be read."
        actions={
          <button
            type="button"
            onClick={() => void collectNow()}
            disabled={collecting}
            className="btn-ghost btn-sm"
          >
            <IconRefresh size={13} className={collecting ? "animate-spin" : ""} />
            {collecting ? "Collecting…" : "Collect now"}
          </button>
        }
      />

      {note ? <Banner onDismiss={() => setNote(null)}>{note}</Banner> : null}

      {!status ? (
        <SkeletonStats />
      ) : (
        <div className="stagger grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
          <Stat
            label="Findings"
            value={status.findings_total}
            caption={`${status.unread_findings} unread`}
          />
          <Stat
            label="Sources watched"
            value={status.watches_enabled}
            caption={
              status.watches_disabled > 0
                ? `${status.watches_disabled} disabled by a platform`
                : "all active"
            }
          />
          <Stat
            label="Items collected"
            value={status.posts_collected}
            caption={
              status.last_collection_at
                ? `last ${relativeTime(status.last_collection_at)}`
                : "never collected"
            }
          />
          <Stat
            label="Platforms readable"
            value={`${collectable.length}/${platforms.length}`}
            caption="the rest prohibit automated access"
          />
        </div>
      )}

      {/* Sources first. On this page it is the most important thing on it. */}
      <section className="mt-6">
        <SectionHeading
          title="Where this comes from"
          hint="A source that cannot be read legally is shown as unavailable, never as an empty feed."
          action={
            <button
              type="button"
              onClick={() => setShowAllSources((open) => !open)}
              className="link text-[12px] font-medium"
            >
              {showAllSources ? "Show readable only" : `Show all ${platforms.length}`}
            </button>
          }
        />
        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {(showAllSources ? platforms : collectable).map((item) => (
            <PlatformNotice key={item.key} platform={item} />
          ))}
        </div>

        {!showAllSources && unavailable.length > 0 ? (
          <Note className="mt-2">
            {unavailable.length} other platform(s) prohibit automated collection in their terms.
            We do not scrape them. Open &ldquo;Show all&rdquo; for each one and why.
          </Note>
        ) : null}
        {status && !status.search_provider_configured ? (
          <div className="mt-2.5">
            <InfoNote>
              Search-engine discovery is off: it needs a licensed search index, because querying
              Google or Bing automatically breaches their terms.
            </InfoNote>
          </div>
        ) : null}
      </section>

      {disabledWatches.length > 0 ? (
        <div className="mt-5">
          <Panel
            title="Sources that stopped"
            hint="A platform declined, so we stopped asking. Nothing is retried in the background."
          >
            <ul className="space-y-1.5">
              {disabledWatches.map((watch) => (
                <li key={watch.id} className="text-[12px]">
                  <span className="font-medium">{watch.label}</span>{" "}
                  <span style={{ color: "var(--color-ink-muted)" }}>
                    ({watch.platform}) &mdash; {watch.disabled_reason}
                  </span>
                </li>
              ))}
            </ul>
          </Panel>
        </div>
      ) : null}

      {/* Trends only where enough has actually been collected to plot. */}
      {hasTrendData ? (
        <div className="mt-5 grid items-start gap-2.5 lg:grid-cols-2">
          <Panel
            title="How posts read, day by day"
            hint="Counts of findings, not of likes or shares — no permitted source publishes those."
            action={
              <Segmented
                size="sm"
                label="Window"
                value={windowDays}
                onChange={setWindowDays}
                options={WINDOW_OPTIONS}
              />
            }
          >
            <SentimentBars points={trends.data?.sentiment_by_day ?? []} />
          </Panel>

          <Panel title="Where it came from" hint="Findings per platform in the same window.">
            <BarChart
              unit="findings"
              data={(trends.data?.by_platform ?? []).map((item, index) => ({
                key: item.key,
                label: item.label,
                value: item.count,
                slot: index,
              }))}
            />
          </Panel>
        </div>
      ) : trends.status === "ready" && (status?.posts_collected ?? 0) > 0 ? (
        <div className="mt-5">
          <InfoNote>
            Not enough findings in the last {windowDays} days to draw a trend. Charts appear here
            once there are daily counts to compare rather than a single point.
          </InfoNote>
        </div>
      ) : null}

      {(trends.data?.emerging_subjects.length ?? 0) > 0 ||
      (trends.data?.by_subject.length ?? 0) > 0 ? (
        <div className="mt-5">
          <Panel title="Topics" hint="What the collected posts were about. Click one to filter.">
            {(trends.data?.emerging_subjects.length ?? 0) > 0 ? (
              <div className="mb-3">
                <p className="label mb-1.5">Emerging</p>
                <div className="flex flex-wrap gap-1.5">
                  {trends.data?.emerging_subjects.map((item) => (
                    <Badge key={item.key} tone="accent" solid>
                      {item.label} +{item.count}
                    </Badge>
                  ))}
                </div>
              </div>
            ) : null}
            <div className="flex flex-wrap gap-1.5">
              {trends.data?.by_subject.map((item) => (
                <Chip
                  key={item.key}
                  selected={subject === item.key}
                  count={item.count}
                  onClick={() => {
                    setSubject(subject === item.key ? "" : item.key);
                    setOffset(0);
                  }}
                >
                  {item.label}
                </Chip>
              ))}
            </div>
          </Panel>
        </div>
      ) : null}

      {(events.data?.length ?? 0) > 0 ? (
        <section className="mt-6">
          <SectionHeading
            title="Reports"
            hint="Related posts grouped into one development, with the dates kept."
          />
          <div className="stagger space-y-2.5">
            {(events.data ?? []).map((event) => (
              <ReportCard key={event.id} event={event} onDismiss={dismissReport} />
            ))}
          </div>
        </section>
      ) : null}

      {(rivals.data?.length ?? 0) > 0 ? (
        <section className="mt-6">
          <SectionHeading
            title="Competitor activity"
            hint="Posts naming a competitor you track, per week over the last eight weeks."
          />
          <ul className="card overflow-hidden">
            {(rivals.data ?? []).map((activity) => (
              <CompetitorActivityRow
                key={activity.competitor_id ?? activity.name}
                activity={activity}
              />
            ))}
          </ul>
        </section>
      ) : null}

      <section className="mt-6">
        <SectionHeading
          title="Feed"
          hint="Every item links to the original post or page it was read from."
        />

        <FilterBar
          activeCount={activeCount}
          onClear={clear}
          summary={
            feed.data
              ? `${countOf(feed.data.total, "finding")} match${feed.data.total === 1 ? "es" : ""} these filters`
              : null
          }
        >
          <SearchInput
            label="Keyword"
            value={keyword}
            onChange={(next) => {
              setKeyword(next);
              setOffset(0);
            }}
            placeholder="Matched against stored title and excerpt"
            className="min-w-52 flex-1"
          />
          <div className="w-36">
            <SelectField
              label="Platform"
              value={platform}
              options={platformOptions}
              onChange={(next) => {
                setPlatform(next);
                setOffset(0);
              }}
            />
          </div>
          <div className="w-44">
            <SelectField
              label="Category"
              value={category}
              options={categoryOptions}
              onChange={(next) => {
                setCategory(next);
                setOffset(0);
              }}
            />
          </div>
          <div className="w-36">
            <SelectField
              label="Sentiment"
              value={sentiment}
              options={SENTIMENT_OPTIONS}
              onChange={(next) => {
                setSentiment(next);
                setOffset(0);
              }}
            />
          </div>
          <div className="w-32">
            <SelectField
              label="Impact"
              value={impact}
              options={IMPACT_OPTIONS}
              onChange={(next) => {
                setImpact(next);
                setOffset(0);
              }}
            />
          </div>
          {competitorOptions.length > 1 ? (
            <div className="w-40">
              <SelectField
                label="Competitor"
                value={competitorId}
                options={competitorOptions}
                onChange={(next) => {
                  setCompetitorId(next);
                  setOffset(0);
                }}
              />
            </div>
          ) : null}
          {locationOptions.length > 1 ? (
            <div className="w-36">
              <SelectField
                label="Location"
                value={location}
                options={locationOptions}
                onChange={(next) => {
                  setLocation(next);
                  setOffset(0);
                }}
              />
            </div>
          ) : null}
          <div className="w-32">
            <SelectField
              label="Since"
              value={sinceDays}
              options={[
                { value: "", label: "Any date" },
                { value: "7", label: "Last 7 days" },
                { value: "30", label: "Last 30 days" },
                { value: "90", label: "Last 90 days" },
              ]}
              onChange={(next) => {
                setSinceDays(next);
                setOffset(0);
              }}
            />
          </div>
        </FilterBar>

        {subject ? (
          <div className="mb-3 flex items-center gap-2">
            <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
              Filtered to topic
            </span>
            <Tag>{subject}</Tag>
          </div>
        ) : null}

        <StateView
          status={feed.status}
          error={feed.error}
          refreshing={feed.refreshing}
          onRetry={feed.reload}
          isEmpty={(feed.data?.items.length ?? 0) === 0}
          skeleton={<SkeletonCards count={3} lines={4} />}
          empty={
            activeCount > 0 ? (
              <EmptyState
                title="No post matches these filters"
                detail="Every filter here is an exact match against a stored column. Clearing one will widen the list."
                action={
                  <button type="button" onClick={clear} className="btn-ghost btn-sm">
                    Clear filters
                  </button>
                }
              />
            ) : (
              <EmptyState
                title="Nothing from social sources yet"
                detail={
                  (status?.watches_enabled ?? 0) === 0
                    ? "No social sources are being watched. They are created from your intelligence configuration, so generate one on your business profile first."
                    : status?.llm_enabled === false
                      ? "Posts are being collected, but no model is configured to read them."
                      : "The sources we are permitted to read had nothing about your market. That is a real answer: the open platforms carry little Pakistani business discussion, and the ones that carry more do not permit automated access."
                }
                watching={collectable.map((item) => item.label)}
              />
            )
          }
        >
          <div className="stagger space-y-2.5">
            {(feed.data?.items ?? []).map((finding) => (
              <SocialCard key={finding.id} finding={finding} onDismiss={dismissFinding} />
            ))}
          </div>
          <Pagination
            offset={offset}
            limit={PAGE_SIZE}
            total={feed.data?.total ?? 0}
            onChange={setOffset}
            unit="findings"
          />
        </StateView>
      </section>

      <Note className="mt-5 flex items-center gap-1.5">
        <IconExternal size={12} />
        Every finding carries a link to the original. Nothing here counts likes, shares or
        followers — no permitted source publishes them, so no field exists to hold them.
        {status?.last_collection_at
          ? ` Last collection ${formatDate(status.last_collection_at)}.`
          : ""}
      </Note>
    </>
  );
}
