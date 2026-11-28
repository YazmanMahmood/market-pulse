"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { BarChart } from "@/components/charts/bar-chart";
import { EmptyState } from "@/components/intelligence";
import {
  MovementTag,
  PriceHistoryPanel,
  PriceTypeTag,
} from "@/components/prices";
import { IconExternal, IconPrices } from "@/components/icons";
import {
  DataTable,
  FilterBar,
  InfoNote,
  Note,
  PageHeader,
  Panel,
  SearchInput,
  SectionHeading,
  Segmented,
  SelectField,
  Sheet,
  SkeletonStats,
  SkeletonTable,
  SourceLink,
  Stat,
  StateView,
  Tag,
  type Column,
  type Option,
} from "@/components/ui";
import {
  prices as pricesApi,
  type PriceMovement,
  type PriceRow,
} from "@/lib/api";
import { countOf, formatDate, humanise, money, relativeTime } from "@/lib/format";
import { useAsync, useDebounced } from "@/lib/use-async";
import { useWorkspace } from "@/lib/workspace";

/**
 * Prices and costs.
 *
 * A table rather than a wall of cards: the question here is almost always
 * comparative — which of these moved, which city is cheapest, what did this
 * cost last month — and a table is what a reader can scan down. Every
 * filter is a server filter, so the counts are counts of everything stored.
 *
 * Nothing on this page is interpolated. A product with one observation has
 * no movement and says so; a filter combination with nothing behind it
 * renders empty rather than being filled in.
 */

const MOVEMENT_OPTIONS: Option[] = [
  { value: "", label: "Any movement" },
  { value: "increased", label: "Increased" },
  { value: "decreased", label: "Decreased" },
  { value: "unchanged", label: "Unchanged" },
  { value: "new_record", label: "Newly tracked" },
];

const PAGE_SIZE = 100;

export default function PricesPage() {
  return (
    <AppShell title="Prices & Costs" wide>
      <Suspense fallback={<SkeletonTable rows={8} />}>
        <PricesBody />
      </Suspense>
    </AppShell>
  );
}

