"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  IconCompetitors,
  IconMarket,
  IconPrices,
  IconProjects,
  IconSearch,
  IconSocial,
  IconSpinner,
} from "@/components/icons";
import {
  competitors as competitorsApi,
  intelligence,
  prices as pricesApi,
  projects as projectsApi,
  social as socialApi,
} from "@/lib/api";
import { formatDayMonth, money } from "@/lib/format";
import { NAV, appliesTo } from "@/lib/nav";
import { useAsync, useDebounced } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

interface Hit {
  id: string;
  group: string;
  title: string;
  detail?: string;
  href: string;
  icon: React.ReactNode;
}

const EMPTY_PAGE = { items: [] as never[], total: 0, limit: 0, offset: 0 };

function soft<T>(promise: Promise<T>, fallback: T): Promise<T> {
  return promise.catch(() => fallback);
}

/**
 * Search, over what this business actually has.
 *
 * Only two of the backend's list endpoints take a search term, so this does
 * the honest thing rather than pretending to a global index: prices and the
 * social feed are filtered server-side, and the other collections are
 * fetched once per query and matched in the browser. The result is real
 * rows with real links — never a suggestion for something that does not
 * exist.
 *
 * The component is mounted by its parent only while open, so every opening
 * starts from a clean query rather than being reset from an effect.
 */
