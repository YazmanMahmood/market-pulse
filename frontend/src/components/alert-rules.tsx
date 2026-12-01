"use client";

import { useCallback, useMemo, useState } from "react";

import { IconAlerts, IconClose, IconPlus, IconRefresh } from "@/components/icons";
import { CATEGORY_LABELS, IMPACT_LABELS } from "@/components/intelligence";
import {
  Badge,
  Chip,
  EmptyState,
  ErrorNote,
  InfoNote,
  Note,
  Panel,
  SelectField,
  SkeletonCards,
  StateView,
  Tag,
} from "@/components/ui";
import {
  alerts as alertsApi,
  ApiError,
  search as searchApi,
  type AlertRule,
  type AlertRuleInput,
  type ImpactLevel,
  type InsightCategory,
  type ServerAlert,
} from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

/**
 * Alert rules, and the inbox they fill.
 *
 * The rule editor exists because the business-event taxonomy made a whole
 * class of instruction expressible for the first time. "Tell me about any
 * supply disruption" could not be written before it: every industry named
 * the concept differently, so the filter would have had to be rewritten per
 * industry and would still have missed the ones it did not know about.
 *
 * Two bits of honesty the UI must carry, because the backend already does:
 *
 * - **An empty filter does not filter.** A rule with nothing ticked is
 *   "everything at or above this impact", which is a real thing to want and
 *   is why the daily cap is on the same form rather than buried.
 * - **A channel with no provider says so.** Picking email does not send an
 *   email; the rule still works and still fills the inbox. Letting the
 *   selector imply otherwise would be the single most misleading thing on
 *   the page.
 */

const IMPACTS: ImpactLevel[] = ["low", "medium", "high", "critical"];

const EMPTY_RULE: AlertRuleInput = {
  name: "",
  enabled: true,
  channel: "in_app",
  min_impact: "high",
  event_taxonomy_keys: [],
  categories: [],
  region_keys: [],
  input_keys: [],
  requires_watch_topic: false,
  max_per_day: 10,
};

function toggle(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
}

