"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { RegionMap } from "@/components/charts/map";
import { EmptyState } from "@/components/intelligence";
import { IconExternal, IconMapPin, IconProjects } from "@/components/icons";
import {
  Badge,
  DataRow,
  FilterBar,
  InfoNote,
  Note,
  PageHeader,
  Panel,
  Pagination,
  SearchInput,
  SectionHeading,
  Segmented,
  SelectField,
  Sheet,
  SkeletonCards,
  SkeletonStats,
  SourceLink,
  Stat,
  StateView,
  Tag,
  type Option,
} from "@/components/ui";
import {
  projects as projectsApi,
  type BusinessImpact,
  type ProjectImpact,
  type ProjectStatus,
  type ProjectWithImpact,
} from "@/lib/api";
import { CITY_BY_KEY } from "@/lib/geo";
import { countOf, formatDate, humanise, moneyShort, relativeTime } from "@/lib/format";
import { useAsync, useDebounced } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * Projects and opportunities.
 *
 * A project announcement is shared: the same road is announced to everyone.
 * The *impact* attached to it is this business's own reading, written by a
 * model from the announcement and the profile. The two are rendered as
 * separate blocks everywhere on this page, and a project with no assessment
 * says so rather than being quietly dropped.
 *
 * Status is shown as published and never flattened: a feasibility study and
 * a road under construction are different things to plan against, which is
 * why "proposed" is not folded into "announced".
 */

/** The order a project actually moves through, for the pipeline strip. */
const STAGE_ORDER: ProjectStatus[] = [
  "proposed",
  "announced",
  "approved",
  "tendered",
  "under_construction",
  "completed",
];

const STATUS_LABELS: Record<ProjectStatus, string> = {
  proposed: "Proposed",
  announced: "Announced",
  approved: "Approved",
  tendered: "Tendered",
  under_construction: "Under construction",
  completed: "Completed",
  unknown: "Status unclear",
};

const IMPACT_LABELS: Record<BusinessImpact, string> = {
  positive: "Opportunity",
  negative: "Threat",
  mixed: "Mixed",
  neutral: "Neutral",
};

const IMPACT_TONE = {
  positive: "good",
  negative: "critical",
  mixed: "serious",
  neutral: "neutral",
} as const;

const STATUS_OPTIONS: Option[] = [
  { value: "", label: "All stages" },
  ...STAGE_ORDER.map((status) => ({ value: status, label: STATUS_LABELS[status] })),
];

const IMPACT_OPTIONS: Option[] = [
  { value: "", label: "Any effect" },
  { value: "positive", label: "Opportunities" },
  { value: "negative", label: "Threats" },
  { value: "mixed", label: "Mixed" },
  { value: "neutral", label: "Neutral" },
];

const PAGE_SIZE = 15;

export default function ProjectsPage() {
  return (
    <AppShell title="Projects & Opportunities" wide>
      <Suspense fallback={<SkeletonCards count={3} />}>
        <ProjectsBody />
      </Suspense>
    </AppShell>
  );
}

