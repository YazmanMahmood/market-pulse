"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { BarChart } from "@/components/charts/bar-chart";
import { EmptyState } from "@/components/intelligence";
import { PlatformNotice } from "@/components/social";
import {
  IconCheck,
  IconExternal,
  IconMonitor,
  IconMoon,
  IconRefresh,
  IconSun,
} from "@/components/icons";
import {
  Badge,
  Banner,
  DataTable,
  ErrorNote,
  InfoNote,
  Note,
  PageHeader,
  Panel,
  SectionHeading,
  Segmented,
  SkeletonTable,
  Stat,
  StateView,
  Tag,
  type Column,
} from "@/components/ui";
import {
  ai,
  ApiError,
  intelligence,
  social as socialApi,
  type AIToolCall,
  type IntelligenceRun,
  type SourceStatus,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { countOf, formatDate, formatDateTime, humanise, relativeTime } from "@/lib/format";
import { useTheme, type ThemeChoice } from "@/lib/theme";
import { useAsync } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * Settings.
 *
 * Also where collection transparency lives. A product that tells a business
 * owner what an AI concluded about their market owes them the ability to
 * see which queries produced it — including the runs that found nothing,
 * which are exactly the ones a dashboard would normally hide. That log is
 * on this page rather than behind a developer flag.
 */

const TABS = [
  { value: "monitoring", label: "Monitoring" },
  { value: "sources", label: "Sources" },
  { value: "social", label: "Social sources" },
  { value: "appearance", label: "Appearance" },
  { value: "account", label: "Account" },
] as const;

type Tab = (typeof TABS)[number]["value"];

export default function SettingsPage() {
  return (
    <AppShell title="Settings" wide>
      <Suspense fallback={<SkeletonTable rows={5} />}>
        <SettingsBody />
      </Suspense>
    </AppShell>
  );
}

function SettingsBody() {
  const router = useRouter();
  const params = useSearchParams();
  const raw = params.get("tab");
  const tab: Tab = TABS.some((item) => item.value === raw) ? (raw as Tab) : "monitoring";

  return (
    <>
      <PageHeader
        title="Settings"
        description="How this workspace collects, what it has been reading, and how it looks."
      >
        <Segmented
          label="Settings section"
          value={tab}
          onChange={(next) => router.replace(`/settings?tab=${next}`, { scroll: false })}
          options={TABS.map((item) => ({ value: item.value, label: item.label }))}
        />
      </PageHeader>

      {tab === "monitoring" ? <MonitoringTab /> : null}
      {tab === "sources" ? <SourcesTab /> : null}
      {tab === "social" ? <SocialSourcesTab /> : null}
      {tab === "appearance" ? <AppearanceTab /> : null}
      {tab === "account" ? <AccountTab /> : null}
    </>
  );
}

/* --- Monitoring ----------------------------------------------------------- */

function MonitoringTab() {
  const { business, aiStatus, config, refresh } = useWorkspace();
  const [running, setRunning] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const runs = useAsync<IntelligenceRun[]>(() => ai.runs(), [business.id]);
  const calls = useAsync<AIToolCall[]>(() => ai.toolCalls(25), [business.id]);

  async function runNow() {
    setRunning(true);
    setError(null);
    setNote(null);
    try {
      const run = await ai.monitor(true);
      setNote(
        run.status === "completed"
          ? `Checked ${run.rows_returned} rows across ${run.tool_calls} searches — ${run.findings_created} new finding(s), ${run.findings_rejected} rejected.`
          : `Run ${run.status}: ${run.note ?? "no reason given"}`,
      );
      runs.reload();
      calls.reload();
      refresh();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The run could not start.");
    } finally {
      setRunning(false);
    }
  }

  const runColumns: Column<IntelligenceRun>[] = [
    {
      key: "status",
      header: "Run",
      render: (row) => (
        <span className="flex items-center gap-2">
          <Badge
            tone={
              row.status === "completed"
                ? "good"
                : row.status === "failed"
                  ? "critical"
                  : "neutral"
            }
            solid
          >
            {row.status}
          </Badge>
          <span style={{ color: "var(--color-ink-muted)" }}>{row.trigger}</span>
        </span>
      ),
    },
    {
      key: "started",
      header: "Started",
      sortValue: (row) => row.started_at,
      render: (row) => (
        <span title={formatDateTime(row.started_at)}>{relativeTime(row.started_at)}</span>
      ),
    },
    {
      key: "searches",
      header: "Searches",
      numeric: true,
      sortValue: (row) => row.tool_calls,
      render: (row) => row.tool_calls,
    },
    {
      key: "rows",
      header: "Rows",
      numeric: true,
      secondary: true,
      sortValue: (row) => row.rows_returned,
      render: (row) => row.rows_returned,
    },
    {
      key: "findings",
      header: "Findings",
      numeric: true,
      sortValue: (row) => row.findings_created,
      render: (row) => (
        <span>
          {row.findings_created}
          {row.findings_rejected > 0 ? (
            <span style={{ color: "var(--color-critical-ink)" }}>
              {" "}
              / {row.findings_rejected} rejected
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "tokens",
      header: "Tokens",
      numeric: true,
      secondary: true,
      sortValue: (row) => row.prompt_tokens + row.completion_tokens,
      render: (row) => (row.prompt_tokens + row.completion_tokens).toLocaleString("en-PK"),
    },
  ];

  return (
    <>
      {note ? <Banner onDismiss={() => setNote(null)}>{note}</Banner> : null}
      {error ? <ErrorNote>{error}</ErrorNote> : null}

      <div className="stagger grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          label="Findings written"
          value={aiStatus?.findings_total ?? 0}
          caption={`${aiStatus?.unread_findings ?? 0} unread`}
        />
        <Stat
          label="Configuration"
          value={aiStatus?.has_config ? `v${aiStatus.config_version}` : "none"}
          caption={
            aiStatus?.monitoring_frequency_hours
              ? `runs every ${aiStatus.monitoring_frequency_hours}h`
              : "generate one on your business profile"
          }
        />
        <Stat
          label="Last run"
          value={aiStatus?.last_run_status ?? "never"}
          caption={aiStatus?.last_run_at ? relativeTime(aiStatus.last_run_at) : "no run yet"}
        />
        <Stat
          label="Model"
          value={aiStatus?.llm_enabled ? "available" : "offline"}
          caption={
            aiStatus?.llm_enabled
              ? "the agent can run"
              : "no model configured — the matched feed is unaffected"
          }
        />
      </div>

      <div className="mt-5">
        <Panel
          title="The monitoring agent"
          hint="Searches what has been collected, decides what affects this business, and writes the findings."
          action={
            <button
              type="button"
              onClick={() => void runNow()}
              disabled={running || !aiStatus?.llm_enabled}
              className="btn-ghost btn-sm"
            >
              <IconRefresh size={13} className={running ? "animate-spin" : ""} />
              {running ? "Running…" : "Run now"}
            </button>
          }
        >
          {config ? (
            <>
              <p className="text-[13px] leading-relaxed">{config.payload.summary}</p>
              <Note className="mt-2">
                Configuration v{config.version}, generated {formatDate(config.created_at)} by{" "}
                {config.producer}
                {config.model ? ` (${config.model})` : ""}. Runs every{" "}
                {config.monitoring_frequency_hours} hours —{" "}
                {config.payload.monitoring_frequency_reason}
              </Note>
            </>
          ) : (
            <InfoNote>
              No configuration has been generated yet. It is built from your business profile and
              is what tells the agent what to look for.
            </InfoNote>
          )}
          {aiStatus?.last_run_note ? (
            <Note className="mt-2">Last run: {aiStatus.last_run_note}</Note>
          ) : null}
        </Panel>
      </div>

      <section className="mt-5">
        <SectionHeading
          title="Run log"
          hint="Including the runs that found nothing — those are the ones a dashboard would normally hide."
        />
        <StateView
          status={runs.status}
          error={runs.error}
          onRetry={runs.reload}
          isEmpty={(runs.data?.length ?? 0) === 0}
          skeleton={<SkeletonTable rows={4} />}
          empty={
            <EmptyState
              compact
              title="No run recorded"
              detail="The agent has not run for this business yet. Use “Run now” above once a configuration exists."
            />
          }
        >
          <DataTable
            rows={runs.data ?? []}
            columns={runColumns}
            rowKey={(row) => row.id}
            caption="Every run is logged, whether or not it produced anything."
          />
        </StateView>
      </section>

      <section className="mt-5">
        <SectionHeading
          title="Searches the model asked for"
          hint="The queries behind the findings, with what each returned."
        />
        <StateView
          status={calls.status}
          error={calls.error}
          onRetry={calls.reload}
          isEmpty={(calls.data?.length ?? 0) === 0}
          skeleton={<SkeletonTable rows={4} />}
          empty={
            <EmptyState compact title="No tool call recorded" detail="Nothing has run yet." />
          }
        >
          <ul className="card overflow-hidden">
            {(calls.data ?? []).map((call) => (
              <li
                key={call.id}
                className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2.5 text-[12px] not-first:border-t"
                style={{ borderColor: "var(--color-hairline)" }}
              >
                <code className="font-mono text-[11px] font-semibold">{call.name}</code>
                <span
                  className="min-w-0 flex-1 truncate font-mono text-[11px]"
                  style={{ color: "var(--color-ink-muted)" }}
                  title={JSON.stringify(call.arguments)}
                >
                  {JSON.stringify(call.arguments)}
                </span>
                <span className="tnum shrink-0">{call.result_count} rows</span>
                <span className="tnum shrink-0" style={{ color: "var(--color-ink-muted)" }}>
                  {call.duration_ms}ms
                </span>
                {!call.ok ? (
                  <span
                    className="w-full text-[11px]"
                    style={{ color: "var(--color-critical-ink)" }}
                  >
                    refused: {call.error}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        </StateView>
      </section>
    </>
  );
}

/* --- Sources -------------------------------------------------------------- */

function SourcesTab() {
  const { business } = useWorkspace();
  const sources = useAsync<SourceStatus[]>(() => intelligence.sources(), [business.id]);

  const rows = sources.data ?? [];
  const total = rows.reduce((sum, item) => sum + item.article_count, 0);
  const failing = rows.filter((item) => item.enabled && item.consecutive_failures > 0);

  const columns: Column<SourceStatus>[] = [
    {
      key: "name",
      header: "Source",
      sortValue: (row) => row.name.toLowerCase(),
      render: (row) => (
        <span>
          <span className="block font-medium">{row.name}</span>
          <span className="block text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {row.domain}
          </span>
        </span>
      ),
    },
    {
      key: "status",
      header: "Status",
      sortValue: (row) => (row.enabled ? row.consecutive_failures : 999),
      render: (row) =>
        !row.enabled ? (
          <Badge tone="neutral">disabled</Badge>
        ) : row.consecutive_failures === 0 ? (
          <Badge tone="good" solid>
            ok{row.last_status ? ` · ${row.last_status}` : ""}
          </Badge>
        ) : (
          <Badge tone="critical" solid>
            {row.consecutive_failures} consecutive failures
          </Badge>
        ),
    },
    {
      key: "articles",
      header: "Articles",
      numeric: true,
      sortValue: (row) => row.article_count,
      render: (row) => row.article_count.toLocaleString("en-PK"),
    },
    {
      key: "fetched",
      header: "Last fetched",
      secondary: true,
      sortValue: (row) => row.last_fetched_at ?? "",
      render: (row) =>
        row.last_fetched_at ? (
          <span title={formatDateTime(row.last_fetched_at)}>
            {relativeTime(row.last_fetched_at)}
          </span>
        ) : (
          <span style={{ color: "var(--color-ink-muted)" }}>never</span>
        ),
    },
  ];

  return (
    <>
      <InfoNote>
        A product that claims to monitor the market should be able to show what it monitors and
        when each source last succeeded. This page is how you check that an empty feed means
        &ldquo;nothing happened&rdquo; rather than &ldquo;ingestion is broken&rdquo;.
      </InfoNote>

      {failing.length > 0 ? (
        <div className="mt-4">
          <ErrorNote>
            {countOf(failing.length, "source")} failing: {failing.map((s) => s.name).join(", ")}.
            Anything those publishers put out is not reaching your feed.
          </ErrorNote>
        </div>
      ) : null}

      <div className="mt-4">
        <StateView
          status={sources.status}
          error={sources.error}
          onRetry={sources.reload}
          isEmpty={rows.length === 0}
          skeleton={<SkeletonTable rows={6} />}
          empty={
            <EmptyState
              title="No sources registered"
              detail="Sources are defined in the backend configuration and synced on startup."
            />
          }
        >
          {rows.some((row) => row.article_count > 0) ? (
            <div className="mb-2.5">
              <Panel
                title="Articles collected per source"
                hint="Since collection began. A source sitting at zero is either new or failing."
              >
                <BarChart
                  unit="articles"
                  data={[...rows]
                    .sort((a, b) => b.article_count - a.article_count)
                    .map((row) => ({
                      key: row.key,
                      label: row.name.replace(/\s*—.*$/, ""),
                      value: row.article_count,
                      slot: 0,
                    }))}
                />
              </Panel>
            </div>
          ) : null}

          <DataTable
            rows={rows}
            columns={columns}
            rowKey={(row) => row.key}
            caption={`${total.toLocaleString("en-PK")} articles collected in total. Only the headline, the publisher's own RSS summary and a link back to the original are stored — article bodies are not, because no publisher has granted permission for that.`}
          />
        </StateView>
      </div>
    </>
  );
}

/* --- Social sources ------------------------------------------------------- */

function SocialSourcesTab() {
  const { business, socialStatus, capabilities } = useWorkspace();
  const watches = useAsync(() => socialApi.watches(), [business.id], {
    enabled: capabilities.social,
  });
  const runs = useAsync(() => socialApi.runs(15), [business.id], {
    enabled: capabilities.social,
  });

  if (!capabilities.social) {
    return (
      <EmptyState
        title="Social collection is not active"
        detail="Social sources are created from your intelligence configuration. Generating one from your business profile is what sets up the watches, where a permitted platform carries anything about your market."
        action={
          <a href="/profile" className="btn-primary btn-sm">
            Open business profile
          </a>
        }
      />
    );
  }

  const platforms = socialStatus?.platforms ?? [];

  return (
    <>
      <SectionHeading
        title="Platforms"
        hint="What can be collected, what cannot, and the basis for each decision."
      />
      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
        {platforms.map((platform) => (
          <PlatformNotice key={platform.key} platform={platform} />
        ))}
      </div>

      <section className="mt-6">
        <SectionHeading
          title="Watched sources"
          hint="Created from your configuration. A platform that declines is disabled rather than retried."
        />
        <StateView
          status={watches.status}
          error={watches.error}
          onRetry={watches.reload}
          isEmpty={(watches.data?.length ?? 0) === 0}
          skeleton={<SkeletonTable rows={4} />}
          empty={
            <EmptyState
              compact
              title="No source is being watched"
              detail="Watches are generated from the intelligence configuration when a permitted platform carries something about your market."
            />
          }
        >
          <ul className="card overflow-hidden">
            {(watches.data ?? []).map((watch) => (
              <li
                key={watch.id}
                className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-4 py-3 not-first:border-t"
                style={{ borderColor: "var(--color-hairline)" }}
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] font-medium">{watch.label}</span>
                  <span
                    className="block truncate text-[11px]"
                    style={{ color: "var(--color-ink-muted)" }}
                  >
                    {watch.platform} · {watch.kind}
                    {watch.reason ? ` — ${watch.reason}` : ""}
                  </span>
                </span>
                <Tag>{watch.origin}</Tag>
                {watch.enabled ? (
                  <Badge tone="good" solid>
                    active
                  </Badge>
                ) : (
                  <Badge tone="neutral" solid title={watch.disabled_reason ?? undefined}>
                    stopped
                  </Badge>
                )}
                <span
                  className="w-28 shrink-0 text-right text-[11px]"
                  style={{ color: "var(--color-ink-muted)" }}
                >
                  {watch.last_collected_at
                    ? relativeTime(watch.last_collected_at)
                    : "not yet read"}
                </span>
              </li>
            ))}
          </ul>
        </StateView>
      </section>

      {(runs.data?.length ?? 0) > 0 ? (
        <section className="mt-6">
          <SectionHeading title="Collection runs" hint="What each attempt returned." />
          <ul className="card overflow-hidden">
            {(runs.data ?? []).map((run) => (
              <li
                key={run.id}
                className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2.5 text-[12px] not-first:border-t"
                style={{ borderColor: "var(--color-hairline)" }}
              >
                <Tag>{run.platform}</Tag>
                {/* The collector records three outcomes: ok, refused (the
                    platform declined) and failed (it broke). They mean
                    different things and are not flattened into one tone. */}
                <Badge
                  tone={
                    run.status === "ok"
                      ? "good"
                      : run.status === "failed"
                        ? "critical"
                        : "warning"
                  }
                  solid
                >
                  {run.status}
                </Badge>
                <span style={{ color: "var(--color-ink-muted)" }}>
                  {relativeTime(run.started_at)}
                </span>
                <span className="tnum ml-auto">
                  {run.items_seen} seen · {run.items_new} new · {run.items_duplicate} duplicate
                </span>
                {run.note ? (
                  <span className="w-full text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
                    {run.note}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </>
  );
}

/* --- Appearance ----------------------------------------------------------- */

function AppearanceTab() {
  const { choice, resolved, setChoice } = useTheme();

  const options: { value: ThemeChoice; label: string; detail: string; icon: React.ReactNode }[] = [
    {
      value: "light",
      label: "Light",
      detail: "Paper: a warm near-white plane with white surfaces.",
      icon: <IconSun size={18} />,
    },
    {
      value: "dark",
      label: "Dark",
      detail: "Ink: a cool near-black plane with lifted surfaces.",
      icon: <IconMoon size={18} />,
    },
    {
      value: "system",
      label: "Match system",
      detail: "Follows your operating system, and changes with it.",
      icon: <IconMonitor size={18} />,
    },
  ];

  return (
    <>
      <Panel
        title="Theme"
        hint="Applies immediately and is remembered for this browser."
      >
        <div className="grid gap-2.5 sm:grid-cols-3">
          {options.map((option) => (
            <button
              key={option.value}
              type="button"
              onClick={() => setChoice(option.value)}
              aria-pressed={choice === option.value}
              className="rounded-lg border p-4 text-left transition-colors"
              style={{
                borderColor:
                  choice === option.value ? "var(--color-accent)" : "var(--color-hairline)",
                backgroundColor:
                  choice === option.value ? "var(--color-accent-wash)" : "var(--color-surface)",
              }}
            >
              <span
                className="flex items-center justify-between"
                style={{
                  color:
                    choice === option.value ? "var(--color-accent-ink)" : "var(--color-ink-soft)",
                }}
              >
                {option.icon}
                {choice === option.value ? <IconCheck size={15} /> : null}
              </span>
              <span className="mt-2.5 block text-[13px] font-semibold">{option.label}</span>
              <span
                className="mt-0.5 block text-[11px] leading-relaxed"
                style={{ color: "var(--color-ink-muted)" }}
              >
                {option.detail}
              </span>
            </button>
          ))}
        </div>

        <Note className="mt-4">
          Currently showing the {resolved} theme. The choice is stored in a cookie so the server
          can apply it before the first paint — which is why switching does not flash.
        </Note>
      </Panel>

      <div className="mt-5">
        <Panel title="Charts and colour" hint="How data is coloured, and why.">
          <ul className="space-y-2.5 text-[13px] leading-relaxed">
            <li>
              Series colours follow a fixed, colour-blind-safe order. A category keeps the same
              colour wherever it appears, so a swatch means the same thing on every page.
            </li>
            <li>
              Nothing is encoded by colour alone: a direction always carries an arrow and a word
              as well as a hue.
            </li>
            <li>
              Rising input costs are shown in the alarming colour and falling costs in the
              reassuring one — the opposite of a stock ticker, because these tables are read by
              the buyer.
            </li>
          </ul>
        </Panel>
      </div>
    </>
  );
}

/* --- Account -------------------------------------------------------------- */

function AccountTab() {
  const { user, logout } = useAuth();
  const { business } = useWorkspace();

  return (
    <div className="grid items-start gap-5 lg:grid-cols-2">
      <Panel title="Account" hint="Who is signed in.">
        <dl className="divide-y" style={{ borderColor: "var(--color-hairline)" }}>
          <Row label="Name" value={user?.full_name ?? "not set"} />
          <Row label="Email" value={user?.email ?? "—"} />
          <Row label="Member since" value={formatDate(user?.created_at)} />
          <Row label="Last sign-in" value={formatDate(user?.last_login_at)} />
        </dl>
        <button
          type="button"
          onClick={() => void logout()}
          className="btn-ghost mt-4 w-full"
        >
          Sign out
        </button>
      </Panel>

      <Panel title="Workspace" hint="The business this account owns.">
        <dl className="divide-y" style={{ borderColor: "var(--color-hairline)" }}>
          <Row label="Business" value={business.name} />
          <Row label="Industry" value={humanise(business.category_key)} />
          <Row label="City" value={humanise(business.city_key)} />
          <Row label="Set up" value={formatDate(business.created_at)} />
          <Row
            label="Configuration"
            value={business.config_version ? `v${business.config_version}` : "none"}
          />
        </dl>
        <a href="/profile" className="btn-ghost mt-4 w-full">
          Edit business profile
        </a>
      </Panel>

      <div className="lg:col-span-2">
        <Panel title="Session and data handling" hint="How this product treats your session.">
          <ul className="space-y-2.5 text-[13px] leading-relaxed">
            <li>
              The access token is held in memory only, never in local storage or a readable
              cookie, so an injected script cannot steal your session.
            </li>
            <li>
              The refresh cookie is httpOnly and rotated on every use; a replayed token revokes
              every session on the account.
            </li>
            <li>
              Revenue figures in your profile are stored encrypted and shown only to you.
            </li>
            <li>
              Dashboard layout, alert thresholds and theme are per-browser preferences and are
              not sent to the server.
            </li>
          </ul>
          <Note className="mt-4 flex items-center gap-1.5">
            <IconExternal size={12} />
            Source links on every card open the original publisher in a new tab, with no
            referrer passed on.
          </Note>
        </Panel>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <dt className="text-[12px]" style={{ color: "var(--color-ink-muted)" }}>
        {label}
      </dt>
      <dd className="text-right text-[13px]">{value}</dd>
    </div>
  );
}