function PricesBody() {
  const params = useSearchParams();
  const { business, capabilities, config } = useWorkspace();

  const [category, setCategory] = useState("");
  const [city, setCity] = useState("");
  const [brand, setBrand] = useState("");
  const [source, setSource] = useState("");
  const [movement, setMovement] = useState<PriceMovement | "">("");
  const [search, setSearch] = useState("");
  const [compare, setCompare] = useState<"brands" | "cities">("brands");
  const [openProduct, setOpenProduct] = useState<string | null>(params.get("product"));

  const term = useDebounced(search.trim(), 280);

  const overview = useAsync(() => pricesApi.overview(5), [business.id]);
  const facets = useAsync(() => pricesApi.facets(), [business.id]);

  const page = useAsync(
    () =>
      pricesApi.list({
        category: category || undefined,
        city: city || undefined,
        brand: brand || undefined,
        source: source || undefined,
        movement: movement || undefined,
        search: term || undefined,
        limit: PAGE_SIZE,
      }),
    [business.id, category, city, brand, source, movement, term],
  );

  // Comparisons need a category to be meaningful: ranking a per-kg steel
  // rate beside a per-bag cement rate would be nonsense.
  const brands = useAsync(
    () => pricesApi.compareBrands(category),
    [business.id, category],
    { enabled: Boolean(category) },
  );
  const cities = useAsync(
    () => pricesApi.compareCities(category),
    [business.id, category],
    { enabled: Boolean(category) },
  );

  const rows = useMemo(() => page.data?.items ?? [], [page.data]);
  const summary = overview.data?.summary;

  const option = (values: string[] | undefined, allLabel: string): Option[] => [
    { value: "", label: allLabel },
    ...(values ?? []).map((value) => ({ value, label: humanise(value) })),
  ];

  const activeCount = [category, city, brand, source, movement, term].filter(Boolean).length;

  const clear = () => {
    setCategory("");
    setCity("");
    setBrand("");
    setSource("");
    setMovement("");
    setSearch("");
  };

  const columns: Column<PriceRow>[] = [
    {
      key: "product",
      header: "Product",
      sortValue: (row) => row.product.name.toLowerCase(),
      render: (row) => (
        <span className="block min-w-0">
          <span className="block truncate font-medium">{row.product.name}</span>
          <span className="block truncate text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            {[row.product.brand, row.product.specification].filter(Boolean).join(" · ") ||
              humanise(row.product.category)}
          </span>
        </span>
      ),
    },
    {
      key: "city",
      header: "Location",
      secondary: true,
      sortValue: (row) => row.product.city,
      render: (row) => <span className="capitalize">{row.product.city}</span>,
    },
    {
      key: "price",
      header: "Latest",
      numeric: true,
      sortValue: (row) => row.latest.price,
      render: (row) => (
        <span className="inline-flex flex-col items-end">
          <span className="font-semibold">{money(row.latest.price, row.latest.currency)}</span>
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            per {row.product.unit}
          </span>
        </span>
      ),
    },
    {
      key: "change",
      header: "Change",
      numeric: true,
      sortValue: (row) => row.latest.percent_change ?? null,
      render: (row) => <MovementTag observation={row.latest} showWord={false} />,
    },
    {
      key: "previous",
      header: "Previous",
      numeric: true,
      secondary: true,
      sortValue: (row) => row.latest.previous_price ?? null,
      render: (row) =>
        row.latest.previous_price !== null ? (
          <span className="inline-flex flex-col items-end">
            <span>{money(row.latest.previous_price, row.latest.currency)}</span>
            <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
              {formatDate(row.latest.previous_observed_at)}
            </span>
          </span>
        ) : (
          <span style={{ color: "var(--color-ink-muted)" }}>first reading</span>
        ),
    },
    {
      key: "kind",
      header: "Kind",
      secondary: true,
      render: (row) => <PriceTypeTag observation={row.latest} />,
    },
    {
      key: "source",
      header: "Source",
      secondary: true,
      sortValue: (row) => row.latest.source_name,
      render: (row) => (
        <span className="inline-flex flex-col">
          <SourceLink href={row.latest.source_url} className="inline-flex items-center gap-1">
            {row.latest.source_name}
            <IconExternal size={10} />
          </SourceLink>
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            read {relativeTime(row.latest.collected_at)}
          </span>
        </span>
      ),
    },
    {
      key: "history",
      header: "",
      width: "6rem",
      render: (row) =>
        row.observation_count > 1 ? (
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation();
              setOpenProduct(row.product.id);
            }}
            className="link text-[11px] font-medium no-print"
          >
            {row.observation_count} readings
          </button>
        ) : (
          <span className="text-[11px]" style={{ color: "var(--color-ink-muted)" }}>
            1 reading
          </span>
        ),
    },
  ];

  const nothingTracked =
    overview.status !== "loading" && !capabilities.prices && (summary?.products ?? 0) === 0;

  if (nothingTracked) {
    return (
      <>
        <PageHeader
          title="Prices & Costs"
          description="Input costs and market rates for your industry."
        />
        <EmptyState
          icon={<IconPrices size={20} />}
          title="No prices are tracked for your industry yet"
          detail="Price collection is driven by the commodities named in your intelligence configuration. Nothing in your profile points at a tracked commodity, so there is no rate sheet to show. Describing the materials, stock or services you buy on your business profile is what switches this on."
          action={
            <a href="/profile" className="btn-primary btn-sm">
              Open business profile
            </a>
          }
        />
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Prices & Costs"
        description="Market rates for what your business buys, with every observation kept rather than overwritten."
      />

      {!summary ? (
        <SkeletonStats />
      ) : (
        <div className="stagger grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
          <Stat
            label="Products tracked"
            value={summary.products}
            icon={<IconPrices size={15} />}
            caption={`${countOf(summary.observations, "observation")} stored`}
          />
          <Stat
            label="Increased"
            value={summary.increased}
            delta={
              summary.increased > 0
                ? { value: "since previous reading", direction: "up", polarity: "lower-better" }
                : null
            }
          />
          <Stat
            label="Decreased"
            value={summary.decreased}
            delta={
              summary.decreased > 0
                ? { value: "since previous reading", direction: "down", polarity: "lower-better" }
                : null
            }
          />
          <Stat
            label="Unchanged / new"
            value={`${summary.unchanged} / ${summary.new_record}`}
            caption={
              summary.last_collected_at
                ? `last collected ${relativeTime(summary.last_collected_at)}`
                : "not collected yet"
            }
          />
        </div>
      )}

      <div className="mt-5">
        <FilterBar
          activeCount={activeCount}
          onClear={clear}
          summary={
            page.data ? `${countOf(page.data.total, "product")} match these filters` : null
          }
        >
          <SearchInput
            label="Search"
            value={search}
            onChange={setSearch}
            placeholder="cement, saria, diesel…"
            className="min-w-48 flex-1"
          />
          <div className="w-40">
            <SelectField
              label="Category"
              value={category}
              options={option(facets.data?.categories, "All categories")}
              onChange={setCategory}
            />
          </div>
          <div className="w-36">
            <SelectField
              label="City"
              value={city}
              options={option(facets.data?.cities, "All cities")}
              onChange={setCity}
            />
          </div>
          <div className="w-36">
            <SelectField
              label="Brand"
              value={brand}
              options={option(facets.data?.brands, "All brands")}
              onChange={setBrand}
            />
          </div>
          <div className="w-40">
            <SelectField
              label="Source"
              value={source}
              options={option(facets.data?.sources, "All sources")}
              onChange={setSource}
            />
          </div>
          <div className="w-40">
            <SelectField
              label="Movement"
              value={movement}
              options={MOVEMENT_OPTIONS}
              onChange={(next) => setMovement(next as PriceMovement | "")}
            />
          </div>
        </FilterBar>
      </div>

      {/* Movers, only where a second reading exists to compare against. */}
      {overview.data &&
      (overview.data.top_increases.length > 0 || overview.data.top_decreases.length > 0) ? (
        <div className="mb-5 grid items-start gap-2.5 lg:grid-cols-2">
          {overview.data.top_increases.length > 0 ? (
            <MoverPanel
              title="Biggest increases"
              rows={overview.data.top_increases}
              onOpen={setOpenProduct}
            />
          ) : null}
          {overview.data.top_decreases.length > 0 ? (
            <MoverPanel
              title="Biggest decreases"
              rows={overview.data.top_decreases}
              onOpen={setOpenProduct}
            />
          ) : null}
        </div>
      ) : null}

      {/* Comparisons need one category and one unit to be meaningful. */}
      {category ? (
        <div className="mb-5">
          <Panel
            title={`Compare — ${humanise(category)}`}
            hint={
              compare === "brands"
                ? `Priced per ${brands.data?.unit ?? "unit"}. Only one unit is compared at a time; mixing units would rank them nonsensically.`
                : "Latest quoted price in each city that has one."
            }
            action={
              <Segmented
                size="sm"
                label="Comparison"
                value={compare}
                onChange={setCompare}
                options={[
                  { value: "brands", label: "By brand" },
                  { value: "cities", label: "By city" },
                ]}
              />
            }
          >
            {compare === "brands" ? (
              (brands.data?.rows.length ?? 0) > 1 ? (
                <BarChart
                  unit={brands.data?.unit ?? "unit"}
                  data={(brands.data?.rows ?? []).map((row) => ({
                    key: row.product.id,
                    label: row.product.brand ?? row.product.name,
                    value: Math.round(row.latest.price),
                    slot: 0,
                  }))}
                />
              ) : (
                <Note>
                  Only one brand has a stored reading in this category, so there is nothing to
                  compare it against yet.
                </Note>
              )
            ) : (cities.data?.length ?? 0) > 1 ? (
              <BarChart
                unit={cities.data?.[0]?.unit ?? "unit"}
                data={(cities.data ?? []).map((row, index) => ({
                  key: `${row.city}-${index}`,
                  label: humanise(row.city),
                  value: Math.round(row.price),
                  slot: 2,
                }))}
              />
            ) : (
              <Note>
                Only one city has a stored reading in this category. A comparison needs at least
                two.
              </Note>
            )}
          </Panel>
        </div>
      ) : null}

      <SectionHeading
        title="Latest reading per product"
        hint="Click a row to open its full stored history."
      />

      <StateView
        status={page.status}
        error={page.error}
        refreshing={page.refreshing}
        onRetry={page.reload}
        isEmpty={rows.length === 0}
        skeleton={<SkeletonTable rows={8} />}
        empty={
          activeCount > 0 ? (
            <EmptyState
              title="No price matches these filters"
              detail="Nothing is generated to fill this view. If a filter combination has no stored observation, it shows as empty."
              action={
                <button type="button" onClick={clear} className="btn-ghost btn-sm">
                  Clear filters
                </button>
              }
            />
          ) : (
            <EmptyState
              icon={<IconPrices size={20} />}
              title="No prices collected yet"
              detail="Rate pages are read on a schedule and each reading is stored permanently. Until the first collection completes there is nothing to show."
              watching={(config?.payload.commodities ?? []).map((item) => item.name)}
            />
          )
        }
      >
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(row) => row.product.id}
          onRowClick={(row) =>
            row.observation_count > 1 ? setOpenProduct(row.product.id) : undefined
          }
          caption={
            page.data && page.data.total > rows.length
              ? `Showing the first ${rows.length} of ${page.data.total} products. Narrow the filters to see the rest.`
              : "One row per product: the most recent stored reading. Sorting applies to the rows loaded here."
          }
        />
      </StateView>

      <div className="mt-5">
        <InfoNote>
          A mill&rsquo;s list rate, an aggregator&rsquo;s observed band and a government schedule
          rate are different claims about a price, so each row says which kind it is rather than
          showing them as one undifferentiated figure. Nothing is averaged across kinds.
        </InfoNote>
      </div>

      <HistorySheet productId={openProduct} onClose={() => setOpenProduct(null)} />
    </>
  );
}

