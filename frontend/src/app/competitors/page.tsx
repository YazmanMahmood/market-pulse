"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { MiniBars } from "@/components/charts/sparkline";
import { StackedBars } from "@/components/charts/stacked-bars";
import { EmptyState } from "@/components/intelligence";
import { CATEGORY_LABEL } from "@/components/social";
import {
  IconCompetitors,
  IconExternal,
  IconPlus,
  IconSparkle,
} from "@/components/icons";
import {
  Badge,
  Banner,
  DataTable,
  Field,
  InfoNote,
  Note,
  PageHeader,
  Panel,
  SearchInput,
  SectionHeading,
  Sheet,
  SkeletonTable,
  SourceLink,
  Stat,
  StateView,
  Tag,
  type Column,
} from "@/components/ui";
import {
  competitors as competitorsApi,
  socialReports,
  type Competitor,
  type CompetitorActivity,
  type CompetitorDetail,
  type SocialEvent,
} from "@/lib/api";
import { countOf, formatDate, hostOf, humanise, isoDay, relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * Competitor intelligence.
 *
 * The whole section rests on one rule: a competitor is a name its owner
 * entered. The model may *suggest* names from the business profile — those
 * appear in their own panel, labelled, with the reason the model gave — but
 * nothing is tracked until a person agrees to it. Sharing an industry does
 * not make two firms rivals, and an invented competitor in a dashboard is
 * worse than an empty one.
 *
 * The profile panel likewise shows only what the record holds: how often a
 * name appeared, where, and in what kind of story. There is no field
 * anywhere in this product for "strengths" or "market share", so the panel
 * says what it can evidence and stops.
 */

export default function CompetitorsPage() {
  return (
    <AppShell title="Competitors">
      <Suspense fallback={<SkeletonTable rows={5} />}>
        <CompetitorsBody />
      </Suspense>
    </AppShell>
  );
}

function CompetitorsBody() {
  const params = useSearchParams();
  const { business, config, capabilities } = useWorkspace();

  const [name, setName] = useState("");
  const [city, setCity] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [openId, setOpenId] = useState<string | null>(params.get("open"));

  const list = useAsync(() => competitorsApi.list(), [business.id]);
  const activity = useAsync<CompetitorActivity[]>(
    () => socialReports.competitorActivity(),
    [business.id],
    { enabled: capabilities.social },
  );
  const events = useAsync<SocialEvent[]>(() => socialReports.events(), [business.id], {
    enabled: capabilities.social,
  });

  const tracked = useMemo(() => list.data ?? [], [list.data]);

  // Names the model proposed from the profile that nobody has accepted yet.
  const suggestions = useMemo(() => {
    const known = new Set(tracked.map((item) => item.name.trim().toLowerCase()));
    return (config?.payload.competitors ?? []).filter(
      (item) => !known.has(item.name.trim().toLowerCase()),
    );
  }, [config, tracked]);

  const activityByName = useMemo(() => {
    const map = new Map<string, CompetitorActivity>();
    for (const item of activity.data ?? []) map.set(item.name.trim().toLowerCase(), item);
    return map;
  }, [activity.data]);

  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase();
    if (!needle) return tracked;
    return tracked.filter((item) => item.name.toLowerCase().includes(needle));
  }, [tracked, search]);

  const totalMentions = tracked.reduce((sum, item) => sum + item.mention_count, 0);
  const active = tracked.filter((item) => item.mention_count > 0).length;

  async function add(candidate: string, cityKey?: string) {
    const trimmed = candidate.trim();
    if (!trimmed) return;
    setBusy(true);
    setError(null);
    try {
      await competitorsApi.add({
        name: trimmed,
        city_key: cityKey?.trim() || undefined,
      });
      setName("");
      setCity("");
      setNote(`${trimmed} is now tracked. Collected articles are searched for the name.`);
      list.reload();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "That competitor could not be added.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    list.set((current) => (current ?? []).filter((item) => item.id !== id));
    if (openId === id) setOpenId(null);
    try {
      await competitorsApi.dismiss(id);
    } catch {
      list.reload();
    }
  }

  const columns: Column<Competitor>[] = [
    {
      key: "name",
      header: "Competitor",
      sortValue: (row) => row.name.toLowerCase(),
      render: (row) => (
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate font-medium">{row.name}</span>
          {row.discovery_source === "osm" ? (
            <Tag title="Found in OpenStreetMap near your city, then confirmed by you">
              mapped
            </Tag>
          ) : null}
        </span>
      ),
    },
    {
      key: "where",
      header: "Location",
      secondary: true,
      sortValue: (row) => row.city_key ?? "",
      render: (row) => (
        <span style={{ color: "var(--color-ink-muted)" }}>
          {row.city_key ? humanise(row.city_key) : "—"}
          {row.address ? (
            <span className="block truncate text-[11px]">{row.address}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "activity",
      header: "Recent activity",
      secondary: true,
      render: (row) => {
        const found = activityByName.get(row.name.trim().toLowerCase());
        if (!found || found.weekly.every((value) => value === 0)) {
          return (
            <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
              none in 8 weeks
            </span>
          );
        }
        return (
          <MiniBars
            values={found.weekly}
            width={72}
            height={18}
            titleFor={(index, value) => `week ${index + 1}: ${value}`}
          />
        );
      },
    },
    {
      key: "mentions",
      header: "Mentions",
      numeric: true,
      sortValue: (row) => row.mention_count,
      render: (row) => row.mention_count,
    },
    {
      key: "actions",
      header: "",
      width: "9rem",
      render: (row) => (
        <span className="flex justify-end gap-3 no-print">
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation();
              setOpenId(row.id);
            }}
            className="link text-[11px] font-medium"
          >
            Profile
          </button>
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation();
              void remove(row.id);
            }}
            className="text-[11px]"
            style={{ color: "var(--color-ink-muted)" }}
          >
            Remove
          </button>
        </span>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title="Competitors"
        description="Rivals you track, what was published about them, and how loud they have been."
      />

      <div className="stagger grid gap-2.5 sm:grid-cols-3">
        <Stat
          label="Tracked"
          value={tracked.length}
          icon={<IconCompetitors size={15} />}
          caption={`${active} named in collected coverage`}
        />
        <Stat
          label="Mentions found"
          value={totalMentions}
          caption="across every article collected"
        />
        <Stat
          label="Suggested"
          value={suggestions.length}
          caption={
            suggestions.length > 0
              ? "proposed from your profile, awaiting your decision"
              : "nothing new proposed"
          }
        />
      </div>

      {note ? (
        <div className="mt-4">
          <Banner tone="good" onDismiss={() => setNote(null)}>
            {note}
          </Banner>
        </div>
      ) : null}

      <div className="mt-5 grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-5">
          <section>
            <SectionHeading
              title={`${tracked.length} tracked`}
              hint="Every article already collected is searched for each name."
              action={
                tracked.length > 4 ? (
                  <div className="w-48">
                    <SearchInput value={search} onChange={setSearch} placeholder="Filter" />
                  </div>
                ) : null
              }
            />

            <StateView
              status={list.status}
              error={list.error ?? error}
              refreshing={list.refreshing}
              onRetry={list.reload}
              isEmpty={filtered.length === 0}
              skeleton={<SkeletonTable rows={4} />}
              empty={
                tracked.length === 0 ? (
                  <EmptyState
                    icon={<IconCompetitors size={20} />}
                    title="No competitors tracked yet"
                    detail="Add one on the right. Every article already collected is then searched for its name, and each mention is shown with its publisher, link and date. Nothing is auto-discovered: sharing an industry does not make two firms rivals."
                  />
                ) : (
                  <EmptyState
                    compact
                    title="No tracked competitor matches that"
                    detail="Clear the filter to see all of them."
                  />
                )
              }
            >
              <DataTable
                rows={filtered}
                columns={columns}
                rowKey={(row) => row.id}
                onRowClick={(row) => setOpenId(row.id)}
                caption="Mention counts come from collected news only. No pricing, hiring or revenue data is collected for any competitor."
              />
            </StateView>
          </section>

          {capabilities.social && (events.data ?? []).some((item) => item.competitor_id) ? (
            <section>
              <SectionHeading
                title="Competitor developments"
                hint="Grouped reports from the social feed that named one of your competitors."
              />
              <ul className="card overflow-hidden">
                {(events.data ?? [])
                  .filter((item) => item.competitor_id)
                  .slice(0, 8)
                  .map((event) => (
                    <li
                      key={event.id}
                      className="px-4 py-3 not-first:border-t"
                      style={{ borderColor: "var(--color-hairline)" }}
                    >
                      <div className="flex flex-wrap items-center gap-2">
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
                          {event.competitor_name ?? "competitor"}
                        </Badge>
                        <Tag>{CATEGORY_LABEL[event.category] ?? event.category}</Tag>
                        <span
                          className="ml-auto text-[11px]"
                          style={{ color: "var(--color-ink-muted)" }}
                        >
                          {relativeTime(event.last_seen)}
                        </span>
                      </div>
                      <p className="mt-1.5 text-[13px] leading-snug font-medium">{event.title}</p>
                      <p
                        className="mt-0.5 text-[12px] leading-relaxed"
                        style={{ color: "var(--color-ink-muted)" }}
                      >
                        {event.summary}
                      </p>
                    </li>
                  ))}
              </ul>
            </section>
          ) : null}
        </div>

        {/* --- Add and suggestions ---------------------------------------- */}
        <div className="space-y-5">
          <Panel
            title="Track a competitor"
            hint="Names are entered by you. Nothing is tracked without your say-so."
          >
            <div className="space-y-2.5">
              <Field
                label="Company name"
                value={name}
                onChange={setName}
                placeholder="e.g. Ittefaq Steel"
                onEnter={() => void add(name, city)}
              />
              <Field
                label="City (optional)"
                value={city}
                onChange={setCity}
                placeholder="lahore"
                hint="A catalog city key narrows mention matching to that area."
              />
              <button
                type="button"
                onClick={() => void add(name, city)}
                disabled={busy || !name.trim()}
                className="btn-primary w-full"
              >
                <IconPlus size={14} />
                {busy ? "Adding…" : "Track competitor"}
              </button>
            </div>
          </Panel>

          {suggestions.length > 0 ? (
            <Panel
              title={
                <span className="inline-flex items-center gap-1.5">
                  <IconSparkle size={14} />
                  Suggested from your profile
                </span>
              }
              hint="Proposed by the configuration model. None of these are tracked until you add one."
            >
              <ul className="space-y-2.5">
                {suggestions.slice(0, 8).map((item) => (
                  <li key={item.name}>
                    <div className="flex items-start gap-2">
                      <div className="min-w-0 flex-1">
                        <p className="text-[13px] font-medium">{item.name}</p>
                        <Note className="mt-0.5">{item.reason}</Note>
                      </div>
                      <button
                        type="button"
                        onClick={() => void add(item.name)}
                        disabled={busy}
                        className="btn-ghost btn-sm shrink-0"
                      >
                        Add
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
              <div className="mt-3">
                <InfoNote>
                  A suggestion is a name the model inferred from what you described, not a
                  verified competitor. Check it before adding.
                </InfoNote>
              </div>
            </Panel>
          ) : null}

          <Panel title="What is collected" hint="And what is not.">
            <ul className="space-y-2 text-[12px] leading-relaxed">
              <li>
                <span className="font-medium">Collected:</span> every mention of the name in
                articles the platform has already stored, with publisher, link and date; and
                posts from the permitted social sources.
              </li>
              <li>
                <span className="font-medium">Not collected:</span> pricing, hiring, revenue,
                headcount or market share. No source the platform reads publishes these per
                company, so no field holds them and none is estimated.
              </li>
            </ul>
          </Panel>
        </div>
      </div>

      <CompetitorSheet
        id={openId}
        onClose={() => setOpenId(null)}
        activity={
          openId
            ? activityByName.get(
                (tracked.find((item) => item.id === openId)?.name ?? "").trim().toLowerCase(),
              )
            : undefined
        }
        events={(events.data ?? []).filter((event) => event.competitor_id === openId)}
      />
    </>
  );
}

/* --- One competitor ------------------------------------------------------ */

function CompetitorSheet({
  id,
  onClose,
  activity,
  events,
}: {
  id: string | null;
  onClose: () => void;
  activity?: CompetitorActivity;
  events: SocialEvent[];
}) {
  const request = useAsync<CompetitorDetail>(
    () => competitorsApi.get(id as string),
    [id],
    { enabled: Boolean(id) },
  );
  const detail = id ? request.data : null;
  const status = request.status;

  // Mentions per month, from the dates actually stored on each mention.
  const timeline = useMemo(() => {
    const buckets = new Map<string, number>();
    for (const mention of detail?.mentions ?? []) {
      const day = isoDay(mention.published_at);
      if (!day) continue;
      const month = day.slice(0, 7);
      buckets.set(month, (buckets.get(month) ?? 0) + 1);
    }
    return [...buckets.entries()]
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([month, count]) => ({
        key: month,
        label: month,
        values: { mentions: count },
      }));
  }, [detail]);

  const sources = useMemo(() => {
    const counts = new Map<string, number>();
    for (const mention of detail?.mentions ?? []) {
      const key = mention.source_name ?? "unattributed";
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]);
  }, [detail]);

  return (
    <Sheet
      open={Boolean(id)}
      onClose={onClose}
      title={detail?.competitor.name ?? "Competitor"}
      subtitle={
        detail
          ? `${countOf(detail.competitor.mention_count, "mention")} · added ${formatDate(detail.competitor.created_at)}`
          : undefined
      }
      width={560}
    >
      {!detail ? (
        status === "error" ? (
          <Note>That competitor could not be loaded.</Note>
        ) : (
          <SkeletonTable rows={4} />
        )
      ) : (
        <div className="space-y-5">
          <div className="flex flex-wrap gap-1.5">
            {detail.competitor.city_key ? (
              <Tag>{humanise(detail.competitor.city_key)}</Tag>
            ) : null}
            {detail.competitor.category_key ? (
              <Tag>{humanise(detail.competitor.category_key)}</Tag>
            ) : null}
            <Tag>
              {detail.competitor.discovery_source === "osm" ? "from map data" : "added by you"}
            </Tag>
            {detail.competitor.confirmed ? <Badge tone="good">confirmed</Badge> : null}
          </div>

          {detail.competitor.address ? (
            <Note>{detail.competitor.address}</Note>
          ) : null}

          {activity && activity.weekly.some((value) => value > 0) ? (
            <section>
              <p className="label mb-2">Social activity, by week</p>
              <MiniBars
                values={activity.weekly}
                width={240}
                height={34}
                titleFor={(index, value) =>
                  `week ${index + 1} of ${activity.weekly.length}: ${value} post${value === 1 ? "" : "s"}`
                }
              />
              <Note className="mt-1.5">
                {countOf(activity.findings, "post")} over {activity.weekly.length} weeks
                {activity.last_seen ? `, most recent ${relativeTime(activity.last_seen)}` : ""}.
              </Note>
            </section>
          ) : null}

          {timeline.length > 1 ? (
            <section>
              <p className="label mb-2">Coverage over time</p>
              <StackedBars
                height={80}
                unit="mentions"
                columns={timeline}
                layers={[{ key: "mentions", label: "mentions", colour: "var(--color-s1)" }]}
              />
            </section>
          ) : null}

          {events.length > 0 ? (
            <section>
              <p className="label mb-2">Reported developments</p>
              <ul className="space-y-2.5">
                {events.map((event) => (
                  <li key={event.id}>
                    <p className="text-[13px] leading-snug font-medium">{event.title}</p>
                    <Note className="mt-0.5">{event.summary}</Note>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          <section>
            <p className="label mb-2">
              Mentions in collected coverage ({detail.mentions.length})
            </p>
            {detail.mentions.length === 0 ? (
              <Note>
                Nothing collected has mentioned this name yet. The archive is searched on every
                collection run, so this fills in as coverage arrives.
              </Note>
            ) : (
              <ul className="space-y-3">
                {detail.mentions.map((mention) => (
                  <li key={mention.id}>
                    <SourceLink
                      href={mention.article_url}
                      className="inline-flex items-start gap-1 text-[13px] leading-snug font-medium"
                    >
                      {mention.article_title ?? "Untitled article"}
                      {mention.article_url ? (
                        <IconExternal size={11} className="mt-0.5" />
                      ) : null}
                    </SourceLink>
                    <Note className="mt-0.5">
                      {mention.source_name ?? "unattributed"} ·{" "}
                      {formatDate(mention.published_at)}
                      {mention.article_url ? ` · ${hostOf(mention.article_url)}` : ""}
                    </Note>
                    {mention.context ? (
                      <p
                        className="mt-1 border-l-2 pl-2.5 text-[12px] leading-relaxed"
                        style={{
                          borderColor: "var(--color-hairline-strong)",
                          color: "var(--color-ink-soft)",
                        }}
                      >
                        …{mention.context}…
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </section>

          {sources.length > 0 ? (
            <section>
              <p className="label mb-2">Who covers them</p>
              <ul className="space-y-1">
                {sources.map(([source, count]) => (
                  <li
                    key={source}
                    className="flex items-baseline justify-between gap-3 text-[12px]"
                  >
                    <span>{source}</span>
                    <span className="tnum" style={{ color: "var(--color-ink-muted)" }}>
                      {count}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          <InfoNote>
            This profile shows what the record holds: where the name appeared, when, and in what
            kind of story. Strengths, pricing and market share are not collected by any source
            this platform reads, so they are not shown rather than being guessed at.
          </InfoNote>
        </div>
      )}
    </Sheet>
  );
}
