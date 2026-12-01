"use client";

import { useCallback, useState } from "react";

import { IconClose, IconPlus } from "@/components/icons";
import {
  Badge,
  ErrorNote,
  Note,
  Panel,
  SelectField,
  SkeletonTable,
  StateView,
  Tag,
} from "@/components/ui";
import {
  ApiError,
  NAMED_PARTY_KINDS,
  WATCH_KIND_LABELS,
  watchlist as watchlistApi,
  type WatchKind,
  type WatchTopic,
} from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

/**
 * The watchlist: what this business asked to be watched, in its own words.
 *
 * Two things on this panel are load-bearing rather than decorative.
 *
 * **The match count.** A watch that has never fired is the thing an owner
 * most needs to see, because a mistyped supplier name and a supplier who
 * has not been in the news look identical without it. It is shown on every
 * row, including the zeroes.
 *
 * **The kind, explained.** A competitor, supplier, customer or
 * organisation names a specific party, and one of those in a headline can
 * carry a story past the industry gate — the only place in the product
 * where that happens. A keyword or a topic is subject matter and never
 * crosses it. The owner is told which they are choosing, because the
 * difference changes what they will see.
 */

const KIND_OPTIONS = (Object.keys(WATCH_KIND_LABELS) as WatchKind[]).map((kind) => ({
  value: kind,
  label: WATCH_KIND_LABELS[kind],
}));

function kindHelp(kind: WatchKind): string {
  return NAMED_PARTY_KINDS.includes(kind)
    ? "Names a specific organisation. When one appears in a headline, the story reaches you even if it was filed under another industry."
    : "Subject matter. Raises how high a story ranks in your feed, but only within your own industry.";
}

export function WatchlistPanel() {
  const topics = useAsync(() => watchlistApi.list(), []);
  const [kind, setKind] = useState<WatchKind>("competitor");
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const add = useCallback(async () => {
    const text = label.trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    try {
      await watchlistApi.add({ kind, label: text });
      setLabel("");
      topics.reload();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not add that.");
    } finally {
      setBusy(false);
    }
  }, [busy, kind, label, topics]);

  const remove = useCallback(
    async (topic: WatchTopic) => {
      setError(null);
      try {
        await watchlistApi.remove(topic.id);
        topics.reload();
      } catch (caught) {
        setError(caught instanceof ApiError ? caught.message : "Could not remove that.");
      }
    },
    [topics],
  );

  const toggleNotify = useCallback(
    async (topic: WatchTopic, notify: boolean) => {
      setError(null);
      try {
        await watchlistApi.update(topic.id, { notify });
        topics.reload();
      } catch (caught) {
        setError(caught instanceof ApiError ? caught.message : "Could not save that.");
      }
    },
    [topics],
  );

  const data = topics.data;
  const full = data ? data.active_count >= data.max_topics : false;

  return (
    <Panel
      title="Watchlist"
      hint="Competitors, suppliers, customers and subjects you want followed by name"
    >
      <div className="space-y-4">
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            void add();
          }}
        >
          <div className="w-40">
            <SelectField
              label="Kind"
              value={kind}
              options={KIND_OPTIONS}
              onChange={(next) => setKind(next as WatchKind)}
            />
          </div>
          <div className="min-w-48 flex-1">
            <label className="label mb-1.5 block" htmlFor="watch-label">
              Name or term
            </label>
            <input
              id="watch-label"
              className="input w-full"
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              placeholder="Attock Refinery"
              maxLength={160}
              disabled={full}
            />
          </div>
          <button
            type="submit"
            className="btn-primary btn-sm"
            disabled={busy || full || label.trim().length < 3}
          >
            <IconPlus size={12} />
            Add
          </button>
        </form>

        <Note>{kindHelp(kind)}</Note>
        {full ? (
          <ErrorNote>
            {data?.max_topics} watched terms is the limit. Every active term is scanned
            against every story, and a list this long stops narrowing anything — remove one
            first.
          </ErrorNote>
        ) : null}
        {error ? <ErrorNote>{error}</ErrorNote> : null}

        <StateView
          status={topics.status}
          error={null}
          refreshing={topics.refreshing}
          onRetry={topics.reload}
          skeleton={<SkeletonTable rows={3} />}
          isEmpty={(data?.topics ?? []).length === 0}
          empty={
            <Note>
              Nothing watched yet. Setup fills this in from the competitors and departments
              it found; anything you add here survives the next rebuild.
            </Note>
          }
        >
          <ul>
            {(data?.topics ?? []).map((topic) => (
              <li
                key={topic.id}
                className="flex flex-wrap items-center gap-x-3 gap-y-1.5 py-2.5 not-first:border-t"
                style={{ borderColor: "var(--color-hairline)" }}
              >
                <Tag>{WATCH_KIND_LABELS[topic.kind]}</Tag>
                <span className="min-w-0 flex-1 truncate text-[13px] font-medium">
                  {topic.label}
                </span>
                {topic.origin === "generated" ? (
                  <Badge tone="neutral">
                    <span title="Added by setup. Replaced the next time the configuration is rebuilt.">
                      from setup
                    </span>
                  </Badge>
                ) : null}
                <span
                  className="tnum shrink-0 text-[11px]"
                  style={{ color: "var(--color-ink-muted)" }}
                  title={
                    topic.last_matched_at
                      ? `Last seen ${relativeTime(topic.last_matched_at)}`
                      : "This term has never appeared in a collected story"
                  }
                >
                  {topic.match_count === 0
                    ? "never matched"
                    : `${topic.match_count} ${topic.match_count === 1 ? "match" : "matches"}`}
                </span>
                <button
                  type="button"
                  onClick={() => void toggleNotify(topic, !topic.notify)}
                  aria-pressed={topic.notify}
                  title={
                    topic.notify
                      ? "An alert rule set to require a watched topic can fire on this"
                      : "Raises this in the feed, but never interrupts"
                  }
                  className="shrink-0 rounded-full border px-2.5 py-1 text-[11px] font-medium"
                  style={
                    topic.notify
                      ? {
                          borderColor: "var(--color-accent)",
                          backgroundColor: "var(--color-accent-wash)",
                          color: "var(--color-accent-ink)",
                        }
                      : {
                          borderColor: "var(--color-hairline)",
                          color: "var(--color-ink-muted)",
                        }
                  }
                >
                  {topic.notify ? "Alerting" : "Feed only"}
                </button>
                <button
                  type="button"
                  onClick={() => void remove(topic)}
                  className="shrink-0 text-[11px]"
                  style={{ color: "var(--color-ink-muted)" }}
                  aria-label={`Stop watching ${topic.label}`}
                >
                  <IconClose size={12} />
                </button>
              </li>
            ))}
          </ul>
        </StateView>
      </div>
    </Panel>
  );
}
