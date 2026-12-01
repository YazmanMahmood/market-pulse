"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { AlertInbox, AlertRulesPanel } from "@/components/alert-rules";
import { AppShell } from "@/components/app-shell";
import { EmptyState } from "@/components/intelligence";
import { WatchlistPanel } from "@/components/watchlist";
import { IconAlerts, IconChevronRight, IconExternal } from "@/components/icons";
import {
  Badge,
  Chip,
  InfoNote,
  Note,
  PageHeader,
  Panel,
  SectionHeading,
  Segmented,
  SelectField,
  SkeletonCards,
  Stat,
  StateView,
  Toggle,
} from "@/components/ui";
import {
  ai,
  intelligence,
  prices as pricesApi,
  projects as projectsApi,
  socialReports,
} from "@/lib/api";
import {
  ALERT_KIND_LABEL,
  buildAlerts,
  useAlertPreferences,
  useSeenAlerts,
  type Alert,
  type AlertKind,
  type AlertSeverity,
} from "@/lib/alerts";
import { countOf, formatDate, hostOf, relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * Alerts.
 *
 * There is no alerts table behind this page, and it says so. An alert is a
 * view over rows the platform already collected: a finding the analyser
 * marked critical, a price that moved past the reader's own threshold, a
 * project assessed as a threat. Every row links back to the section it came
 * from, and the preferences that decide what counts live in this browser
 * because there is no endpoint to store them against.
 *
 * Saying that plainly is better than implying a server-side subscription
 * that does not exist — a reader who thinks they will be emailed, and is
 * not, has been misled by the interface.
 */

const SEVERITY_TONE = { critical: "critical", high: "serious", medium: "neutral" } as const;

const SEVERITY_LABEL: Record<AlertSeverity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
};

const KINDS = Object.keys(ALERT_KIND_LABEL) as AlertKind[];

/**
 * Two kinds of alert now coexist, and the tab makes the difference legible.
 *
 * **Rules** are server-side and standing: a rule you wrote, evaluated
 * against every match, with the alert stored and the reason recorded. That
 * is the one that survives closing the browser.
 *
 * **Thresholds** is the original derived view — a filter applied in this
 * browser over rows the other sections already hold. It is kept because it
 * needs no setup and answers "what is loud right now" immediately, and
 * because deleting a working view to make room for a new one is not an
 * improvement. Each tab says which it is rather than leaving a reader to
 * discover that one of them never emails anybody.
 */
export default function AlertsPage() {
  const [tab, setTab] = useState<"rules" | "thresholds">("rules");

  return (
    <AppShell title="Alerts">
      <PageHeader
        title="Alerts"
        description="What interrupts you, and why. Rules are stored on the server; thresholds are a live view over collected rows, held in this browser."
        actions={
          <Segmented
            label="View"
            value={tab}
            onChange={setTab}
            options={[
              { value: "rules" as const, label: "Rules", title: "Standing rules, stored" },
              {
                value: "thresholds" as const,
                label: "Thresholds",
                title: "A live view over what is already collected",
              },
            ]}
          />
        }
      />
      {tab === "rules" ? <RulesBody /> : <AlertsBody />}
    </AppShell>
  );
}

function RulesBody() {
  const [nonce, setNonce] = useState(0);
  return (
    <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_24rem]">
      <div className="min-w-0">
        <AlertInbox key={nonce} />
      </div>
      <div className="space-y-5">
        <AlertRulesPanel onChanged={() => setNonce((value) => value + 1)} />
        <WatchlistPanel />
      </div>
    </div>
  );
}