function MoverPanel({
  title,
  rows,
  onOpen,
}: {
  title: string;
  rows: PriceRow[];
  onOpen: (id: string) => void;
}) {
  return (
    <Panel title={title} hint="Measured against the previous stored reading for that product.">
      <ul className="space-y-2">
        {rows.map((row) => (
          <li key={row.product.id} className="flex items-baseline gap-3">
            <button
              type="button"
              onClick={() => onOpen(row.product.id)}
              className="min-w-0 flex-1 truncate text-left text-[13px] transition-colors hover:text-[var(--color-accent)]"
            >
              {row.product.name}
              {row.product.brand ? (
                <span style={{ color: "var(--color-ink-muted)" }}> · {row.product.brand}</span>
              ) : null}
            </button>
            <span className="tnum shrink-0 text-[12px]">
              {money(row.latest.price, row.latest.currency)}
            </span>
            <span className="w-20 shrink-0 text-right">
              <MovementTag observation={row.latest} showWord={false} />
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function HistorySheet({
  productId,
  onClose,
}: {
  productId: string | null;
  onClose: () => void;
}) {
  const request = useAsync(() => pricesApi.history(productId as string), [productId], {
    enabled: Boolean(productId),
  });
  const state = productId ? request.data : null;

  return (
    <Sheet
      open={Boolean(productId)}
      onClose={onClose}
      title={state?.product.name ?? "Price history"}
      subtitle={
        state
          ? `per ${state.product.unit} · ${humanise(state.product.city)}${
              state.product.brand ? ` · ${state.product.brand}` : ""
            }`
          : undefined
      }
      width={560}
    >
      {!state ? (
        request.status === "error" ? (
          <Note>That history could not be loaded.</Note>
        ) : (
          <SkeletonTable rows={4} />
        )
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-1.5">
            <Tag>{humanise(state.product.category)}</Tag>
            {state.product.specification ? <Tag>{state.product.specification}</Tag> : null}
            <Tag>{countOf(state.observations.length, "reading")}</Tag>
          </div>

          <PriceHistoryPanel
            observations={state.observations}
            unit={state.product.unit}
            label={state.product.name}
            currency={state.observations[0]?.currency ?? "PKR"}
          />
        </div>
      )}
    </Sheet>
  );
}
