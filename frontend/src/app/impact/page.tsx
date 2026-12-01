"use client";

import { useCallback, useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { IconRefresh } from "@/components/icons";
import {
  ChartPanel,
  EventImpactCard,
  ForecastAccuracy,
  INSUFFICIENT,
  MoneyStat,
  SupplyHealth,
  SupplyLinkRow,
  signedPercent,
} from "@/components/impact";
import {
  Badge,
  Banner,
  Card,
  EmptyState,
  InfoNote,
  Note,
  PageHeader,
  Panel,
  SectionHeading,
  Segmented,
  SkeletonCards,
  SkeletonStats,
  Stat,
  StateView,
} from "@/components/ui";
import {
  ApiError,
  IMPACT_WINDOWS,
  impact as impactApi,
  type EventImpactDirection,
  type ImpactWindow,
} from "@/lib/api";
import { countOf, percent } from "@/lib/format";
import { describeError, useAsync } from "@/lib/use-async";

/**
 * Business impact and forecasting.
 *
 * What makes this screen different from a generic financial dashboard is
 * what it refuses to draw.
 *
 *  - A money figure appears only when the owner supplied a turnover for it
 *    to be computed from. Otherwise the tile reads "Insufficient data" with
 *    the reason, never "PKR 0" — a zero here would be a claim nobody can
 *    support, and it would look identical to a real one.
 *  - Observed and estimated series live in separate panels with separate
 *    badges. They are never drawn on one axis, because a forecast rendered
 *    like a measurement reads as a measurement.
 *  - Every event report carries its source link and the event's own date,
 *    beside the timestamp of the estimate, which is a different fact.
 *
 * The window filter is a server filter: the tiles, the charts and the event
 * list all come from one `/impact/dashboard` call, so they cannot disagree
 * about which window they are showing.
 */
export default function ImpactPage() {
  const [window, setWindow] = useState<ImpactWindow>("30d");
  const [direction, setDirection] = useState<EventImpactDirection | "all">("all");
  const [analysing, setAnalysing] = useState(false);
  const [analyseNote, setAnalyseNote] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);

  const load = useCallback(() => impactApi.dashboard(window), [window]);
  const { data, status, error, reload, refreshing } = useAsync(load, [window, nonce]);

  const events = useMemo(() => {
    if (!data) return [];
    if (direction === "all") return data.events;
    return data.events.filter((event) => event.estimate.direction === direction);
  }, [data, direction]);

  const runAnalysis = useCallback(async () => {
    setAnalysing(true);
    setAnalyseNote(null);
    try {
      const result = await impactApi.analyse({ limit: 12 });
      setAnalyseNote(
        result.stored > 0
          ? `Estimated ${countOf(result.stored, "event")}.` +
              (result.rejected ? ` ${result.rejected} rejected for citing nothing.` : "")
          : (result.note ?? "Nothing new to analyse."),
      );
      setNonce((value) => value + 1);
    } catch (caught) {
      setAnalyseNote(
        caught instanceof ApiError ? caught.message : describeError(caught),
      );
    } finally {
      setAnalysing(false);
    }
  }, []);

  const summary = data?.summary;

  return (
    <AppShell>
      <PageHeader
        title="Business Impact"
        description="What the events we collected are estimated to do to your revenue, costs and supply chain."
        actions={
          <button
            type="button"
            onClick={runAnalysis}
            disabled={analysing}
            className="inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium disabled:opacity-50"
            style={{ borderColor: "var(--color-border)" }}
          >
            <IconRefresh className={analysing ? "animate-spin" : ""} />
            {analysing ? "Analysing…" : "Analyse new events"}
          </button>
        }
      >
        <Segmented
          label="Time window"
          value={window}
          options={IMPACT_WINDOWS}
          onChange={setWindow}
          size="sm"
        />
      </PageHeader>

      {analyseNote ? <Banner tone="accent" onDismiss={() => setAnalyseNote(null)}>{analyseNote}</Banner> : null}

      <InfoNote>
        Figures on this page are <strong>estimates</strong>, not outcomes. Each one is
        derived from a dated, sourced event and carries its own confidence and range.
        Rupee values are calculated from the turnover range in your profile — where that
        is missing, the estimate is shown as a percentage and the value reads
        &ldquo;{INSUFFICIENT}&rdquo;.
      </InfoNote>

      <StateView
        status={status}
        error={error}
        onRetry={reload}
        refreshing={refreshing}
        skeleton={
          <>
            <SkeletonStats />
            <SkeletonCards />
          </>
        }
        isEmpty={!!data && !summary?.has_data}
        empty={
          <EmptyState
            title="No impact estimates yet"
            detail={
              data?.note ??
              "Once the monitoring pipeline finds events relevant to your business, their estimated financial impact appears here."
            }
            action={
              data?.summary.coverage.pending ? (
                <button
                  type="button"
                  onClick={runAnalysis}
                  disabled={analysing}
                  className="rounded-md border px-3 py-1.5 text-xs font-medium"
                  style={{ borderColor: "var(--color-border)" }}
                >
                  Analyse {countOf(data.summary.coverage.pending, "collected event")}
                </button>
              ) : undefined
            }
          />
        }
      >
        {data && summary ? (
          <div className="flex flex-col gap-6">
            {/* --- Headline tiles ------------------------------------- */}
            <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <MoneyStat
                total={summary.net}
                label="Net estimated effect"
                unavailableReason={summary.money_unavailable_reason}
                caption={`Across ${countOf(summary.events, "analysed event")}`}
              />
              <MoneyStat
                total={summary.gains}
                label="Estimated gains"
                unavailableReason={summary.money_unavailable_reason}
                caption={`${summary.positive_events} positive events`}
              />
              <MoneyStat
                total={summary.losses}
                label="Estimated losses"
                unavailableReason={summary.money_unavailable_reason}
                caption={`${summary.negative_events} negative events`}
              />
              <SupplyHealth
                status={summary.supply_status}
                score={summary.supply_score}
                linksAffected={summary.supply_links_affected}
                maxDelayDays={summary.max_delivery_delay_days}
              />
            </section>

            {/* --- Percentage tiles, which work without a turnover ----- */}
            <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Stat
                value={signedPercent(summary.average_revenue_pct)}
                label="Average revenue effect"
                caption="Mean across events, not a total"
              />
              <Stat
                value={signedPercent(summary.worst_revenue_pct)}
                label="Largest downside"
                caption="Single worst estimated event"
              />
              <Stat
                value={signedPercent(summary.best_revenue_pct)}
                label="Largest upside"
                caption="Single best estimated event"
              />
              <Stat
                value={
                  summary.average_confidence === null
                    ? INSUFFICIENT
                    : percent(summary.average_confidence * 100, 0)
                }
                label="Average confidence"
                caption={`${summary.coverage.analysed} of ${summary.coverage.findings} events analysed`}
              />
            </section>

            {summary.coverage.pending > 0 ? (
              <Note>
                {countOf(summary.coverage.pending, "collected event")} not yet analysed, so
                the totals above do not include them.
              </Note>
            ) : null}

            {/* --- Charts --------------------------------------------- */}
            <section className="grid gap-4 xl:grid-cols-2">
              <ChartPanel
                title="Projected revenue effect"
                hint="Cumulative, spread across each event's expected duration"
                series={data.charts.projection}
                estimated
                unit="%"
                emptyNote="No estimates in this window to project from."
              />
              <ChartPanel
                title="Commodity and input prices"
                hint="Prices collected for your industry's tracked inputs"
                series={data.charts.commodities}
                emptyNote="No price observations collected for your industry yet."
              />
              <ChartPanel
                title="Positive vs negative events"
                hint="Counted from analysed findings, by the day they were collected"
                series={data.charts.events}
                height={160}
              />
              <ChartPanel
                title="Cumulative estimated effect to date"
                hint="Each estimate added in the order it was made"
                series={data.charts.cumulative_estimate}
                estimated
                unit="%"
                height={160}
                emptyNote="Not enough estimates yet to show a history."
              />
            </section>

            {/* --- Forecast vs actual --------------------------------- */}
            {/*
              The only chart on this page that draws an observed and an
              estimated line on one axis, because comparing them is the
              point. It stays empty until a forecast has actually been
              scored: one line alone would imply a comparison nobody made.
            */}
            <section className="grid gap-4 xl:grid-cols-2">
              <ChartPanel
                title="Forecast vs actual input prices"
                hint="Cumulative forecast move against what was collected once each forecast came due"
                series={data.charts.realised_vs_projected}
                unit="%"
                height={180}
                emptyNote="No forecast has come due yet. This fills in once a horizon elapses and a price is collected to check it against."
              />
              <ForecastAccuracy accuracy={data.accuracy} />
            </section>

            {/* --- Supply chain --------------------------------------- */}
            {data.supply.length ? (
              <section>
                <SectionHeading
                  title="Supply chain"
                  hint="Suppliers, routes and materials flagged by analysed events, largest move first"
                />
                <Card>
                  {data.supply.map((link) => (
                    <SupplyLinkRow key={link.id} link={link} />
                  ))}
                </Card>
              </section>
            ) : (
              <section>
                <SectionHeading title="Supply chain" />
                <Panel>
                  <Note>
                    No analysed event named a specific supplier, route or material in this
                    window. Suppliers are only listed when they appear in your profile or in
                    a collected event — nothing here is inferred.
                  </Note>
                </Panel>
              </section>
            )}

            {/* --- Event reports -------------------------------------- */}
            <section>
              <SectionHeading
                title="Event-by-event impact"
                hint="Largest estimated effect first"
                action={
                  <Segmented
                    label="Direction"
                    value={direction}
                    size="sm"
                    options={[
                      { value: "all", label: "All" },
                      { value: "negative", label: "Risks" },
                      { value: "positive", label: "Opportunities" },
                      { value: "neutral", label: "Neutral" },
                    ]}
                    onChange={setDirection}
                  />
                }
              />
              {events.length ? (
                <div className="flex flex-col gap-3">
                  {events.map((event) => (
                    <EventImpactCard key={event.id} event={event} />
                  ))}
                </div>
              ) : (
                <Panel>
                  <Note>
                    No {direction === "all" ? "" : `${direction} `}events in this window.
                  </Note>
                </Panel>
              )}
            </section>

            <footer
              className="flex flex-wrap items-center gap-2 text-[11px]"
              style={{ color: "var(--color-ink-muted)" }}
            >
              <Badge tone="neutral">Observed</Badge>
              <span>came from a collected, dated, sourced row.</span>
              <Badge tone="warning">Estimate</Badge>
              <span>
                is a projection with a stated confidence and range. Neither is a guarantee
                of what will happen.
              </span>
            </footer>
          </div>
        ) : null}
      </StateView>
    </AppShell>
  );
}