function AlertsBody() {
  const { business, capabilities } = useWorkspace();
  const { preferences, update, reset } = useAlertPreferences(business.id);
  const { seen, markSeen } = useSeenAlerts(business.id);

  const [kind, setKind] = useState<AlertKind | "">("");
  const [onlyUnseen, setOnlyUnseen] = useState(false);

  const sources = useAsync(
    () =>
      Promise.all([
        ai.findings({ limit: 50 }).catch(() => ({ items: [], total: 0, limit: 0, offset: 0 })),
        intelligence
          .feed({ limit: 100 })
          .catch(() => ({ items: [], total: 0, limit: 0, offset: 0 })),
        capabilities.prices
          ? pricesApi
              .list({ limit: 100 })
              .catch(() => ({ items: [], total: 0, limit: 0, offset: 0 }))
          : Promise.resolve({ items: [], total: 0, limit: 0, offset: 0 }),
        capabilities.projects
          ? projectsApi
              .list({ limit: 100 })
              .catch(() => ({ items: [], total: 0, limit: 0, offset: 0 }))
          : Promise.resolve({ items: [], total: 0, limit: 0, offset: 0 }),
        capabilities.social ? socialReports.events().catch(() => []) : Promise.resolve([]),
      ]),
    [business.id, capabilities.prices, capabilities.projects, capabilities.social],
  );

  const alerts = useMemo(() => {
    if (!sources.data) return [];
    const [findings, feed, prices, projects, events] = sources.data;
    return buildAlerts(
      {
        findings: findings.items,
        insights: feed.items,
        prices: prices.items,
        projects: projects.items,
        socialEvents: events,
      },
      preferences,
    );
  }, [sources.data, preferences]);

  // Everything on screen counts as read once it has been rendered here.
  useEffect(() => {
    if (alerts.length === 0) return;
    const timer = window.setTimeout(() => markSeen(alerts.map((alert) => alert.id)), 1200);
    return () => window.clearTimeout(timer);
  }, [alerts, markSeen]);

  const byKind = useMemo(() => {
    const counts = new Map<AlertKind, number>();
    for (const alert of alerts) counts.set(alert.kind, (counts.get(alert.kind) ?? 0) + 1);
    return counts;
  }, [alerts]);

  const visible = useMemo(
    () =>
      alerts
        .filter((alert) => !kind || alert.kind === kind)
        .filter((alert) => !onlyUnseen || !seen.has(alert.id)),
    [alerts, kind, onlyUnseen, seen],
  );

  const critical = alerts.filter((alert) => alert.severity === "critical").length;
  const high = alerts.filter((alert) => alert.severity === "high").length;
  const unseenCount = alerts.filter((alert) => !seen.has(alert.id)).length;

  return (
    <>
      <div className="mb-4 flex justify-end">
        <Segmented
          label="Scope"
          value={onlyUnseen ? "new" : "all"}
          onChange={(next) => setOnlyUnseen(next === "new")}
          options={[
            { value: "all", label: "All" },
            { value: "new", label: `New${unseenCount > 0 ? ` (${unseenCount})` : ""}` },
          ]}
        />
      </div>

      <div className="stagger grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          label="Active alerts"
          value={alerts.length}
          icon={<IconAlerts size={15} />}
          caption={`in the last ${preferences.windowDays} days`}
        />
        <Stat label="Critical" value={critical} caption="highest assessed impact" />
        <Stat label="High" value={high} caption="worth a decision this week" />
        <Stat
          label="Price threshold"
          value={`${preferences.priceThreshold}%`}
          caption="a move this large raises an alert"
        />
      </div>

      <div className="mt-5 grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_21rem]">
        <div className="min-w-0">
          <div className="mb-4 flex flex-wrap gap-2 no-print">
            <Chip selected={kind === ""} onClick={() => setKind("")} count={alerts.length}>
              Everything
            </Chip>
            {KINDS.filter((item) => (byKind.get(item) ?? 0) > 0).map((item) => (
              <Chip
                key={item}
                selected={kind === item}
                count={byKind.get(item)}
                onClick={() => setKind(kind === item ? "" : item)}
              >
                {ALERT_KIND_LABEL[item]}
              </Chip>
            ))}
          </div>

          <StateView
            status={sources.status}
            error={sources.error}
            refreshing={sources.refreshing}
            onRetry={sources.reload}
            isEmpty={visible.length === 0}
            skeleton={<SkeletonCards count={4} lines={2} />}
            empty={
              alerts.length === 0 ? (
                <EmptyState
                  icon={<IconAlerts size={20} />}
                  title="Nothing has crossed your thresholds"
                  detail={`No collected item in the last ${preferences.windowDays} days was assessed at ${SEVERITY_LABEL[preferences.minSeverity].toLowerCase()} impact or above, and no tracked price moved more than ${preferences.priceThreshold}%. That is a real answer rather than an empty page — the settings beside this list are what widen it.`}
                />
              ) : (
                <EmptyState
                  compact
                  title={onlyUnseen ? "Nothing new" : "No alert of that kind"}
                  detail={
                    onlyUnseen
                      ? "Every active alert has already been seen. Switch to All to review them."
                      : "Pick another category, or clear the filter to see everything active."
                  }
                />
              )
            }
          >
            <ul className="stagger space-y-2.5">
              {visible.map((alert) => (
                <AlertRow key={alert.id} alert={alert} unseen={!seen.has(alert.id)} />
              ))}
            </ul>
          </StateView>
        </div>

        {/* --- Preferences ------------------------------------------------ */}
        <div className="space-y-5 no-print">
          <Panel
            title="What raises an alert"
            hint="Applies immediately to the list beside this."
          >
            <div className="space-y-3.5">
              <SelectField
                label="Minimum impact"
                value={preferences.minSeverity}
                options={[
                  { value: "critical", label: "Critical only" },
                  { value: "high", label: "High and above" },
                  { value: "medium", label: "Medium and above" },
                ]}
                onChange={(next) => update({ minSeverity: next as AlertSeverity })}
              />

              <SelectField
                label="Price movement threshold"
                value={String(preferences.priceThreshold)}
                options={[
                  { value: "2", label: "2% or more" },
                  { value: "5", label: "5% or more" },
                  { value: "10", label: "10% or more" },
                  { value: "20", label: "20% or more" },
                ]}
                onChange={(next) => update({ priceThreshold: Number(next) })}
                hint="Measured against the previous stored reading for that product."
              />

              <SelectField
                label="Look back"
                value={String(preferences.windowDays)}
                options={[
                  { value: "7", label: "Last 7 days" },
                  { value: "30", label: "Last 30 days" },
                  { value: "90", label: "Last 90 days" },
                ]}
                onChange={(next) => update({ windowDays: Number(next) })}
              />
            </div>
          </Panel>

          <Panel title="Alert categories" hint="Switch off anything you do not want surfaced.">
            <div className="space-y-3">
              {KINDS.map((item) => (
                <Toggle
                  key={item}
                  label={ALERT_KIND_LABEL[item]}
                  checked={preferences.kinds[item]}
                  onChange={(next) => update({ kinds: { [item]: next } })}
                  description={
                    (byKind.get(item) ?? 0) > 0
                      ? `${countOf(byKind.get(item) ?? 0, "active alert")}`
                      : "nothing active"
                  }
                />
              ))}
            </div>
            <button type="button" onClick={reset} className="btn-ghost btn-sm mt-4 w-full">
              Reset to defaults
            </button>
          </Panel>

          <InfoNote>
            These preferences are stored in this browser. There is no server-side alert
            subscription in this platform, so nothing is emailed or pushed — saying so is better
            than implying a delivery that will never arrive.
          </InfoNote>
        </div>
      </div>

      <section className="mt-6">
        <SectionHeading
          title="Where alerts come from"
          hint="Each one is a row already visible in another section, promoted here by your thresholds."
        />
        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
          <SourcePanel
            title="Agent findings"
            detail="Developments the monitoring agent assessed at high or critical impact."
            href="/intelligence?tab=findings"
          />
          <SourcePanel
            title="Matched coverage"
            detail="Regulatory changes, competitor news and risks matched to your profile."
            href="/intelligence"
          />
          {capabilities.prices ? (
            <SourcePanel
              title="Price movements"
              detail="Any tracked product that moved more than your threshold against its previous reading."
              href="/prices"
            />
          ) : null}
          {capabilities.projects ? (
            <SourcePanel
              title="Project assessments"
              detail="Announcements assessed as a material opportunity or threat for you."
              href="/projects"
            />
          ) : null}
          {capabilities.social ? (
            <SourcePanel
              title="Social reports"
              detail="Grouped social developments, including competitor activity."
              href="/social"
            />
          ) : null}
        </div>
      </section>
    </>
  );
}