function ProjectsBody() {
  const params = useSearchParams();
  const { business, projectSummary } = useWorkspace();

  const [status, setStatus] = useState<ProjectStatus | "">("");
  const [impact, setImpact] = useState<BusinessImpact | "">("");
  const [cityKey, setCityKey] = useState("");
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [view, setView] = useState<"list" | "map">("list");
  const [openId, setOpenId] = useState<string | null>(params.get("open"));

  const term = useDebounced(search.trim().toLowerCase(), 220);

  // The endpoint has no text search, so the working set is fetched by the
  // filters it does support and narrowed here.
  const page = useAsync(
    () =>
      projectsApi.list({
        status: status || undefined,
        impact: impact || undefined,
        city: cityKey || undefined,
        category: category || undefined,
        limit: 100,
      }),
    [business.id, status, impact, cityKey, category],
  );

  const items = useMemo(() => page.data?.items ?? [], [page.data]);

  const filtered = useMemo(() => {
    if (!term) return items;
    return items.filter((entry) =>
      `${entry.project.title} ${entry.project.summary} ${entry.project.organisation ?? ""}`
        .toLowerCase()
        .includes(term),
    );
  }, [items, term]);

  const cityOptions = useMemo<Option[]>(
    () => [
      { value: "", label: "All locations" },
      ...[...new Set(items.map((entry) => entry.project.city_key).filter(Boolean))]
        .sort()
        .map((key) => ({ value: key as string, label: humanise(key as string) })),
    ],
    [items],
  );

  const categoryOptions = useMemo<Option[]>(
    () => [
      { value: "", label: "All categories" },
      ...[...new Set(items.map((entry) => entry.project.project_category).filter(Boolean))]
        .sort()
        .map((key) => ({ value: key as string, label: humanise(key as string) })),
    ],
    [items],
  );

  const markers = useMemo(() => {
    const counts = new Map<string, number>();
    for (const entry of filtered) {
      const key = entry.project.city_key;
      if (!key) continue;
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return [...counts.entries()].map(([key, count]) => ({ cityKey: key, count }));
  }, [filtered]);

  const placeable = filtered.filter(
    (entry) => entry.project.city_key && CITY_BY_KEY.has(entry.project.city_key),
  ).length;

  const activeCount = [status, impact, cityKey, category, term].filter(Boolean).length;

  const clear = () => {
    setStatus("");
    setImpact("");
    setCityKey("");
    setCategory("");
    setSearch("");
    setOffset(0);
  };

  const visible = filtered.slice(offset, offset + PAGE_SIZE);
  const open = filtered.find((entry) => entry.project.id === openId) ?? null;

  return (
    <>
      <PageHeader
        title="Projects & Opportunities"
        description="Publicly announced projects, tenders and investments, each with this business's own reading of what it means."
        actions={
          markers.length > 0 ? (
            <Segmented
              label="View"
              value={view}
              onChange={setView}
              options={[
                { value: "list", label: "List" },
                {
                  value: "map",
                  label: (
                    <span className="inline-flex items-center gap-1">
                      <IconMapPin size={12} />
                      Map
                    </span>
                  ),
                },
              ]}
            />
          ) : null
        }
      />

      {!projectSummary ? (
        <SkeletonStats />
      ) : (
        <div className="stagger grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
          <Stat
            label="Announcements"
            value={projectSummary.total}
            icon={<IconProjects size={15} />}
            caption={`${projectSummary.assessed} assessed against your profile`}
          />
          <Stat
            label="Opportunities"
            value={projectSummary.opportunities}
            caption="assessed as positive for you"
          />
          <Stat
            label="Threats"
            value={projectSummary.threats}
            caption="assessed as negative for you"
          />
          <Stat
            label="Mixed or neutral"
            value={`${projectSummary.mixed} / ${projectSummary.neutral}`}
            caption="cuts both ways, or no clear effect"
          />
        </div>
      )}

      {projectSummary && projectSummary.total > 0 ? (
        <div className="mt-5">
          <StagePipeline byStatus={projectSummary.by_status} onPick={setStatus} active={status} />
        </div>
      ) : null}

      <div className="mt-5">
        <FilterBar
          activeCount={activeCount}
          onClear={clear}
          summary={
            page.data
              ? `${countOf(filtered.length, "announcement")} shown of ${page.data.total} collected`
              : null
          }
        >
          <SearchInput
            label="Search"
            value={search}
            onChange={(next) => {
              setSearch(next);
              setOffset(0);
            }}
            placeholder="Title, organisation or summary"
            className="min-w-52 flex-1"
          />
          <div className="w-44">
            <SelectField
              label="Stage"
              value={status}
              options={STATUS_OPTIONS}
              onChange={(next) => {
                setStatus(next as ProjectStatus | "");
                setOffset(0);
              }}
            />
          </div>
          <div className="w-40">
            <SelectField
              label="Effect on you"
              value={impact}
              options={IMPACT_OPTIONS}
              onChange={(next) => {
                setImpact(next as BusinessImpact | "");
                setOffset(0);
              }}
            />
          </div>
          {cityOptions.length > 1 ? (
            <div className="w-40">
              <SelectField
                label="Location"
                value={cityKey}
                options={cityOptions}
                onChange={(next) => {
                  setCityKey(next);
                  setOffset(0);
                }}
              />
            </div>
          ) : null}
          {categoryOptions.length > 1 ? (
            <div className="w-40">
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
          ) : null}
        </FilterBar>
      </div>

      <StateView
        status={page.status}
        error={page.error}
        refreshing={page.refreshing}
        onRetry={page.reload}
        isEmpty={filtered.length === 0}
        skeleton={<SkeletonCards count={3} lines={4} />}
        empty={
          activeCount > 0 ? (
            <EmptyState
              title="No announcement matches these filters"
              detail="Widening the stage or effect filter is usually what brings results back."
              action={
                <button type="button" onClick={clear} className="btn-ghost btn-sm">
                  Clear filters
                </button>
              }
            />
          ) : (
            <EmptyState
              icon={<IconProjects size={20} />}
              title="No project announcements collected yet"
              detail="Projects are extracted from collected news and public procurement listings. Nothing is invented to fill this view, so an empty result means none were found in what has been collected so far."
            />
          )
        }
      >
        {view === "map" ? (
          <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_24rem]">
            <Panel
              title="Where the announcements are"
              hint={`${placeable} of ${filtered.length} announcements carry a city the catalog knows.`}
            >
              <RegionMap
                markers={markers}
                unit="announcement"
                selected={cityKey || null}
                onSelect={(key) => {
                  setCityKey(key ?? "");
                  setOffset(0);
                }}
              />
            </Panel>

            <Panel title="By location" hint="Click a row to filter the list.">
              <ul className="space-y-1">
                {markers
                  .slice()
                  .sort((a, b) => b.count - a.count)
                  .map((marker) => (
                    <li key={marker.cityKey}>
                      <button
                        type="button"
                        onClick={() => {
                          setCityKey(cityKey === marker.cityKey ? "" : marker.cityKey);
                          setOffset(0);
                        }}
                        className="flex w-full items-baseline justify-between gap-3 rounded-lg px-2 py-1.5 text-left transition-colors hover:bg-[var(--color-sunken)]"
                        style={{
                          backgroundColor:
                            cityKey === marker.cityKey ? "var(--color-accent-wash)" : undefined,
                        }}
                      >
                        <span className="text-[13px]">{humanise(marker.cityKey)}</span>
                        <span className="tnum text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
                          {marker.count}
                        </span>
                      </button>
                    </li>
                  ))}
              </ul>
              <Note className="mt-3">
                Announcements with no published location are not placed on the map, and are not
                counted in these rows.
              </Note>
            </Panel>
          </div>
        ) : (
          <>
            <SectionHeading
              title={`${filtered.length} announcement${filtered.length === 1 ? "" : "s"}`}
              hint="The announcement is shared; the assessment beneath each one is yours."
            />
            <div className="stagger space-y-2.5">
              {visible.map((entry) => (
                <ProjectCard
                  key={entry.project.id}
                  item={entry}
                  onOpen={() => setOpenId(entry.project.id)}
                />
              ))}
            </div>
            <Pagination
              offset={offset}
              limit={PAGE_SIZE}
              total={filtered.length}
              onChange={setOffset}
              unit="announcements"
            />
          </>
        )}
      </StateView>

      <Note className="mt-5">
        Contract and investment values are shown only where the source published one. Nothing is
        estimated: a blank value means the announcement did not carry a figure.
      </Note>

      <ProjectSheet item={open} onClose={() => setOpenId(null)} />
    </>
  );
}