export function AlertRulesPanel({ onChanged }: { onChanged?: () => void }) {
  const rules = useAsync(() => alertsApi.rules(), []);
  const taxonomy = useAsync(() => searchApi.eventTaxonomy(), []);
  const [draft, setDraft] = useState<AlertRuleInput | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const typesByGroup = useMemo(() => {
    const grouped = new Map<string, { key: string; label: string; description: string }[]>();
    for (const type of taxonomy.data?.types ?? []) {
      const list = grouped.get(type.group) ?? [];
      list.push({ key: type.key, label: type.label, description: type.description });
      grouped.set(type.group, list);
    }
    return grouped;
  }, [taxonomy.data]);

  const save = useCallback(async () => {
    if (!draft || busy) return;
    setBusy(true);
    setError(null);
    try {
      if (editing) await alertsApi.replaceRule(editing, draft);
      else await alertsApi.createRule(draft);
      setDraft(null);
      setEditing(null);
      rules.reload();
      onChanged?.();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not save that rule.");
    } finally {
      setBusy(false);
    }
  }, [busy, draft, editing, onChanged, rules]);

  const remove = useCallback(
    async (rule: AlertRule) => {
      setError(null);
      try {
        await alertsApi.deleteRule(rule.id);
        rules.reload();
        onChanged?.();
      } catch (caught) {
        setError(caught instanceof ApiError ? caught.message : "Could not delete that rule.");
      }
    },
    [onChanged, rules],
  );

  return (
    <Panel
      title="Alert rules"
      hint="What is worth interrupting you about. Rules run against what has already been collected, not only against what arrives next."
      action={
        draft === null ? (
          <button
            type="button"
            className="btn-ghost btn-sm"
            onClick={() => {
              setEditing(null);
              setDraft({ ...EMPTY_RULE });
            }}
          >
            <IconPlus size={12} />
            New rule
          </button>
        ) : null
      }
    >
      <div className="space-y-4">
        {error ? <ErrorNote>{error}</ErrorNote> : null}

        {draft ? (
          <form
            className="rounded-lg border p-3.5"
            style={{ borderColor: "var(--color-hairline)" }}
            onSubmit={(event) => {
              event.preventDefault();
              void save();
            }}
          >
            <div className="flex flex-wrap items-end gap-3">
              <div className="min-w-48 flex-1">
                <label className="label mb-1.5 block" htmlFor="rule-name">
                  Name this rule
                </label>
                <input
                  id="rule-name"
                  className="input w-full"
                  value={draft.name}
                  maxLength={120}
                  placeholder="Any supply disruption affecting diesel"
                  onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                />
              </div>
              <div className="w-36">
                <SelectField
                  label="At or above"
                  value={draft.min_impact}
                  options={IMPACTS.map((level) => ({
                    value: level,
                    label: IMPACT_LABELS[level],
                  }))}
                  onChange={(next) => setDraft({ ...draft, min_impact: next as ImpactLevel })}
                />
              </div>
              <div className="w-36">
                <SelectField
                  label="Deliver by"
                  value={draft.channel}
                  options={[
                    { value: "in_app", label: "In app" },
                    { value: "email", label: "Email" },
                    { value: "whatsapp", label: "WhatsApp" },
                  ]}
                  onChange={(next) =>
                    setDraft({ ...draft, channel: next as AlertRuleInput["channel"] })
                  }
                />
              </div>
              <div className="w-28">
                <label className="label mb-1.5 block" htmlFor="rule-cap">
                  Max a day
                </label>
                <input
                  id="rule-cap"
                  type="number"
                  min={1}
                  max={50}
                  className="input w-full"
                  value={draft.max_per_day}
                  onChange={(event) =>
                    setDraft({ ...draft, max_per_day: Number(event.target.value) || 1 })
                  }
                />
              </div>
            </div>

            {draft.channel !== "in_app" ? (
              <InfoNote>
                No provider is configured for {draft.channel === "email" ? "email" : "WhatsApp"},
                so nothing will be sent. The rule still works and the alert still appears in
                the list below, marked with the channel you asked for.
              </InfoNote>
            ) : null}

            <div className="mt-4 space-y-3">
              <div>
                <p className="label mb-1.5">What happened</p>
                <div className="space-y-2">
                  {[...typesByGroup.entries()].map(([group, types]) => (
                    <div key={group}>
                      <p
                        className="mb-1 text-[11px]"
                        style={{ color: "var(--color-ink-muted)" }}
                      >
                        {taxonomy.data?.groups.find((item) => item.key === group)?.label ??
                          group}
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {types.map((type) => (
                          <span key={type.key} title={type.description}>
                            <Chip
                              selected={draft.event_taxonomy_keys.includes(type.key)}
                              onClick={() =>
                                setDraft({
                                  ...draft,
                                  event_taxonomy_keys: toggle(
                                    draft.event_taxonomy_keys,
                                    type.key,
                                  ),
                                })
                              }
                            >
                              {type.label}
                            </Chip>
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div>
                <p className="label mb-1.5">Kind</p>
                <div className="flex flex-wrap gap-1.5">
                  {(Object.keys(CATEGORY_LABELS) as InsightCategory[]).map((category) => (
                    <Chip
                      key={category}
                      selected={draft.categories.includes(category)}
                      onClick={() =>
                        setDraft({ ...draft, categories: toggle(draft.categories, category) })
                      }
                    >
                      {CATEGORY_LABELS[category]}
                    </Chip>
                  ))}
                </div>
              </div>

              <label className="flex items-center gap-2 text-[13px]">
                <input
                  type="checkbox"
                  checked={draft.requires_watch_topic}
                  onChange={(event) =>
                    setDraft({ ...draft, requires_watch_topic: event.target.checked })
                  }
                />
                Only when the story names something on my watchlist
              </label>
            </div>

            <Note className="mt-3">
              Anything left unticked is not filtered on. A rule with nothing ticked alerts on
              everything at or above {IMPACT_LABELS[draft.min_impact]} impact, which is what
              the daily cap is for.
            </Note>

            <div className="mt-3 flex gap-2">
              <button
                type="submit"
                className="btn-primary btn-sm"
                disabled={busy || draft.name.trim().length === 0}
              >
                {editing ? "Save changes" : "Create rule"}
              </button>
              <button
                type="button"
                className="btn-ghost btn-sm"
                onClick={() => {
                  setDraft(null);
                  setEditing(null);
                }}
              >
                Cancel
              </button>
            </div>
          </form>
        ) : null}

        <StateView
          status={rules.status}
          error={rules.error}
          refreshing={rules.refreshing}
          onRetry={rules.reload}
          skeleton={<SkeletonCards count={2} lines={2} />}
          isEmpty={(rules.data ?? []).length === 0 && draft === null}
          empty={
            <Note>
              No rules yet. Without one, nothing here interrupts you — the feed and search
              still show everything that was collected.
            </Note>
          }
        >
          <ul>
            {(rules.data ?? []).map((rule) => (
              <li
                key={rule.id}
                className="py-3 not-first:border-t"
                style={{ borderColor: "var(--color-hairline)" }}
              >
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                  <span className="min-w-0 flex-1 truncate text-[13px] font-medium">
                    {rule.name}
                  </span>
                  {!rule.enabled ? <Badge tone="neutral">off</Badge> : null}
                  {!rule.channel_can_deliver ? (
                    <Badge tone="warning">
                      <span title="No provider is configured for this channel. Alerts still appear here.">
                        {rule.channel} not configured
                      </span>
                    </Badge>
                  ) : null}
                  <span
                    className="tnum shrink-0 text-[11px]"
                    style={{ color: "var(--color-ink-muted)" }}
                  >
                    {rule.fired_count === 0
                      ? "never fired"
                      : `fired ${rule.fired_count}× · ${relativeTime(rule.last_fired_at)}`}
                  </span>
                  <button
                    type="button"
                    className="btn-ghost btn-sm"
                    onClick={() => {
                      setEditing(rule.id);
                      setDraft({ ...rule });
                    }}
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    onClick={() => void remove(rule)}
                    aria-label={`Delete ${rule.name}`}
                    style={{ color: "var(--color-ink-muted)" }}
                  >
                    <IconClose size={12} />
                  </button>
                </div>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  <Tag>{IMPACT_LABELS[rule.min_impact]}+</Tag>
                  <Tag>max {rule.max_per_day}/day</Tag>
                  {rule.requires_watch_topic ? <Tag>on watchlist only</Tag> : null}
                  {rule.event_taxonomy_keys.length === 0 && rule.categories.length === 0 ? (
                    <Tag>no filters — everything at this impact</Tag>
                  ) : null}
                  {rule.event_taxonomy_keys.map((key) => (
                    <Tag key={key}>
                      {taxonomy.data?.types.find((type) => type.key === key)?.label ??
                        key.replace(/_/g, " ")}
                    </Tag>
                  ))}
                </div>
              </li>
            ))}
          </ul>
        </StateView>
      </div>
    </Panel>
  );
}

export function AlertInbox() {
  const inbox = useAsync(() => alertsApi.list({ limit: 50 }), []);
  const [busy, setBusy] = useState(false);

  const evaluate = useCallback(async () => {
    setBusy(true);
    try {
      const page = await alertsApi.evaluate();
      inbox.set(page);
    } finally {
      setBusy(false);
    }
  }, [inbox]);

  const markAll = useCallback(async () => {
    const page = await alertsApi.markAllRead();
    inbox.set(page);
  }, [inbox]);

  const page = inbox.data;

  return (
    <Panel
      title="Rule alerts"
      hint="Raised by your own rules, and by the monitoring agent and the social reader. Each one links back to the story behind it."
      action={
        <div className="flex gap-2">
          <button type="button" className="btn-ghost btn-sm" disabled={busy} onClick={() => void evaluate()}>
            <IconRefresh size={12} />
            {busy ? "Checking…" : "Check now"}
          </button>
          {page && page.unread > 0 ? (
            <button type="button" className="btn-ghost btn-sm" onClick={() => void markAll()}>
              Mark all read
            </button>
          ) : null}
        </div>
      }
    >
      <StateView
        status={inbox.status}
        error={inbox.error}
        refreshing={inbox.refreshing}
        onRetry={inbox.reload}
        skeleton={<SkeletonCards count={3} lines={2} />}
        isEmpty={(page?.items ?? []).length === 0}
        empty={
          <EmptyState
            compact
            icon={<IconAlerts size={18} />}
            title="Nothing raised"
            detail="No rule has fired yet. Use “Check now” to run your rules over what has already been collected — a new rule has nothing to react to until something arrives otherwise."
          />
        }
      >
        <ul>
          {(page?.items ?? []).map((alert) => (
            <AlertRow key={alert.id} alert={alert} onRead={() => inbox.reload()} />
          ))}
        </ul>
      </StateView>
    </Panel>
  );
}

function AlertRow({ alert, onRead }: { alert: ServerAlert; onRead: () => void }) {
  const [open, setOpen] = useState(false);

  return (
    <li
      className="py-3 not-first:border-t"
      style={{ borderColor: "var(--color-hairline)" }}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        {alert.read_at === null ? <Badge tone="accent" solid>new</Badge> : null}
        <span className="min-w-0 flex-1 text-[13px] font-medium">{alert.title}</span>
        {alert.rule_name ? (
          <Tag>{alert.rule_name}</Tag>
        ) : (
          <Tag title="Raised by the monitoring agent or the social reader, not by one of your rules">
            automatic
          </Tag>
        )}
        <span
          className="shrink-0 text-[11px]"
          style={{ color: "var(--color-ink-muted)" }}
        >
          {relativeTime(alert.created_at)}
        </span>
        <button
          type="button"
          className="btn-ghost btn-sm"
          onClick={async () => {
            setOpen((value) => !value);
            if (alert.read_at === null) {
              await alertsApi.markRead(alert.id);
              onRead();
            }
          }}
        >
          {open ? "Hide" : "Open"}
        </button>
      </div>

      {alert.failure_reason ? <Note className="mt-1">{alert.failure_reason}</Note> : null}

      {open ? (
        <div
          className="animate-fade mt-2 rounded-lg p-3"
          style={{ backgroundColor: "var(--color-sunken)" }}
        >
          {alert.body ? (
            <p className="text-[12px] leading-relaxed whitespace-pre-line">{alert.body}</p>
          ) : null}
          {alert.reasons.length > 0 ? (
            <ul className="mt-2 space-y-1">
              {alert.reasons.map((reason) => (
                <li
                  key={reason.kind + reason.detail}
                  className="text-[11px]"
                  style={{ color: "var(--color-ink-soft)" }}
                >
                  <span style={{ color: "var(--color-ink-muted)" }}>{reason.kind}:</span>{" "}
                  {reason.detail}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}