function AlertRow({ alert, unseen }: { alert: Alert; unseen: boolean }) {
  return (
    <li>
      <Link
        href={alert.href}
        className="card card-hover group block p-4"
        style={
          unseen
            ? { borderColor: "color-mix(in oklch, var(--color-accent) 40%, transparent)" }
            : undefined
        }
      >
        <span className="flex flex-wrap items-center gap-2">
          <Badge tone={SEVERITY_TONE[alert.severity]} solid>
            {SEVERITY_LABEL[alert.severity]}
          </Badge>
          <span className="pill">{ALERT_KIND_LABEL[alert.kind]}</span>
          {unseen ? (
            <span
              className="inline-flex items-center gap-1 text-[11px] font-semibold"
              style={{ color: "var(--color-accent-ink)" }}
            >
              <span
                aria-hidden
                className="size-1.5 rounded-full"
                style={{ backgroundColor: "var(--color-accent)" }}
              />
              new
            </span>
          ) : null}
          <span
            className="ml-auto shrink-0 text-[11px]"
            style={{ color: "var(--color-ink-muted)" }}
            title={formatDate(alert.at)}
          >
            {relativeTime(alert.at)}
          </span>
        </span>

        <span className="mt-2 flex items-start gap-2">
          <span className="min-w-0 flex-1">
            <span className="block text-[14px] leading-snug font-semibold">{alert.title}</span>
            <span
              className="mt-1 block text-[12px] leading-relaxed"
              style={{ color: "var(--color-ink-soft)" }}
            >
              {alert.detail}
            </span>
          </span>
          <IconChevronRight
            size={15}
            className="mt-1 shrink-0 opacity-0 transition-opacity group-hover:opacity-60"
          />
        </span>

        {alert.source ? (
          <span
            className="mt-2.5 flex items-center gap-1 border-t pt-2 text-[11px]"
            style={{ borderColor: "var(--color-hairline)", color: "var(--color-ink-muted)" }}
          >
            {alert.source.name}
            {alert.source.url ? (
              <>
                <span aria-hidden>·</span>
                {hostOf(alert.source.url)}
                <IconExternal size={10} />
              </>
            ) : null}
          </span>
        ) : null}
      </Link>
    </li>
  );
}

function SourcePanel({
  title,
  detail,
  href,
}: {
  title: string;
  detail: string;
  href: string;
}) {
  return (
    <Link href={href} className="card card-hover block p-4">
      <p className="text-[13px] font-semibold">{title}</p>
      <Note className="mt-1">{detail}</Note>
    </Link>
  );
}