/* --- Pipeline ------------------------------------------------------------ */

function StagePipeline({
  byStatus,
  onPick,
  active,
}: {
  byStatus: Record<string, number>;
  onPick: (status: ProjectStatus | "") => void;
  active: ProjectStatus | "";
}) {
  const stages = STAGE_ORDER.map((stage) => ({ stage, count: byStatus[stage] ?? 0 }));
  const unknown = byStatus.unknown ?? 0;
  const peak = Math.max(...stages.map((entry) => entry.count), 1);

  return (
    <Panel
      title="Stage of each announcement"
      hint="Counts as published. A project is only moved along when a source says so."
    >
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {stages.map(({ stage, count }) => (
          <button
            key={stage}
            type="button"
            onClick={() => onPick(active === stage ? "" : stage)}
            aria-pressed={active === stage}
            className="rounded-lg border p-2.5 text-left transition-colors"
            style={{
              borderColor:
                active === stage ? "var(--color-accent)" : "var(--color-hairline)",
              backgroundColor:
                active === stage ? "var(--color-accent-wash)" : "var(--color-surface)",
            }}
          >
            <p className="tnum text-[20px] leading-none font-semibold">{count}</p>
            <p
              className="mt-1 text-[11px] leading-snug"
              style={{ color: "var(--color-ink-muted)" }}
            >
              {STATUS_LABELS[stage]}
            </p>
            <span
              className="mt-2 block h-1 overflow-hidden rounded-full"
              style={{ backgroundColor: "var(--color-grid)" }}
            >
              <span
                className="animate-in block h-full rounded-full"
                style={{
                  width: `${Math.max((count / peak) * 100, count > 0 ? 6 : 0)}%`,
                  backgroundColor: "var(--color-s1)",
                }}
              />
            </span>
          </button>
        ))}
      </div>
      {unknown > 0 ? (
        <Note className="mt-3">
          {countOf(unknown, "announcement")} carried no clear stage in the source and are filed
          as unclear rather than being assigned one.
        </Note>
      ) : null}
    </Panel>
  );
}

/* --- One project --------------------------------------------------------- */

