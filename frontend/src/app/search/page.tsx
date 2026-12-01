"use client";

import { useCallback, useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { CATEGORY_LABELS } from "@/components/intelligence";
import { FacetGroup, SearchResultCard, tierLabel } from "@/components/search";
import { IconSearch } from "@/components/icons";
import {
  EmptyState,
  FilterBar,
  InfoNote,
  Note,
  PageHeader,
  Pagination,
  Panel,
  SearchInput,
  Segmented,
  SkeletonCards,
  StateView,
} from "@/components/ui";
import {
  search as searchApi,
  type InsightCategory,
  type SearchScope,
  type SearchSort,
} from "@/lib/api";
import { useAsync, useDebounced } from "@/lib/use-async";

/**
 * Historical search.
 *
 * The feed answers "what is new that matters to me". This answers "what has
 * happened, and who said so" — over the whole archive, on both
 * classification axes plus geography, time and publisher.
 *
 * Three things on this page exist because the honest answer is sometimes
 * awkward, and hiding it would make the product feel better and be worse:
 *
 * - **An empty personal result reports the market count.** "Nothing
 *   happened" and "nothing reached you" are different facts that look
 *   identical, and the second one is actionable — it usually means the
 *   watchlist or the profile needs an edit.
 * - **A short page says the relevance cliff fired.** A text query that
 *   nothing really answers returns three good rows rather than ten padded
 *   ones, and without the note that reads as a bug.
 * - **Every row carries its publisher's tier.** A regulator's own notice
 *   and an aggregator's re-post are not the same evidence.
 */

const PAGE_SIZE = 20;

const SORTS: { value: SearchSort; label: string; title: string }[] = [
  { value: "relevance", label: "Relevance", title: "Best word coverage first" },
  { value: "newest", label: "Newest", title: "Most recently published first" },
  { value: "oldest", label: "Oldest", title: "Earliest first" },
  { value: "credibility", label: "Source", title: "Most authoritative publisher first" },
];

interface Filters {
  eventTypes: string[];
  categories: InsightCategory[];
  categoryKeys: string[];
  regions: string[];
  inputKeys: string[];
  sourceTiers: string[];
}

const NO_FILTERS: Filters = {
  eventTypes: [],
  categories: [],
  categoryKeys: [],
  regions: [],
  inputKeys: [],
  sourceTiers: [],
};

function toggle<T extends string>(list: T[], value: T): T[] {
  return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
}

export default function SearchPage() {
  const [text, setText] = useState("");
  const [scope, setScope] = useState<SearchScope>("mine");
  const [sort, setSort] = useState<SearchSort>("relevance");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [offset, setOffset] = useState(0);

  // Debounced so typing does not issue a request per keystroke; the request
  // key below is built from the debounced value for the same reason.
  const query = useDebounced(text, 350);

  const filterKey = JSON.stringify(filters);
  const results = useAsync(
    () =>
      searchApi.run({
        q: query || undefined,
        scope,
        sort,
        publishedFrom: from || undefined,
        publishedTo: to || undefined,
        eventTypes: filters.eventTypes,
        categories: filters.categories,
        categoryKeys: filters.categoryKeys,
        regions: filters.regions,
        inputKeys: filters.inputKeys,
        sourceTiers: filters.sourceTiers,
        limit: PAGE_SIZE,
        offset,
      }),
    [query, scope, sort, from, to, filterKey, offset],
  );

  const activeCount = useMemo(
    () =>
      Object.values(filters).reduce((total, list) => total + list.length, 0) +
      (from ? 1 : 0) +
      (to ? 1 : 0),
    [filters, from, to],
  );

  const update = useCallback((next: Partial<Filters>) => {
    // Any filter change returns to page one. Staying on page four of a
    // result set that no longer has four pages shows an empty list and
    // reads as "no results".
    setOffset(0);
    setFilters((current) => ({ ...current, ...next }));
  }, []);

  const page = results.data;
  const facets = page?.facets ?? {};

  return (
    <AppShell>
      <PageHeader
        title="Search"
        description="Everything collected, across every industry — by what happened, where, when and who reported it"
      />

      <FilterBar
        activeCount={activeCount}
        onClear={() => {
          setFilters(NO_FILTERS);
          setFrom("");
          setTo("");
          setOffset(0);
        }}
        summary={
          page
            ? `${page.total} ${page.total === 1 ? "result" : "results"} in ${
                page.scope === "mine" ? "your feed" : "the market archive"
              }`
            : undefined
        }
      >
        <SearchInput
          label="Search"
          value={text}
          onChange={(next) => {
            setOffset(0);
            setText(next);
          }}
          placeholder="diesel price, port congestion, sales tax…"
          className="min-w-52 flex-1"
        />

        <div>
          <span className="label mb-1.5 block">Scope</span>
          <Segmented
            value={scope}
            onChange={(next) => {
              setOffset(0);
              setScope(next);
            }}
            options={[
              { value: "mine" as const, label: "Matched to me", title: "What reached your feed" },
              {
                value: "market" as const,
                label: "Whole archive",
                title: "Everything collected, matched to you or not",
              },
            ]}
          />
        </div>

        <div>
          <span className="label mb-1.5 block">Sort</span>
          <Segmented value={sort} onChange={setSort} options={SORTS} size="sm" />
        </div>

        <div>
          <label className="label mb-1.5 block" htmlFor="search-from">
            Published from
          </label>
          <input
            id="search-from"
            type="date"
            className="input w-40"
            value={from}
            max={to || undefined}
            onChange={(event) => {
              setOffset(0);
              setFrom(event.target.value);
            }}
          />
        </div>

        <div>
          <label className="label mb-1.5 block" htmlFor="search-to">
            to
          </label>
          <input
            id="search-to"
            type="date"
            className="input w-40"
            value={to}
            min={from || undefined}
            onChange={(event) => {
              setOffset(0);
              setTo(event.target.value);
            }}
          />
        </div>
      </FilterBar>

      <div className="grid gap-5 lg:grid-cols-[16rem_minmax(0,1fr)]">
        <aside className="space-y-5">
          <Panel title="Narrow by">
            <div className="space-y-4 p-4">
              <FacetGroup
                title="What happened"
                values={facets.event_types ?? []}
                selected={filters.eventTypes}
                onToggle={(key) => update({ eventTypes: toggle(filters.eventTypes, key) })}
              />
              <FacetGroup
                title="Kind"
                values={facets.categories ?? []}
                selected={filters.categories}
                onToggle={(key) =>
                  update({ categories: toggle(filters.categories, key as InsightCategory) })
                }
                labelOf={(value) =>
                  CATEGORY_LABELS[value.key as InsightCategory] ?? value.label
                }
              />
              <FacetGroup
                title="Industry"
                values={facets.category_keys ?? []}
                selected={filters.categoryKeys}
                onToggle={(key) => update({ categoryKeys: toggle(filters.categoryKeys, key) })}
                labelOf={(value) => value.label.replace(/_/g, " ")}
              />
              <FacetGroup
                title="Where"
                values={facets.regions ?? []}
                selected={filters.regions}
                onToggle={(key) => update({ regions: toggle(filters.regions, key) })}
                labelOf={(value) => value.label.replace(/_/g, " ")}
              />
              <FacetGroup
                title="Commodity"
                values={facets.inputs ?? []}
                selected={filters.inputKeys}
                onToggle={(key) => update({ inputKeys: toggle(filters.inputKeys, key) })}
                labelOf={(value) => value.label.replace(/_/g, " ")}
              />
              <FacetGroup
                title="Publisher"
                values={facets.source_tiers ?? []}
                selected={filters.sourceTiers}
                onToggle={(key) => update({ sourceTiers: toggle(filters.sourceTiers, key) })}
                labelOf={(value) => tierLabel(value.key)}
              />
              {Object.values(facets).every((group) => group.length === 0) ? (
                <Note>Nothing to narrow yet — the archive has no rows for this query.</Note>
              ) : null}
            </div>
          </Panel>
        </aside>

        <div>
          <StateView
            status={results.status}
            error={results.error}
            refreshing={results.refreshing}
            onRetry={results.reload}
            skeleton={<SkeletonCards count={4} />}
            isEmpty={page !== null && page.items.length === 0}
            empty={
              <EmptyState
                icon={<IconSearch size={20} />}
                title={query ? `Nothing matched “${query}”` : "No results"}
                detail={
                  page?.market_total
                    ? `Nothing in your feed matches, but the market archive holds ${page.market_total} ${
                        page.market_total === 1 ? "story" : "stories"
                      } for this query. Switch the scope to “Whole archive” to read them — or add the subject to your watchlist so the next one reaches you.`
                    : "Nothing collected matches this query. That means the platform has not collected a story about it, not that nothing has happened."
                }
              />
            }
          >
            {page ? (
              <>
                {page.pool_exhausted ? (
                  <InfoNote>
                    More rows matched than one search reads, so this answer is drawn from the
                    most recent of them. Add a filter or a date range to see the rest.
                  </InfoNote>
                ) : null}
                {page.truncated_by_relevance ? (
                  <InfoNote>
                    Only the rows that answer “{query}” well are shown. Weaker matches were
                    dropped rather than used to pad the page.
                  </InfoNote>
                ) : null}

                <div className="space-y-3">
                  {page.items.map((hit) => (
                    <SearchResultCard key={hit.insight.id} hit={hit} />
                  ))}
                </div>

                <Pagination
                  offset={offset}
                  limit={PAGE_SIZE}
                  total={page.total}
                  onChange={setOffset}
                  unit="results"
                />
              </>
            ) : null}
          </StateView>
        </div>
      </div>
    </AppShell>
  );
}