export function CommandPalette({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const { capabilities } = useWorkspace();
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const term = useDebounced(query.trim(), 220);
  const needle = term.toLowerCase();
  const searchable = term.length >= 2;

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const search = useAsync(
    () =>
      Promise.all([
        soft(intelligence.feed({ limit: 60 }), EMPTY_PAGE),
        soft(competitorsApi.list(), []),
        capabilities.prices
          ? soft(pricesApi.list({ search: term, limit: 6 }), EMPTY_PAGE)
          : Promise.resolve(EMPTY_PAGE),
        capabilities.projects
          ? soft(projectsApi.list({ limit: 40 }), EMPTY_PAGE)
          : Promise.resolve(EMPTY_PAGE),
        capabilities.social
          ? soft(socialApi.feed({ keyword: term, limit: 5 }), EMPTY_PAGE)
          : Promise.resolve(EMPTY_PAGE),
      ]),
    [term, capabilities.prices, capabilities.projects, capabilities.social],
    { enabled: searchable },
  );

  const destinations = useMemo<Hit[]>(
    () =>
      NAV.filter((item) => appliesTo(item, capabilities)).map((item) => ({
        id: `nav:${item.href}`,
        group: "Go to",
        title: item.label,
        detail: item.description,
        href: item.href,
        icon: <item.icon size={15} />,
      })),
    [capabilities],
  );

  const results = useMemo<Hit[]>(() => {
    if (!searchable || !search.data) return [];
    const [feed, rivals, priceRows, projectRows, socialRows] = search.data;
    const hits: Hit[] = [];

    for (const item of feed.items) {
      const haystack = `${item.insight.title} ${item.insight.summary}`.toLowerCase();
      if (!haystack.includes(needle)) continue;
      hits.push({
        id: `insight:${item.insight.id}`,
        group: "Intelligence",
        title: item.insight.title,
        detail: `${item.insight.source_name} · ${formatDayMonth(item.insight.published_at)}`,
        href: "/intelligence",
        icon: <IconMarket size={15} />,
      });
      if (hits.length >= 5) break;
    }

    for (const rival of rivals) {
      if (!rival.name.toLowerCase().includes(needle)) continue;
      hits.push({
        id: `competitor:${rival.id}`,
        group: "Competitors",
        title: rival.name,
        detail: `${rival.mention_count} mention${rival.mention_count === 1 ? "" : "s"}`,
        href: `/competitors?open=${rival.id}`,
        icon: <IconCompetitors size={15} />,
      });
    }

    for (const row of priceRows.items.slice(0, 5)) {
      hits.push({
        id: `price:${row.product.id}`,
        group: "Prices",
        title: `${row.product.name}${row.product.brand ? ` · ${row.product.brand}` : ""}`,
        detail: `${money(row.latest.price, row.latest.currency)} per ${row.product.unit} · ${row.product.city}`,
        href: `/prices?product=${row.product.id}`,
        icon: <IconPrices size={15} />,
      });
    }

    let projectHits = 0;
    for (const entry of projectRows.items) {
      const haystack = `${entry.project.title} ${entry.project.organisation ?? ""}`.toLowerCase();
      if (!haystack.includes(needle)) continue;
      hits.push({
        id: `project:${entry.project.id}`,
        group: "Projects",
        title: entry.project.title,
        detail: entry.project.organisation ?? entry.project.source_name,
        href: `/projects?open=${entry.project.id}`,
        icon: <IconProjects size={15} />,
      });
      if (++projectHits >= 4) break;
    }

    for (const finding of socialRows.items.slice(0, 4)) {
      hits.push({
        id: `social:${finding.id}`,
        group: "Social",
        title: finding.facts.title,
        detail: `${finding.facts.platform} · ${formatDayMonth(finding.facts.posted_at)}`,
        href: "/social",
        icon: <IconSocial size={15} />,
      });
    }

    return hits;
  }, [search.data, searchable, needle]);

  const typed = query.trim().toLowerCase();
  const matchedDestinations = typed
    ? destinations.filter(
        (item) =>
          item.title.toLowerCase().includes(typed) ||
          (item.detail ?? "").toLowerCase().includes(typed),
      )
    : destinations;

  const all = useMemo(
    () => [...matchedDestinations, ...results],
    [matchedDestinations, results],
  );

  // Clamped rather than reset from an effect: the list changes as the reader
  // types, and the only thing that actually matters is that the highlight
  // stays inside it.
  const active = all.length === 0 ? 0 : Math.min(cursor, all.length - 1);

  const go = useCallback(
    (hit: Hit) => {
      onClose();
      router.push(hit.href);
    },
    [onClose, router],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
        return;
      }
      if (event.key === "ArrowDown") {
        event.preventDefault();
        setCursor((value) => Math.min(value + 1, all.length - 1));
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        setCursor((value) => Math.max(value - 1, 0));
      }
      if (event.key === "Enter" && all[active]) {
        event.preventDefault();
        go(all[active]);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [all, active, go, onClose]);

  const searching = searchable && (search.status === "loading" || search.refreshing);

  let lastGroup = "";

  return (
    <div className="fixed inset-0 z-[60] no-print">
      <button
        type="button"
        aria-label="Close search"
        onClick={onClose}
        className="animate-fade absolute inset-0 bg-black/35 backdrop-blur-[2px]"
      />

      <div className="relative mx-auto mt-[12vh] w-[min(42rem,calc(100%-2rem))]">
        <div className="popover animate-rise overflow-hidden" role="dialog" aria-modal="true">
          <div
            className="flex items-center gap-2.5 border-b px-4"
            style={{ borderColor: "var(--color-hairline)" }}
          >
            <span style={{ color: "var(--color-ink-muted)" }}>
              {searching ? <IconSpinner size={16} /> : <IconSearch size={16} />}
            </span>
            <input
              ref={inputRef}
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setCursor(0);
              }}
              placeholder="Search intelligence, competitors, prices, projects…"
              aria-label="Search"
              className="w-full bg-transparent py-3.5 text-[14px] outline-none"
              style={{ color: "var(--color-ink)" }}
            />
            <kbd
              className="hidden rounded border px-1.5 py-0.5 font-mono text-[10px] sm:block"
              style={{ borderColor: "var(--color-hairline)", color: "var(--color-ink-muted)" }}
            >
              Esc
            </kbd>
          </div>

          <div className="scroll-subtle max-h-[52vh] overflow-y-auto p-1.5">
            {all.length === 0 ? (
              <p
                className="px-3 py-8 text-center text-[13px]"
                style={{ color: "var(--color-ink-muted)" }}
              >
                {!searchable
                  ? "Type at least two characters to search your collected intelligence."
                  : searching
                    ? "Searching…"
                    : `Nothing stored matches “${query.trim()}”. Only data already collected for your business is searched.`}
              </p>
            ) : (
              all.map((hit, index) => {
                const newGroup = hit.group !== lastGroup;
                lastGroup = hit.group;
                return (
                  <div key={hit.id}>
                    {newGroup ? <p className="label px-2.5 pt-2.5 pb-1">{hit.group}</p> : null}
                    <button
                      type="button"
                      onClick={() => go(hit)}
                      onMouseEnter={() => setCursor(index)}
                      className="flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left transition-colors"
                      style={{
                        backgroundColor: index === active ? "var(--color-sunken)" : "transparent",
                      }}
                    >
                      <span className="shrink-0" style={{ color: "var(--color-ink-muted)" }}>
                        {hit.icon}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[13px] font-medium">{hit.title}</span>
                        {hit.detail ? (
                          <span
                            className="block truncate text-[11px]"
                            style={{ color: "var(--color-ink-muted)" }}
                          >
                            {hit.detail}
                          </span>
                        ) : null}
                      </span>
                    </button>
                  </div>
                );
              })
            )}
          </div>

          <div
            className="flex items-center gap-3 border-t px-4 py-2 text-[11px]"
            style={{ borderColor: "var(--color-hairline)", color: "var(--color-ink-muted)" }}
          >
            <span>↑↓ to move</span>
            <span>↵ to open</span>
            <span className="ml-auto">Searches stored data only</span>
          </div>
        </div>
      </div>
    </div>
  );
}