function ProjectCard({ item, onOpen }: { item: ProjectWithImpact; onOpen: () => void }) {
  const { project, impact } = item;

  return (
    <article className="card card-hover print-break p-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Tag>{STATUS_LABELS[project.status]}</Tag>
        {project.project_category ? (
          <span className="text-[11px] capitalize" style={{ color: "var(--color-ink-muted)" }}>
            {humanise(project.project_category)}
          </span>
        ) : null}
        {project.city_key ? (
          <span
            className="inline-flex items-center gap-1 text-[11px]"
            style={{ color: "var(--color-ink-muted)" }}
          >
            <IconMapPin size={11} />
            {humanise(project.city_key)}
          </span>
        ) : null}
        {impact ? (
          <Badge tone={IMPACT_TONE[impact.impact]} solid>
            {IMPACT_LABELS[impact.impact]}
          </Badge>
        ) : null}
        <span
          className="ml-auto shrink-0 text-[11px]"
          style={{ color: "var(--color-ink-muted)" }}
          title={formatDate(project.announced_on)}
        >
          {relativeTime(project.announced_on)}
        </span>
      </div>

      <h3 className="mt-2.5 text-[15px] leading-snug font-semibold tracking-[-0.01em]">
        {project.title}
      </h3>
      {project.organisation ? (
        <p className="mt-0.5 text-[12px]" style={{ color: "var(--color-ink-soft)" }}>
          Announced by {project.organisation}
        </p>
      ) : null}

      <p className="mt-1.5 text-[13px] leading-relaxed" style={{ color: "var(--color-ink-soft)" }}>
        {project.summary}
      </p>

      {project.investment_text || project.size_text || project.timeline_text ? (
        <dl className="mt-2.5 flex flex-wrap gap-x-5 gap-y-1 text-[12px]">
          {project.investment_text ? (
            <div>
              <dt className="inline" style={{ color: "var(--color-ink-muted)" }}>
                Value:{" "}
              </dt>
              <dd className="inline font-medium">
                {project.investment_amount !== null
                  ? moneyShort(project.investment_amount, project.investment_currency ?? "PKR")
                  : project.investment_text}
              </dd>
            </div>
          ) : null}
          {project.size_text ? (
            <div>
              <dt className="inline" style={{ color: "var(--color-ink-muted)" }}>
                Size:{" "}
              </dt>
              <dd className="inline">{project.size_text}</dd>
            </div>
          ) : null}
          {project.timeline_text ? (
            <div>
              <dt className="inline" style={{ color: "var(--color-ink-muted)" }}>
                Timeline:{" "}
              </dt>
              <dd className="inline">{project.timeline_text}</dd>
            </div>
          ) : null}
        </dl>
      ) : null}

      {impact ? (
        <ImpactSummary impact={impact} />
      ) : (
        <Note className="mt-3">
          Not yet assessed for your business. The announcement is stored; the reading is written
          on the next monitoring run.
        </Note>
      )}

      <div
        className="mt-3 flex items-center gap-4 border-t pt-2.5"
        style={{ borderColor: "var(--color-hairline)" }}
      >
        <SourceLink href={project.source_url} className="inline-flex items-center gap-1">
          {project.source_name}
          <IconExternal size={10} />
        </SourceLink>
        <button type="button" onClick={onOpen} className="link ml-auto text-[11px] font-medium no-print">
          Full assessment
        </button>
      </div>
    </article>
  );
}

function ImpactSummary({ impact }: { impact: ProjectImpact }) {
  return (
    <section
      className="mt-3 rounded-lg border p-3"
      style={{ backgroundColor: "var(--color-sunken)", borderColor: "var(--color-hairline)" }}
    >
      <p className="label">What it means for you</p>
      <p className="mt-1.5 line-clamp-3 text-[13px] leading-relaxed">{impact.reasoning}</p>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px]">
        {impact.opportunities.length > 0 ? (
          <span style={{ color: "var(--color-good-ink)" }}>
            {countOf(impact.opportunities.length, "opportunity", "opportunities")}
          </span>
        ) : null}
        {impact.risks.length > 0 ? (
          <span style={{ color: "var(--color-critical-ink)" }}>
            {countOf(impact.risks.length, "risk")}
          </span>
        ) : null}
        {impact.recommended_actions.length > 0 ? (
          <span style={{ color: "var(--color-ink-muted)" }}>
            {countOf(impact.recommended_actions.length, "recommended action")}
          </span>
        ) : null}
      </div>
    </section>
  );
}

function ProjectSheet({
  item,
  onClose,
}: {
  item: ProjectWithImpact | null;
  onClose: () => void;
}) {
  const impact = item?.impact ?? null;

  return (
    <Sheet
      open={Boolean(item)}
      onClose={onClose}
      title={item?.project.title ?? "Project"}
      subtitle={
        item
          ? `${STATUS_LABELS[item.project.status]} · ${item.project.organisation ?? item.project.source_name}`
          : undefined
      }
      width={600}
    >
      {item ? (
        <div className="space-y-5">
          <section>
            <p className="label mb-2">The announcement</p>
            <p className="text-[13px] leading-relaxed">{item.project.summary}</p>
            <dl className="mt-3 divide-y" style={{ borderColor: "var(--color-hairline)" }}>
              <DataRow label="Stage" value={STATUS_LABELS[item.project.status]} />
              <DataRow
                label="Organisation"
                value={item.project.organisation ?? "not named in the source"}
              />
              <DataRow
                label="Location"
                value={item.project.city_key ? humanise(item.project.city_key) : "not published"}
              />
              <DataRow
                label="Value"
                value={
                  item.project.investment_amount !== null
                    ? moneyShort(
                        item.project.investment_amount,
                        item.project.investment_currency ?? "PKR",
                      )
                    : (item.project.investment_text ?? "not published")
                }
                mono={item.project.investment_amount !== null}
              />
              <DataRow label="Size" value={item.project.size_text ?? "not published"} />
              <DataRow label="Timeline" value={item.project.timeline_text ?? "not published"} />
              <DataRow label="Announced" value={formatDate(item.project.announced_on)} />
            </dl>
            <div className="mt-3">
              <SourceLink
                href={item.project.source_url}
                className="inline-flex items-center gap-1"
              >
                Read the original at {item.project.source_name}
                <IconExternal size={11} />
              </SourceLink>
            </div>
          </section>

          {impact ? (
            <section
              className="rounded-lg border p-3.5"
              style={{
                backgroundColor: "var(--color-sunken)",
                borderColor: "var(--color-hairline)",
              }}
            >
              <div className="flex flex-wrap items-center gap-2">
                <p className="label">Assessment for your business</p>
                <Badge tone={IMPACT_TONE[impact.impact]} solid className="ml-auto">
                  {IMPACT_LABELS[impact.impact]} · {impact.impact_level}
                </Badge>
              </div>

              <p className="mt-2.5 text-[13px] leading-relaxed">{impact.reasoning}</p>

              {impact.affected_operations.length > 0 ? (
                <div className="mt-3">
                  <p className="label mb-1.5">Parts of the business affected</p>
                  <div className="flex flex-wrap gap-1.5">
                    {impact.affected_operations.map((operation) => (
                      <Tag key={operation}>{operation}</Tag>
                    ))}
                  </div>
                </div>
              ) : null}

              {impact.opportunities.length > 0 || impact.risks.length > 0 ? (
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  {impact.opportunities.length > 0 ? (
                    <div>
                      <p
                        className="text-[11px] font-semibold"
                        style={{ color: "var(--color-good-ink)" }}
                      >
                        Opportunities
                      </p>
                      <ul className="mt-1 space-y-1">
                        {impact.opportunities.map((entry) => (
                          <li key={entry} className="text-[12px] leading-relaxed">
                            · {entry}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  {impact.risks.length > 0 ? (
                    <div>
                      <p
                        className="text-[11px] font-semibold"
                        style={{ color: "var(--color-critical-ink)" }}
                      >
                        Risks
                      </p>
                      <ul className="mt-1 space-y-1">
                        {impact.risks.map((entry) => (
                          <li key={entry} className="text-[12px] leading-relaxed">
                            · {entry}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                </div>
              ) : null}

              {impact.recommended_actions.length > 0 ? (
                <div className="mt-3">
                  <p className="label mb-1.5">Recommended action</p>
                  <ul className="space-y-2">
                    {impact.recommended_actions.map((action) => (
                      <li key={action.action}>
                        <p className="text-[13px] leading-snug">{action.action}</p>
                        {action.rationale ? (
                          <Note className="mt-0.5">{action.rationale}</Note>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <Note className="mt-3">
                Written by {impact.producer}
                {impact.confidence !== null
                  ? ` · confidence ${Math.round(impact.confidence * 100)}%`
                  : ""}
                . A model&rsquo;s reading of a sourced announcement, not an established fact.
              </Note>
            </section>
          ) : (
            <InfoNote>
              This announcement has not been assessed for your business yet. The facts above are
              stored as published; nothing has been inferred from them.
            </InfoNote>
          )}
        </div>
      ) : null}
    </Sheet>
  );
}
